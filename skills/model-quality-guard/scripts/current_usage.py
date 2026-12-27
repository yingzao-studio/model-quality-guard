"""Plan-aware current-chat checks via the official Codex stdio protocol. Optional Windows adapter.
Use only after the host independently confirms the current main chat ID. No login, account fallback or model request.
The installed, signed CLI uses its own existing session. Never supply a thread ID.
"""
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import stat
import subprocess
import sys
import threading
import time

# Locally verified OpenAI-signed Windows CLI 0.169.0 and its public schema.
# Refuse changed binaries until signature AND scoped schema have been checked again.
DIGEST = "CE1945EB440B5481ED1233EBAF32B7056EE7E4E452FA62FFE1CBFB26103CDEE0".lower()
THREAD = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.ASCII | re.I)
MODEL = re.compile(r"(?:gpt-[0-9]|o[1-9]|codex-[a-z0-9])[a-z0-9._-]{0,79}", re.I | re.ASCII)
MOVING = {"auto", "automatic", "default", "latest", "unknown", "none", "null"}


class Unavailable(Exception):
    """Only fixed, nonsensitive reason codes may be used."""


def request_for(thread):
    if not isinstance(thread, str) or not THREAD.fullmatch(thread) or not thread.strip("0-"):
        raise Unavailable("no_current_thread")
    return {"id": 2, "method": "account/usage/read", "params": {"threadId": thread}}


def decode(line):
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate key")
        return obj
    return json.loads(line, object_pairs_hook=unique)


def project(result, expected):
    request_for(expected)
    if not isinstance(result, dict) or "threadUsage" not in result:
        raise Unavailable("thread_usage_missing")
    row = result["threadUsage"]
    if row is None:
        raise Unavailable("thread_usage_null")
    if not isinstance(row, dict):
        raise Unavailable("thread_usage_invalid")
    if row.get("threadId") != expected:
        raise Unavailable("thread_mismatch")
    groups = row.get("groups")
    if not isinstance(groups, list) or len(groups) > 512:
        raise Unavailable("invalid_groups")
    models = []
    partial = False
    for entry in groups:
        value = entry.get("model") if isinstance(entry, dict) else None
        if (not isinstance(value, str) or not MODEL.fullmatch(value)
                or re.split(r"[._-]", value.lower())[-1] in MOVING):
            partial = True
        elif value not in models:
            models.append(value)
    if len(models) > 64:
        raise Unavailable("too_many_models")
    if not models:
        raise Unavailable("no_model_breakdown")
    return {"status": "partial" if partial else "available", "models": models,
            "thread_match": True, "source": "app-server.threadUsage",
            "scope": "chat_estimate", "actor": "unattributed",
            "backend_route": "unverified", "downgrade_inference": "none"}


def checked_cli():
    if sys.platform != "win32":
        raise Unavailable("unverified_platform")
    home = os.environ.get("CODEX_HOME")
    if home and Path(home).resolve() != (Path.home() / ".codex").resolve():
        raise Unavailable("unverified_profile")
    exe = Path.home() / "AppData/Local/Programs/OpenAI/Codex/bin/codex.exe"
    h = hashlib.sha256()
    with exe.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    if h.hexdigest() != DIGEST:
        raise Unavailable("recheck_cli_and_schema")
    return exe


def classify_error(reason, rpc_id):
    if any(word in reason for word in ("login", "sign in", "auth", "401", "403")):
        return "access_unavailable"
    if "timed out" in reason or "timeout" in reason:
        return "timeout"
    if any(word in reason for word in ("network", "connect", "dns", "transport")):
        return "connection_error"
    return {1: "initialize_error", 2: "usage_rpc_error", 3: "account_error",
            4: "comparison_error"}.get(rpc_id, "unexpected_reply")


# Pinned to the reviewed build's PlanType and thread_usage_is_available.
PERSONAL = {"free", "go", "plus", "pro", "prolite", "promax"}
ESTIMATES = {"business", "ent26", "enterprise_cbp_usage_based", "enterprise_cbp_automation"}
ORGANIZATION = ESTIMATES | {"team", "enterprise", "edu", "edu_plus",
                            "self_serve_business_prolite", "self_serve_business_usage_based"}


def family(plan):
    if isinstance(plan, str):
        if plan in PERSONAL:
            return "personal"
        if plan in ORGANIZATION:
            return "organization"
    return "unknown"


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value) is not None


