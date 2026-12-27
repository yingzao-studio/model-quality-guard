"""Classify supplied model labels. No calls to a provider or changes to routing."""
import argparse
import json
import re
import sys

DISPLAY = re.compile(
    r"(?:gpt(?: +|[\u2010\u2011-]))?([0-9]{1,4})\.([0-9]{1,4})(?: +|[\u2010\u2011-])(astra|sol|terra)",
    re.I | re.ASCII,
)
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./:@+-]{0,159}")
MOVING = {"auto", "automatic", "default", "latest", "unknown", "none", "null"}
SOURCES = ("response", "message", "untrusted")


def label(value: str) -> str:
    """Normalize supported GPT display names. Keep other IDs opaque and case-sensitive."""
    if not isinstance(value, str):
        raise ValueError("expected a model label")
    value = value.strip()
    match = DISPLAY.fullmatch(value)
    if match:
        return f"gpt-{match[1]}.{match[2]}-{match[3].lower()}"
    if not ID.fullmatch(value):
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
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ValueError("expected a nonempty opaque correlation alias")
    return value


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
        record = snapshot["response"]
        fields(record, ("object", "id", "status", "model"))
        if record["object"] != "response" or not isinstance(record["status"], str):
            raise ValueError("invalid response projection")
        if identifier(record["id"]) != expected["responseId"]:
            ignored.append("other_response")
        elif record["status"] != "completed":
            ignored.append("response_not_completed")
        else:
            model = label(record["model"])
    if "reroute" in parts:
        event = snapshot["reroute"]
        fields(event, ("method", "params"))
        if event["method"] != "model/rerouted":
            raise ValueError("expected model/rerouted")
        params = event["params"]
        fields(params, ("threadId", "turnId", "fromModel", "toModel"))
        thread, turn = identifier(params["threadId"]), identifier(params["turnId"])
        if thread != expected["threadId"] or turn != expected["turnId"]:
            ignored.append("other_thread_or_turn")
        else:
            origin, destination = label(params["fromModel"]), label(params["toModel"])
    return model, origin, destination, ignored


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate metadata fields")
    return dict(pairs)


def parse_evidence(raw: bytes) -> dict:
    if len(raw) > 8192:
        raise ValueError("evidence exceeds 8192 bytes")
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("invalid or duplicate metadata fields") from None
    if not isinstance(obj, dict):
        raise ValueError("expected a metadata object")
    return obj


def decide(report, seen, choice, planned, event, blocked, strict):
    """Return evidence colour, action and concise alerts independently of actual routing."""
    reasons = []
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
           evidence: dict | None = None) -> tuple[int, dict]:
    if not all(isinstance(flag, bool) for flag in (same_request, strict, blocked, same_turn)):
        raise ValueError("confirmation flags must be boolean")
    goal = label(target)
    if not specific(goal):
        raise ValueError("a target must identify a specific model, including its family")
    ignored = []
    if evidence is not None:
        if (any(v is not None for v in (reported, rerouted_from, rerouted_to))
                or same_request or same_turn or source != "untrusted"):
            raise ValueError("do not mix projected evidence with manual report or reroute flags")
        reported, rerouted_from, rerouted_to, ignored = correlate(evidence)
        same_request = reported is not None
        source = "response" if same_request else "untrusted"
        same_turn = rerouted_from is not None
    if source not in SOURCES or (reported is None and (same_request or source != "untrusted")):
        raise ValueError("invalid source or missing report")
    config, choice, seen = [label(item) if item is not None else None
                            for item in (configured, selected, reported)]
    trusted = same_request and source in {"response", "message"}
    report = relation(goal, seen if trusted else None)
    planned = relation(goal, choice if choice is not None else config)
    if ((rerouted_from is None) != (rerouted_to is None) or
            (same_turn and rerouted_from is None)):
        raise ValueError("a reroute event needs both fromModel and toModel")
    event = None
    if same_turn:
        destination = label(rerouted_to)
        event = {"from": label(rerouted_from), "to": destination,
                 "to_relation": relation(goal, destination)}
    if seen is not None and not trusted:
        ignored.append("unbound_report")
    if rerouted_from is not None and not same_turn:
        ignored.append("unbound_reroute")
    code, colour, action, reasons, alert = decide(
        report, seen, choice, planned, event, blocked, strict)
    return code, {
        "evidence_status": colour, "reasons": reasons, "alert": alert, "ignored": ignored,
        "evidence_mode": "projected_metadata" if evidence is not None else "supplied_labels",
        "target": goal, "configured": config, "selected": choice,
        "configured_relation": relation(goal, config), "plan_relation": planned,
        "reported": seen, "source": source, "same_request": same_request,
        "report_relation": report, "blocked": blocked, "strict": strict,
        "action": action, "reroute": event, "backend_route": "unverified",
        "scope": "caller_supplied_metadata_only" if evidence is not None else "caller_supplied_labels_only",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--target", required=True, help="exact target, e.g. '6.3 Astra'")
    parser.add_argument("--configured", help="default setting, not evidence of a response")
    parser.add_argument("--selected", help="current explicit selection, overrides default")
    parser.add_argument("--rerouted-from", help="official model/rerouted fromModel")
    parser.add_argument("--rerouted-to", help="official model/rerouted toModel")
    parser.add_argument("--same-turn", action="store_true",
                        help="caller matched an official event to both threadId and turnId")
    parser.add_argument("--reported", help="label observed on a response")
    parser.add_argument("--source", choices=SOURCES, default="untrusted")
    parser.add_argument("--same-request", action="store_true",
                        help="caller has bound official metadata to this request")
    parser.add_argument("--strict", action="store_true",
                        help="hold model-dependent work without a matching report")
    parser.add_argument("--blocked", action="store_true",
                        help="explicit service limit, unavailable model or fallback warning")
    parser.add_argument("--evidence-stdin", action="store_true",
                        help="read a minimal de-identified JSON projection from stdin, up to 8192 bytes")
    args = vars(parser.parse_args())
    try:
        if args.pop("evidence_stdin"):
            args["evidence"] = parse_evidence(sys.stdin.buffer.read(8193))
        code, result = assess(**args)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
