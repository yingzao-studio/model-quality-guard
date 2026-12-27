"""Classify supplied model labels. No calls to a provider or changes to routing."""
import argparse
import json
import re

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


def assess(target: str, *, configured: str | None = None,
           selected: str | None = None, reported: str | None = None,
           source: str = "untrusted", same_request: bool = False,
           strict: bool = False, blocked: bool = False, rerouted_from: str | None = None,
           rerouted_to: str | None = None, same_turn: bool = False) -> tuple[int, dict]:
    if not all(isinstance(flag, bool) for flag in (same_request, strict, blocked, same_turn)):
        raise ValueError("confirmation flags must be boolean")
    goal = label(target)
    if (re.split(r"[./_:@+-]", goal.lower())[-1] in MOVING
            or re.fullmatch(r"[0-9.]+", goal)):
        raise ValueError("a target must identify a specific model, including its family")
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
    unresolved_event = event is not None and (event["to_relation"] != "match" or report != "match")
    conflict = (report not in ("unknown", "match") or
                planned not in ("unknown", "match") or blocked or unresolved_event)
    if conflict:
        code, action = 4, "hold_dependent_work"
    elif report == "unknown":
        code = 3
        action = "hold_dependent_work" if strict else "independent_work_only"
    else:
        code, action = 0, "report_matches_this_request_only"
    return code, {
        "target": goal, "configured": config, "selected": choice,
        "configured_relation": relation(goal, config), "plan_relation": planned,
        "reported": seen, "source": source, "same_request": same_request,
        "report_relation": report, "blocked": blocked, "strict": strict,
        "action": action, "reroute": event, "backend_route": "unverified",
        "scope": "caller_supplied_labels_only",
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
    try:
        code, result = assess(**vars(parser.parse_args()))
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
