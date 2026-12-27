"""Grade main-response evidence. Check aggregate usage separately and only on demand."""
import argparse
import json
from pathlib import Path
import re
import sys

DISPLAY = re.compile(
    r"(?:gpt(?: +|[\u2010\u2011-]))?([0-9]{1,4})\.([0-9]{1,4})(?: +|[\u2010\u2011-])(astra|sol|terra)",
    re.I | re.ASCII,
)
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./:@+-]{0,159}")
ALIAS = re.compile(r"[A-Za-z0-9_-]{1,128}")
MOVING = {"auto", "automatic", "default", "latest", "unknown", "none", "null"}
SOURCES = ("response", "message", "untrusted")
ACTORS = ("main", "subagent", "unknown")
USAGE_MODEL = re.compile(r"(?:gpt-[0-9]|o[1-9]|codex-[a-z0-9])[a-z0-9._-]{0,79}", re.I | re.ASCII)
USAGE_HINT = ("如需补查，先看本聊天标题栏 View usage。若没有，再看 Settings → Usage & billing → Analytics → Top chats，"
              "若可用，展开当前聊天。只提供型号，隐藏账号、费用和其他聊天。统计含子代理，不能证明单条路由。")


def projected_actor(record):
    # Legacy projections already attest IDs independently bound to the main response/turn.
    if not isinstance(record, dict):
        raise ValueError("expected a metadata object")
    actor = record.get("actor", "main")
    if type(actor) is not str or actor not in ACTORS:
        raise ValueError("invalid evidence actor")
    return actor, {key: value for key, value in record.items() if key != "actor"}


def usage_projection(row, expected_chat=None):
    """Accept only a minimal host projection, never an account dump or chat history."""
    if row is None:
        return "unavailable", []
    if not isinstance(row, dict):
        raise ValueError("expected a usage projection")
    source = row.get("source")
    if expected_chat is not None:
        if source != "top_chats":
            raise ValueError("expected one scoped Top chats row")
        # Compare against the host's pre-bound alias even if both row fields agree.
        if "expectedChat" in row and identifier(row["expectedChat"]) != expected_chat:
            return "other_chat", []
        row = dict(row, expectedChat=expected_chat)
    if source == "by_model":
        fields(row, ("source",))
        return "account_only", []
    if source == "manual":
        fields(row, ("source", "models"))
        status = "manual"
    elif source == "top_chats":
        required = {"source", "expectedChat", "chat", "models"}
        if "partial" in row:
            required.add("partial")
        fields(row, required)
        if identifier(row["expectedChat"]) != identifier(row["chat"]):
            return "other_chat", []
        if not isinstance(row.get("partial", False), bool):
            raise ValueError("invalid completeness flag")
        status = "partial" if row.get("partial") else "available"
    else:
        raise ValueError("unknown usage source")
    models = row["models"]
    if not isinstance(models, list) or len(models) > 64:
        raise ValueError("expected at most 64 model labels")
    if not models:
        return "empty", []
    if any(not isinstance(item, str) or len(item) > 160 for item in models):
        raise ValueError("invalid model label")
    normalized = list(dict.fromkeys(label(item) for item in models))
    if any(not specific(item) or not USAGE_MODEL.fullmatch(item) for item in normalized):
        raise ValueError("unexpected model in chat usage")
    return status, normalized


def read_usage(reader, prompted, *, scoped=False, expected_chat=None):
    """Only a pre-scoped host callback may count as an automatic Top chats attempt."""
    attempted = False
    models = []
    if reader is None:
        status = "no_reader" if scoped else "unavailable"
    elif not callable(reader):
        status = "invalid"
    elif scoped and (not isinstance(expected_chat, str) or not ALIAS.fullmatch(expected_chat)):
        status = "unbound_chat"
    else:
        attempted = scoped
        try:
            status, models = usage_projection(reader(), expected_chat if scoped else None)
        except TimeoutError:
            status = "timeout"
        except PermissionError:
            status = "denied"
        except ValueError:
            status = "invalid"
        except Exception:
            # Never expose host exceptions or interrupt the main decision.
            status = "reader_error"
    return usage_result(status, models, prompted, attempted)


def usage_result(status, models, prompted, attempted):
    return {
        "status": status, "models": models, "top_chats_attempted": attempted,
        "source": ("host.top_chats" if attempted else "supplied_projection") if models else None,
        "scope": "chat_lifetime_including_subagents" if models else None,
        "downgrade_inference": "none",
        "hint": None if prompted or status in ("manual", "available") else USAGE_HINT,
    }