def desktop_projection(stream):
    """One ephemeral projection from a trusted local host, never a whole account response."""
    raw = stream.read(4097)
    if len(raw) > 4096:
        raise ValueError("oversize")
    obj = decode(raw)
    if not isinstance(obj, dict) or set(obj) != {"accountId", "userId", "bound", "planType", "windows"}:
        raise ValueError("unexpected fields")
    if not isinstance(obj["bound"], bool):
        raise ValueError("invalid binding")
    for key in ("accountId", "userId", "planType"):
        if obj[key] is not None and not identifier(obj[key]):
            raise ValueError("invalid identity")
    windows = obj["windows"]
    if (not isinstance(windows, list) or len(windows) > 32 or
            any(not isinstance(w, list) or len(w) != 2 or
                any(type(n) is not int or n <= 0 for n in w) for w in windows)):
        raise ValueError("invalid windows")
    return obj


def reset_windows(snapshot):
    buckets = snapshot.get("rateLimitsByLimitId") or {"default": snapshot.get("rateLimits")}
    if not isinstance(buckets, dict):
        return []
    result = []
    for item in buckets.values():
        if not isinstance(item, dict):
            continue
        for name in ("primary", "secondary"):
            w = item.get(name)
            if isinstance(w, dict):
                pair = [w.get("windowDurationMins"), w.get("resetsAt")]
                if all(type(n) is int and n > 0 for n in pair):
                    result.append(pair)
    return sorted(result)


def compare(left, right):
    if not left or not right:
        return "unknown"
    return "match" if left == right else "different"


def match_desktop(send, desktop, account, plan, evidence):
    """An accountId identifies the usage workspace. Compare userId independently."""
    if not desktop["bound"] or not identifier(desktop["accountId"]):
        return "workspace_unverified"
    if family(plan) != "unknown" and family(desktop["planType"]) != "unknown":
        evidence["plan_relation"] = compare(plan, desktop["planType"])
    user = account.get("userId")
    if identifier(user):
        evidence["user"] = compare(user, desktop["userId"])
    if evidence["user"] == "different" or evidence["plan_relation"] == "different":
        return "account_conflict"
    limits = send({"id": 4, "method": "account/rateLimits/read",
                   "params": {"excludeResetCreditDetails": True, "supportsLunaReserve": False}})
    # Both true and false carry the binding signal. This is never a grant.
    if not isinstance(limits.get("ordinaryUsageAllowed"), bool):
        return "workspace_unverified"
    current = limits.get("accountId")
    if identifier(current):
        evidence["workspace"] = compare(current, desktop["accountId"])
    evidence["reset_windows"] = compare(reset_windows(limits), sorted(desktop["windows"]))
    primary = limits.get("rateLimits")
    limit_plan = primary.get("planType") if isinstance(primary, dict) else None
    if family(limit_plan) != "unknown" and family(plan) != "unknown":
        evidence["cli_snapshot_plan_relation"] = compare(plan, limit_plan)
    if evidence["workspace"] == "different" or evidence["cli_snapshot_plan_relation"] == "different":
        return "account_conflict"
    if evidence["workspace"] != "match":
        return "workspace_unverified"
    return None


def unavailable(status):
    return {"status": status, "source": None, "models": [], "scope": None,
            "actor": "unattributed", "backend_route": "unverified", "downgrade_inference": "none"}


def query(send, thread, desktop, prior_null):
    scoped = request_for(thread)
    account = send({"id": 3, "method": "account/read", "params": {"refreshToken": False}})
    profile = account.get("account")
    evidence = {"plan_family": "unknown", "workspace": "unknown", "user": "unknown",
                "plan_relation": "unknown", "cli_snapshot_plan_relation": "unknown",
                "reset_windows": "unknown"}
    attempted = False
    try:
        if not isinstance(profile, dict) or profile.get("type") != "chatgpt":
            raise Unavailable("no_chatgpt_session")
        plan = profile.get("planType")
        kind = evidence["plan_family"] = family(plan)
        if desktop is not None:
            reason = match_desktop(send, desktop, account, plan, evidence)
            if reason:
                raise Unavailable(reason)
        if kind == "personal":
            raise Unavailable("personal_plan")
        if kind == "unknown":
            raise Unavailable("unknown_plan")
        if plan not in ESTIMATES:
            raise Unavailable("plan_not_listed")
        if prior_null:
            raise Unavailable("prior_null")
        attempted = True
        result = project(send(scoped), thread)
    except Unavailable as exc:
        result = unavailable(str(exc))
    except (queue.Empty, subprocess.TimeoutExpired):
        result = unavailable("timeout")
    except (OSError, ValueError, subprocess.SubprocessError):
        result = unavailable("local_error")
    result.update(account_check=evidence, thread_requested=attempted)
    return result


