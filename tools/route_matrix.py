"""Offline contract check. Check the four evidence levels in a trusted checkout."""
from collections import Counter
from itertools import product
from pathlib import Path
import runpy
import sys

TARGET, OTHER = "gpt-6.3-astra", "gpt-6.2-astra"
OPTIONS = (None, TARGET, OTHER)
FLAGS = (False, True)
REPORTS = [(None, "untrusted", False), *product((TARGET, OTHER), ("response", "untrusted"), FLAGS)]
EVENTS = [(None, None, False)] + [
    (a, b, bound) for a, b in ((TARGET, OTHER), (OTHER, TARGET)) for bound in FLAGS
]


def expected(configured, selected, report, event, strict, blocked):
    name, source, bound = report
    valid = name if bound and source == "response" else None
    relation = {None: "unknown", TARGET: "match", OTHER: "older_astra"}[valid]
    rerouted = event[2] and not (event[1] == TARGET and valid == TARGET)
    if valid == OTHER:
        return "red", 4, relation
    if blocked or (selected or configured) == OTHER or rerouted:
        return "yellow", 4, relation
    if valid == TARGET:
        return "green", 0, relation
    if selected == TARGET:
        return "blue", 3 if strict else 0, relation
    return None, 3, relation


def main(root):
    sys.dont_write_bytecode = True
    assess = runpy.run_path(str(root / "scripts" / "route.py"))["assess"]
    counts = Counter()
    for case in product(OPTIONS, OPTIONS, REPORTS, EVENTS, FLAGS, FLAGS):
        cfg, sel, report, event, strict, blocked = case
        level, code, relation = expected(*case)
        rc, info = assess(TARGET, configured=cfg, selected=sel, strict=strict, blocked=blocked,
                          reported=report[0], source=report[1], same_request=report[2],
                          rerouted_from=event[0], rerouted_to=event[1], same_turn=event[2])
        want = (level, code, relation, "unverified", event[2])
        got = (info["evidence_status"], rc, info["report_relation"], info["backend_route"],
               info["reroute"] is not None)
        if got != want:
            raise AssertionError((case, "expected", want, "got", got))
        action = {
            0: "continue_with_review" if level == "blue" else "report_matches_this_request_only",
            3: "hold_dependent_work" if strict else "independent_work_only",
            4: "hold_dependent_work",
        }[code]
        if info["action"] != action:
            raise AssertionError((case, "expected", action, "got", info["action"]))
        counts[level or "unclassified", code] += 1
    if sum(counts.values()) != 1620:
        raise AssertionError("unexpected number of cases")
    print(f"Passed {sum(counts.values())} combinations", dict(sorted(counts.items())))


if __name__ == "__main__":
    main(Path(__file__).resolve().parents[1] / "skills" / "model-quality-guard")