def single_chat_usage(reader, scope, alias, legacy, prompted):
    """Check collection scope before calling any reader. Never fall back to a list."""
    allowed = type(scope) is str and scope == "single_chat"
    if legacy is not None or (reader is not None and not allowed):
        info = usage_result("scope_blocked", [], True, False)
    else:
        info = read_usage(reader, True, scoped=True, expected_chat=alias)
    info.update(policy="current_chat_only", cli_analytics="excluded_multi_chat")
    if not prompted and info["status"] != "available":
        info["hint"] = ("仅核对本聊天。未取得完整的单聊天型号明细，未打开多聊天视图。"
                        "缺少明细不能证明改派或降档。")
    return info


def label(value: str) -> str:
    """Normalize supported GPT display names. Keep other IDs opaque and case-sensitive."""
    if not isinstance(value, str):
        raise ValueError("expected a model label")
    value = value.strip()
    match = DISPLAY.fullmatch(value)
    if match:
        return f"gpt-{match[1]}.{match[2]}-{match[3].lower()}"
    # Reject common non-model inputs before any field can be echoed. This is
    # a syntax guard, not a general-purpose detector of sensitive data.
    name, marker, suffix = value.partition("@")
    suffix = suffix.lower()
    revision = r"v?[0-9][0-9._-]{0,31}" if "/" in name else r"[0-9][0-9._-]{0,31}"
    if (not ID.fullmatch(value) or "//" in value
            or value.lower().startswith(("sk-", "ghp_", "github_pat_", "gho_", "ghs_", "ghu_", "ghr_"))
            or (marker and suffix not in MOVING and not re.fullmatch(revision, suffix))):
        raise ValueError("use an exact ID or a full Astra, Sol or Terra display label")
    return value


def relation(target: str, other: str | None) -> str:
    if other is None:
        return "unknown"
    if other == target:
        return "match"
    goal, seen = DISPLAY.fullmatch(target), DISPLAY.fullmatch(other)
    if goal and seen and goal[3] == seen[3] == "astra":
        a = (int(goal[1]), int(goal[2]))
        b = (int(seen[1]), int(seen[2]))
        if a != b:
            return "older_astra" if b < a else "newer_astra"
    return "different_id"


def specific(value: str) -> bool:
    return (re.split(r"[./_:@+-]", value.lower())[-1] not in MOVING
            and not re.fullmatch(r"[0-9.]+", value))


def fields(obj, keys):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise ValueError("use only the required projected metadata fields")


def identifier(value):
    if not isinstance(value, str) or not ALIAS.fullmatch(value):
        raise ValueError("expected a nonempty opaque correlation alias")
    return value