def read_current(desktop=None, prior_null=False):
    thread = os.environ.get("CODEX_THREAD_ID")
    request_for(thread)
    exe = checked_cli()
    # Never copy potentially credential-bearing proxy settings or bypass a configured proxy.
    if any(k.upper() in {"HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY"}
           for k in os.environ):
        raise Unavailable("proxy_environment_not_reviewed")
    # No API keys, provider overrides or debug variables passed to the child.
    keys = ("SYSTEMROOT", "WINDIR", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
            "PATHEXT", "TEMP", "TMP", "PATH", "COMSPEC", "HOMEDRIVE", "HOMEPATH",
            "HOME", "CODEX_HOME")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    proc = subprocess.Popen([str(exe), "app-server", "--listen", "stdio://"],
                            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    replies = queue.Queue(maxsize=5)
    deadline = time.monotonic() + 35

    def receive():
        try:
            for _ in range(128):
                line = proc.stdout.readline(1024 * 1024 + 1)
                if not line or len(line) > 1024 * 1024:
                    break
                obj = decode(line)
                if not isinstance(obj, dict) or "method" in obj or type(obj.get("id")) is not int:
                    continue
                if obj["id"] in (1, 2, 3, 4):
                    replies.put_nowait(obj)
                    if obj["id"] == 2:
                        return
        except (OSError, ValueError, queue.Full, RecursionError):
            pass
        if not replies.full():
            replies.put_nowait(None)

    def send(msg):
        proc.stdin.write(json.dumps(msg).encode("ascii") + b"\n")
        proc.stdin.flush()
        if "id" not in msg:
            return
        obj = replies.get(timeout=max(0.0, deadline - time.monotonic()))
        if not obj or obj["id"] != msg["id"]:
            raise Unavailable("unexpected_reply")
        if "error" in obj:
            # Never print server errors, URLs or raw usage records.
            error = obj["error"]
            reason = str(error.get("message", "")).lower() if isinstance(error, dict) else ""
            raise Unavailable(classify_error(reason, msg["id"]))
        if not isinstance(obj.get("result"), dict):
            raise Unavailable("invalid_result")
        return obj["result"]

    try:
        threading.Thread(target=receive, daemon=True).start()
        send({"id": 1, "method": "initialize", "params": {"clientInfo": {
            "name": "model_quality_guard", "title": "Local chat usage check", "version": "1.8.1"}}})
        send({"method": "initialized"})
        return query(send, thread, desktop, prior_null)
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # Only the short-lived stdio child launched above.
            proc.terminate()
            proc.wait(timeout=5)
        proc.stdout.close()


def check(*, desktop_input=None, prior_null=False):
    """Check the plan first. Desktop metadata stays in memory and is never echoed."""
    desktop = None
    if desktop_input is not None:
        try:
            # Both CLI entry points require a pipe. In-process callers can
            # also supply a memory buffer, never a file redirected to stdin.
            in_memory = (desktop_input is not getattr(sys.stdin, "buffer", None)
                         and callable(getattr(desktop_input, "getbuffer", None)))
            if desktop_input.isatty() or (not in_memory and
                    not stat.S_ISFIFO(os.fstat(desktop_input.fileno()).st_mode)):
                raise ValueError("requires a private pipe")
            desktop = desktop_projection(desktop_input)
        except (AttributeError, OSError, ValueError, RecursionError, TypeError, OverflowError):
            return unavailable("invalid_desktop")
    try:
        if desktop is None and not prior_null:
            return read_current()
        return read_current(desktop, prior_null)
    except Unavailable as exc:
        return unavailable(str(exc))
    except (queue.Empty, subprocess.TimeoutExpired):
        return unavailable("timeout")
    except (OSError, ValueError, subprocess.SubprocessError):
        return unavailable("local_error")


def main():
    args = sys.argv[1:]
    if ("--current-main" not in args or len(set(args)) != len(args) or
            set(args) - {"--current-main", "--desktop-stdin", "--prior-null"}):
        print(json.dumps({"status": "requires_verified_main_context", "models": []}))
        return 2
    info = check(desktop_input=sys.stdin.buffer if "--desktop-stdin" in args else None,
                 prior_null="--prior-null" in args)
    if info["status"] != "available":
        if info["status"] in ("account_conflict", "invalid_desktop", "workspace_unverified",
                              "no_chatgpt_session", "thread_mismatch", "access_unavailable"):
            info["hint"] = "Stop the usage check. Keep the current login."
        elif info["status"] == "personal_plan":
            info["hint"] = ("No Top chats lookup here. If visible, manually check desktop Top chats "
                            "or CLI /usage > View analytics > Chats (loads multiple chats).")
        else:
            info["hint"] = "View usage or Top chats. No per-response inference."
    print(json.dumps(info))
    return 0 if info["models"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
