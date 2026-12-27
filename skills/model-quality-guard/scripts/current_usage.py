"""One current-chat estimate via the official Codex stdio protocol. Optional Windows adapter.
Use only after the host independently confirms the current main chat ID. No login, account fallback or model request.
The installed, signed CLI uses its own existing session. Never supply a thread ID.
"""
import hashlib
import json
import os
from pathlib import Path
import queue
import re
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
    return "usage_rpc_error" if rpc_id == 2 else "initialize_error"


def read_current():
    thread = os.environ.get("CODEX_THREAD_ID")
    scoped = request_for(thread)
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
    replies = queue.Queue(maxsize=3)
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
                if obj["id"] in (1, 2):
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
            "name": "model_quality_guard", "title": "Local chat usage check", "version": "1.4.0"}}})
        send({"method": "initialized"})
        return project(send(scoped), thread)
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


def check():
    """Expose only status and model labels. No polling, account discovery or switch."""
    try:
        return read_current()
    except Unavailable as exc:
        status = str(exc)
    except (queue.Empty, subprocess.TimeoutExpired):
        status = "timeout"
    except (OSError, ValueError, subprocess.SubprocessError):
        status = "local_error"
    return {"status": status, "source": "app-server.threadUsage", "models": [],
            "scope": None, "actor": "unattributed", "backend_route": "unverified",
            "downgrade_inference": "none"}


def main():
    if sys.argv[1:] != ["--current-main"]:
        print(json.dumps({"status": "requires_verified_main_context", "models": []}))
        return 2
    info = check()
    if info["status"] != "available":
        info["hint"] = "View usage or Top chats. No per-response inference."
    print(json.dumps(info))
    return 0 if info["models"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
