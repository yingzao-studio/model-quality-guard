"""Local hints only. No external command, network request, or hardware workload."""
import argparse
import json
import os
import re
import shutil
import sys

REACH = ("unknown", "ok", "failed", "forbidden")
DAEMON_STATES = ("unknown", "running", "stopped", "unsupported", "unavailable")
TOOLS = ("codex", "pwsh", "node", "git", "nvidia-smi", "rocm-smi", "xpu-smi")


def version(value, *, observed=False):
    if value is None:
        return None
    if isinstance(value, str) and observed:
        value = value.strip().removeprefix("codex-cli ")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2}", value):
        raise ValueError("use a plain x.y.z release, review previews and other channels manually")
    return tuple(map(int, value.split(".")))


def cli_advice(cli, minimum, stable, current_minimum, current_release):
    """Caller supplies independently checked sources. This does not check login or runtime."""
    if not all(isinstance(v, bool) for v in (current_minimum, current_release)):
        raise ValueError("source flags must be boolean")
    if (current_minimum and minimum is None) or (current_release and stable is None):
        raise ValueError("each verified source requires its corresponding version")
    installed = version(cli, observed=True)
    floor, release = version(minimum), version(stable)
    if installed is None and (floor or release):
        raise ValueError("observe --cli before comparing versions")
    check = relation = "unknown"
    if floor:
        check = "below_minimum" if installed < floor else "meets_supplied_minimum"
    if current_release:
        relation = ("newer_available" if installed < release else
                    "same" if installed == release else "local_ahead")
    if installed is None:
        notice = "check_local_version"
    elif relation == "local_ahead" or (current_minimum and current_release and release < floor):
        notice = "check_sources_and_channel"
    elif not current_minimum:
        notice = "verify_minimum"
    elif installed < floor:
        notice = "below_verified_minimum"
    elif relation == "newer_available":
        notice = "review_optional_update"
    else:
        notice = "minimum_met_only"
    return {"cli_check": check, "stable_relation": relation, "cli_notice": notice,
            "compatibility": "unverified"}


def runtime_relation(cli, daemon_status, daemon_cli, app_server):
    """Compare observations only for a running daemon. Never infer which session it serves."""
    if daemon_status not in DAEMON_STATES:
        raise ValueError("unrecognized daemon status")
    # Validate every supplied field before returning any caller observations.
    installed = version(cli, observed=True)
    daemon = version(daemon_cli, observed=True)
    running = version(app_server)
    if daemon_status != "running" or installed is None:
        return "unknown"
    if daemon is not None and daemon != installed:
        return "cli_source_conflict"
    if running is None:
        return "unknown"
    if running == installed:
        return "same"
    return "server_older" if running < installed else "server_newer"


def plan(web="unknown", local="unknown", gpu="unknown", needs_gpu=False,
         offline=False, cli=None, minimum=None, stable=None,
         minimum_verified=False, release_verified=False, daemon_status="unknown",
         daemon_cli=None, app_server=None) -> dict:
    """Reachability applies only to the tested action, target and execution surface."""
    if not all(isinstance(v, bool) for v in (offline, needs_gpu, minimum_verified, release_verified)):
        raise ValueError("environment flags must be boolean")
    if (minimum_verified and minimum is None) or (release_verified and stable is None):
        raise ValueError("each verified source requires its corresponding version")
    network = "offline"
    if not offline:
        if web == "ok":
            network = "verified_web_tool"
        elif local == "ok":
            network = "verified_local_target_only"
    advice = cli_advice(cli, minimum, stable, minimum_verified and network != "offline",
                        release_verified and network != "offline")
    runtime = runtime_relation(cli, daemon_status, daemon_cli, app_server)
    if runtime == "cli_source_conflict":
        advice["cli_notice"] = "check_sources_and_channel"
    elif runtime in ("server_older", "server_newer") and advice["cli_notice"] in (
            "minimum_met_only", "review_optional_update"):
        advice["cli_notice"] = "check_running_service"
    return {
        "network": network,
        "compute": "gpu_eligible" if needs_gpu and gpu == "workload_verified" else "cpu_or_manual",
        "runtime_relation": runtime,
        **advice,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--web", choices=REACH, default="unknown", help="authorized web tool result")
    p.add_argument("--local", choices=REACH, default="unknown", help="local target result")
    p.add_argument("--offline", action="store_true", help="explicit no-network instruction")
    p.add_argument("--gpu", choices=("unknown", "visible", "failed", "workload_verified"),
                   default="unknown", help="observation for the current workload")
    p.add_argument("--needs-gpu", action="store_true")
    p.add_argument("--cli", help="observed CLI version")
    p.add_argument("--daemon-status", choices=DAEMON_STATES, default="unknown")
    p.add_argument("--daemon-cli", help="cliVersion reported by daemon version")
    p.add_argument("--app-server", help="appServerVersion from the running daemon")
    p.add_argument("--minimum", help="minimum for this exact model, product and login method")
    p.add_argument("--minimum-verified", action="store_true", help="official requirement checked now")
    p.add_argument("--stable", help="version in the official stable release channel")
    p.add_argument("--release-verified", action="store_true", help="official stable release checked now")
    args = vars(p.parse_args())
    try:
        decision = plan(**args)
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps({
        "runtime": {"platform": sys.platform, "python": sys.version.split()[0],
                    "logical_cpu_hint": os.cpu_count()},
        "on_path_only": {name: bool(shutil.which(name)) for name in TOOLS},
        "caller_observations": args, "plan": decision,
        "mcp": "check_in_host", "permissions": "unchanged",
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