def match_notification(raw, thread, turn, *, legacy=False):
    """Only a trusted host can attribute the actor. Never emit reasons or IDs."""
    actor, event = projected_actor(raw)
    fields(event, ("method", "params"))
    if type(event["method"]) is not str or event["method"] != "model/rerouted":
        raise ValueError("expected model/rerouted")
    params = event["params"]
    required = {"threadId", "turnId", "fromModel", "toModel"}
    if not legacy or (isinstance(params, dict) and "reason" in params):
        required.add("reason")
        fields(params, required)
        reason = params["reason"]
        if not isinstance(reason, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", reason):
            raise ValueError("invalid notification reason")
        if "actor" not in raw:
            actor = "unknown"
    else:
        # Four-field legacy projections required an independently confirmed main turn.
        fields(params, required)
    actual = identifier(params["threadId"]), identifier(params["turnId"])
    if actor != "main":
        return actor, None
    if actual != (thread, turn):
        return "unbound", None
    origin, destination = label(params["fromModel"]), label(params["toModel"])
    if (origin.lower() == destination.lower() or
            any(not USAGE_MODEL.fullmatch(m) or not specific(m) for m in (origin, destination))):
        raise ValueError("invalid reroute model pair")
    return "main", (origin, destination)


def audit_turns(snapshot):
    """Audit a bounded host projection. Do not infer coverage from a lack of events."""
    fields(snapshot, ("threadId", "currentTurnId", "turns"))
    thread = identifier(snapshot["threadId"])
    current = snapshot["currentTurnId"]
    if current is not None:
        identifier(current)
    turns = snapshot["turns"]
    if not isinstance(turns, list) or not 1 <= len(turns) <= 128:
        raise ValueError("expected 1 to 128 turns")
    seen, rows, active = set(), [], None
    for index, row in enumerate(turns, 1):
        fields(row, ("turnId", "coverage", "events"))
        turn = identifier(row["turnId"])
        coverage, events = row["coverage"], row["events"]
        if (turn in seen or type(coverage) is not str or
                coverage not in ("history", "partial", "unavailable", "live_complete")):
            raise ValueError("duplicate turn or invalid coverage")
        seen.add(turn)
        if not isinstance(events, list) or len(events) > 32:
            raise ValueError("expected up to 32 notifications per turn")
        if coverage == "unavailable" and events:
            raise ValueError("unavailable source cannot contain notifications")
        counts = dict(subagent=0, unattributed=0, unbound=0, invalid=0)
        pairs = []
        for raw in events:
            try:
                actor, pair = match_notification(raw, thread, turn)
            except ValueError:
                counts["invalid"] += 1
                continue
            if pair is None:
                counts["unattributed" if actor == "unknown" else actor] += 1
            elif pair not in pairs:
                pairs.append(pair)
        status = "unverifiable"
        if pairs:
            status = "observed"
        elif coverage == "live_complete" and not any(
                counts[k] for k in ("invalid", "unbound", "unattributed")):
            status = "not_observed"
        rows.append(dict(index=index, coverage=coverage, status=status,
                         pairs=[{"from": a, "to": b} for a, b in pairs], **counts))
        if turn == current:
            active = index
    if current is not None and active is None:
        raise ValueError("current turn missing from projection")
    return {"current_index": active, "turns": rows}


def correlate(snapshot):
    """Check a minimal projection in memory. Matching IDs cannot authenticate its origin."""
    if not isinstance(snapshot, dict):
        raise ValueError("expected an evidence object")
    parts = set(snapshot) - {"expected"}
    if not parts or not parts <= {"response", "reroute"}:
        raise ValueError("expected a response or reroute projection")
    expected = snapshot.get("expected")
    required = {"responseId"} if "response" in parts else set()
    if "reroute" in parts:
        required.update(("threadId", "turnId"))
    fields(expected, required)
    for value in expected.values():
        identifier(value)

    model, origin, destination = None, None, None
    ignored = []
    if "response" in parts:
        report_actor, record = projected_actor(snapshot["response"])
        fields(record, ("object", "id", "status", "model"))
        if record["object"] != "response" or not isinstance(record["status"], str):
            raise ValueError("invalid response projection")
        if report_actor != "main":
            ignored.append("report_" + report_actor)
        elif identifier(record["id"]) != expected["responseId"]:
            ignored.append("other_response")
        elif record["status"] != "completed":
            ignored.append("response_not_completed")
        else:
            model = label(record["model"])
    if "reroute" in parts:
        actor, pair = match_notification(snapshot["reroute"], expected["threadId"],
                                         expected["turnId"], legacy=True)
        if pair:
            origin, destination = pair
        else:
            ignored.append("other_thread_or_turn" if actor == "unbound" else "reroute_" + actor)
    return model, origin, destination, ignored


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate metadata fields")
    return dict(pairs)


def parse_evidence(raw: bytes, *, limit=8192) -> dict:
    if len(raw) > limit:
        raise ValueError(f"evidence exceeds {limit} bytes")
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("invalid or duplicate metadata fields") from None
    if not isinstance(obj, dict):
        raise ValueError("expected a metadata object")
    return obj


def decide(report, seen, choice, planned, event, blocked, strict, multiple=False):
    """Return evidence colour, action and concise alerts independently of actual routing."""
    reasons = ["multiple_reroute_pairs"] if multiple else []
    mismatch = report not in ("unknown", "match")
    if mismatch:
        reasons.append("report_mismatch" if specific(seen) else "ambiguous_report")
    if planned not in ("unknown", "match"):
        reasons.append("selection_conflict" if choice else "configuration_conflict")
    if blocked:
        reasons.append("blocked")
    if event and (event["to_relation"] != "match" or report != "match"):
        reasons.append("reroute_unresolved")

    if "report_mismatch" in reasons:
        return (4, "red", "hold_dependent_work", reasons,
                "同条型号报告与目标不符。保留进度，暂停依赖指定型号的步骤，核对报告来源和目标。")
    if reasons:
        return (4, "yellow", "hold_dependent_work", reasons,
                "存在未解决的型号或可用性疑点。保留进度，复核冲突，暂缓依赖指定型号的步骤。")
    if report == "match":
        return 0, "green", "report_matches_this_request_only", [], None
    colour = "blue" if choice is not None else None
    if strict:
        return (3, colour, "hold_dependent_work", ["strict_requires_report"],
                "严格模式缺少同条型号报告。只暂停依赖指定型号的步骤。")
    if colour == "blue":
        return 0, colour, "continue_with_review", [], None
    return 3, None, "independent_work_only", ["insufficient_evidence"], None


def assess(target: str, *, configured: str | None = None,
           selected: str | None = None, reported: str | None = None,
           source: str = "untrusted", same_request: bool = False,
           strict: bool = False, blocked: bool = False, rerouted_from: str | None = None,
           rerouted_to: str | None = None, same_turn: bool = False,
           evidence: dict | None = None, report_actor: str | None = None,
           reroute_actor: str | None = None, check_usage: bool = False,
           usage_reader=None, usage_prompted: bool = False,
           top_chats_reader=None, expected_chat: str | None = None,
           current_chat_only: bool = False, reader_scope: str | None = None,
           turn_snapshot: dict | None = None) -> tuple[int, dict]:
    flags = (same_request, strict, blocked, same_turn, check_usage, usage_prompted, current_chat_only)
    if not all(isinstance(flag, bool) for flag in flags):
        raise ValueError("confirmation flags must be boolean")
    goal = label(target)
    if not specific(goal):
        raise ValueError("a target must identify a specific model, including its family")
    ignored = []
    audit, multiple = None, False
    if turn_snapshot is not None:
        if (any(v is not None for v in (evidence, reported, report_actor, rerouted_from,
                                        rerouted_to, reroute_actor, usage_reader, top_chats_reader,
                                        expected_chat, reader_scope))
                or same_request or same_turn or check_usage or source != "untrusted"):
            raise ValueError("do not mix turn audit with manual evidence or usage readers")
        audit = audit_turns(turn_snapshot)
        current_chat_only = True
        usage_prompted = True  # A turn audit must not prompt for unrelated usage.
        index = audit["current_index"]
        if index is not None:
            pairs = audit["turns"][index - 1]["pairs"]
            if len(pairs) == 1:
                rerouted_from, rerouted_to = pairs[0]["from"], pairs[0]["to"]
                same_turn = True
            multiple = len(pairs) > 1
    if evidence is not None:
        if (any(v is not None for v in (reported, rerouted_from, rerouted_to, report_actor, reroute_actor))
                or same_request or same_turn or source != "untrusted"):
            raise ValueError("do not mix projected evidence with manual report or reroute flags")
        reported, rerouted_from, rerouted_to, ignored = correlate(evidence)
        same_request = reported is not None
        source = "response" if same_request else "untrusted"
        same_turn = rerouted_from is not None
    if source not in SOURCES or (reported is None and (same_request or source != "untrusted")):
        raise ValueError("invalid source or missing report")
    if any(actor is not None and actor not in ACTORS for actor in (report_actor, reroute_actor)):
        raise ValueError("invalid evidence actor")
    if reported is not None and report_actor in ("subagent", "unknown"):
        ignored.append("report_" + report_actor)
        reported, source, same_request = None, "untrusted", False
    config, choice, seen = [label(item) if item is not None else None
                            for item in (configured, selected, reported)]
    trusted = same_request and source in {"response", "message"}
    report = relation(goal, seen if trusted else None)
    planned = relation(goal, choice if choice is not None else config)
    if ((rerouted_from is None) != (rerouted_to is None) or
            (same_turn and rerouted_from is None)):
        raise ValueError("a reroute event needs both fromModel and toModel")
    if rerouted_from is not None and reroute_actor in ("subagent", "unknown"):
        ignored.append("reroute_" + reroute_actor)
        same_turn, rerouted_from, rerouted_to = False, None, None
    event = None
    if same_turn:
        origin, destination = label(rerouted_from), label(rerouted_to)
        if origin == destination or (USAGE_MODEL.fullmatch(origin) and origin.lower() == destination.lower()):
            ignored.append("equivalent_reroute")
        else:
            event = {"from": origin, "to": destination,
                     "to_relation": relation(goal, destination)}
    if seen is not None and not trusted:
        ignored.append("unbound_report")
    if rerouted_from is not None and not same_turn:
        ignored.append("unbound_reroute")
    code, colour, action, reasons, alert = decide(
        report, seen, choice, planned, event, blocked, strict, multiple)
    # Compute the main decision before consulting any aggregate. No feedback path.
    usage = None
    if current_chat_only or (check_usage and reader_scope is not None):
        usage = single_chat_usage(top_chats_reader, reader_scope, expected_chat,
                                  usage_reader, usage_prompted)
    elif check_usage:
        scoped = top_chats_reader is not None or expected_chat is not None
        if scoped and usage_reader is not None:
            usage = usage_result("invalid", [], usage_prompted, False)
        elif scoped:
            usage = read_usage(top_chats_reader, usage_prompted, scoped=True, expected_chat=expected_chat)
        else:
            usage = read_usage(usage_reader, usage_prompted)
    return code, {
        **({"turn_audit": audit} if audit is not None else {}),
        "usage_check": usage, "subject": "main",
        "evidence_status": colour, "reasons": reasons, "alert": alert, "ignored": ignored,
        "evidence_mode": "projected_metadata" if evidence is not None or audit else "supplied_labels",
        "target": goal, "configured": config, "selected": choice,
        "configured_relation": relation(goal, config), "plan_relation": planned,
        "reported": seen, "source": source, "same_request": same_request,
        "report_relation": report, "blocked": blocked, "strict": strict,
        "action": action, "reroute": event, "backend_route": "unverified",
        "scope": "caller_supplied_metadata_only" if evidence is not None or audit else "caller_supplied_labels_only",
    }


def attach_current_usage(result, *, prompted, desktop_input=None, prior_null=False,
                         top_chats_reader=None, expected_chat=None):
    """Use only after the host verified the current main chat and authorized CLI context."""
    if (result.get("usage_check") or {}).get("policy") == "current_chat_only":
        return
    try:
        # Python -I excludes the skill directory. Only load the reviewed sibling.
        folder = Path(__file__).resolve().parent
        sys.path.insert(0, str(folder))
        try:
            import current_usage
        finally:
            sys.path.pop(0)
        if Path(current_usage.__file__).resolve() != folder / "current_usage.py":
            raise ImportError("unexpected reader path")
        info = current_usage.check(desktop_input=desktop_input, prior_null=prior_null)
    except Exception:
        info = {"status": "reader_error", "models": [], "scope": None,
                "downgrade_inference": "none"}
    status = info["status"]
    alternate = {"personal_plan", "unknown_plan", "plan_not_listed", "prior_null",
                 "thread_usage_null", "no_model_breakdown"}
    info["top_chats_attempted"] = False
    if status in alternate:
        extra = read_usage(top_chats_reader, prompted, scoped=True, expected_chat=expected_chat)
        info["top_chats_attempted"] = extra["top_chats_attempted"]
        info["alternative_status"] = extra["status"]
        if extra["status"] in ("available", "partial"):
            info["estimate_status"] = status
            info.update(extra)
            status = info["status"]
    details = {
        "personal_plan": "个人套餐已跳过 CLI 单聊天估算。",
        "unknown_plan": "套餐未知，跳过估算。",
        "plan_not_listed": "此构建未列出该套餐的估算支持。",
        "prior_null": "本任务此前已返回空值，不重复查询。",
        "account_conflict": "用量账户、用户或套餐存在冲突，停止核查，不切换登录。",
        "workspace_unverified": "工作区证据不完整，已停止用量核查。",
        "invalid_desktop": "桌面端摘要不符合约定，已停止用量核查。",
        "no_chatgpt_session": "未确认当前 ChatGPT 登录，不自动登录。",
        "thread_usage_null": "threadUsage 为 null，无法区分权限不足和记录不可用。请核对聊天所属工作区，勿换号。",
        "thread_usage_missing": "响应缺少 threadUsage 字段，请核对协议版本。",
        "thread_mismatch": "返回的聊天不符，已丢弃。",
        "no_model_breakdown": "当前聊天未提供可识别的型号分组。",
        "no_current_thread": "没有可用的当前聊天标识。",
        "access_unavailable": "当前登录没有可用的访问权限。",
        "recheck_cli_and_schema": "CLI 文件有变化，需重新核对签名与协议。",
        "partial": "仅显示可识别的部分型号。",
    }
    hint = USAGE_HINT
    if status == "personal_plan":
        detail = {
            "no_reader": "本次未接入单聊天读取器。",
            "unbound_chat": "未独立确认当前聊天，未调用读取器。",
            "other_chat": "返回的聊天不符，已丢弃。",
            "denied": "缺少单聊天读取权限。",
            "empty": "未提供型号。",
            "timeout": "读取超时。",
        }.get(info["alternative_status"], "未取得可核实的单聊天摘要。")
        hint = (detail + "若可见，可手动查看桌面端 Settings → Usage & billing → Analytics → Top chats。"
                "CLI 可选 /usage → View analytics → Chats，会加载多条本地聊天。统计可能含子代理。")
    if status in {"account_conflict", "workspace_unverified", "invalid_desktop",
                  "no_chatgpt_session", "thread_mismatch", "access_unavailable"}:
        hint = ""
    info["hint"] = None if prompted or status == "available" else (
        details.get(status, "本次无法核实当前聊天用量。") + hint)
    result["usage_check"] = info


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--target", required=True, help="exact target, e.g. '6.3 Astra'")
    parser.add_argument("--configured", help="default setting, not evidence of a response")
    parser.add_argument("--selected", help="current explicit selection, overrides default")
    parser.add_argument("--rerouted-from", help="official model/rerouted fromModel")
    parser.add_argument("--rerouted-to", help="official model/rerouted toModel")
    parser.add_argument("--same-turn", action="store_true",
                        help="caller matched the main thread and turn for this event")
    parser.add_argument("--reported", help="label observed on a response")
    parser.add_argument("--source", choices=SOURCES, default="untrusted")
    parser.add_argument("--same-request", action="store_true",
                        help="caller has bound official metadata to this main request")
    parser.add_argument("--strict", action="store_true",
                        help="hold model-dependent work without a matching report")
    parser.add_argument("--blocked", action="store_true",
                        help="explicit service limit, unavailable model or fallback warning")
    parser.add_argument("--report-actor", choices=ACTORS, help="origin of a manual per-response report")
    parser.add_argument("--reroute-actor", choices=ACTORS, help="origin of a manual reroute notice")
    parser.add_argument("--current-chat-only", action="store_true",
                        help="use only pre-scoped evidence, exclude CLI analytics and account queries")
    parser.add_argument("--check-usage", action="store_true", help="show fallback if no chat usage reader")
    parser.add_argument("--usage-prompted", action="store_true", help="already prompted during this task")
    parser.add_argument("--desktop-stdin", action="store_true",
                        help="compare an authorized host projection from a private pipe")
    parser.add_argument("--prior-null", action="store_true",
                        help="skip a repeated estimate after a null for this chat and context")
    input_mode = parser.add_mutually_exclusive_group()
    input_mode.add_argument("--turns-stdin", action="store_true",
                            help="audit current-chat notification projections from stdin, up to 65536 bytes")
    input_mode.add_argument("--evidence-stdin", action="store_true",
                            help="read projected per-response evidence from stdin, up to 8192 bytes")
    input_mode.add_argument("--usage-stdin", action="store_true",
                            help="read one projected chat summary from stdin, up to 8192 bytes")
    input_mode.add_argument("--current-usage", action="store_true",
                            help="host confirms own authorized current main chat, read it once via Codex")
    args = vars(parser.parse_args())
    current = args.pop("current_usage")
    desktop = args.pop("desktop_stdin")
    prior = args.pop("prior_null")
    if args["current_chat_only"] and (current or desktop or prior or args["usage_stdin"]):
        parser.error("current-chat-only excludes account queries, estimates and usage input")
    if (desktop or prior) and not current:
        parser.error("desktop and prior-null options require --current-usage")
    if current and args["check_usage"]:
        parser.error("choose one usage mode")
    if args.pop("usage_stdin"):
        args["check_usage"] = True
        args["usage_reader"] = lambda: parse_evidence(sys.stdin.buffer.read(8193))
    try:
        if args.pop("turns_stdin"):
            args["turn_snapshot"] = parse_evidence(sys.stdin.buffer.read(65537), limit=65536)
        if args.pop("evidence_stdin"):
            args["evidence"] = parse_evidence(sys.stdin.buffer.read(8193))
        code, result = assess(**args)
    except ValueError as exc:
        parser.error(str(exc))
    if current:
        attach_current_usage(result, prompted=args["usage_prompted"], prior_null=prior,
                             desktop_input=sys.stdin.buffer if desktop else None)
    print(json.dumps(result, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
