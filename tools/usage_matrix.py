"""Offline checks that chat usage and other actors cannot change a main decision."""
from itertools import product
from pathlib import Path
import runpy

TARGET, OTHER = "gpt-6.3-astra", "gpt-6.2-astra"
SIGNALS = [(None, None), *product(("main", "subagent", "unknown"), (TARGET, OTHER))]
USAGE = ("no_reader", "missing", "empty", "account", "other_chat", "target", "other", "mixed")


def sample(kind):
    if kind == "missing":
        return None
    if kind == "account":
        return {"source": "by_model"}
    models = {"empty": [], "other_chat": [OTHER], "target": [TARGET],
              "other": [OTHER], "mixed": [OTHER, TARGET]}
    return {"source": "top_chats", "expectedChat": "idA",
            "chat": "idB" if kind == "other_chat" else "idA", "models": models[kind]}


def expected(selected, strict, report, event):
    main_report = report[1] if report[0] == "main" else None
    main_event = event[1] if event[0] == "main" else None
    hold = "hold_dependent_work"
    if main_report == OTHER:
        return "red", 4, hold
    if main_event and (main_event != TARGET or main_report != TARGET):
        return "yellow", 4, hold
    if main_report == TARGET:
        return "green", 0, "report_matches_this_request_only"
    if selected:
        return ("blue", 3, hold) if strict else ("blue", 0, "continue_with_review")
    return None, 3, hold if strict else "independent_work_only"


def check_case(assess, selected, strict, report, event, kind):
    calls = 0

    def read():
        nonlocal calls
        calls += 1
        return sample(kind)

    args = {}
    if report[0]:
        args.update(report_actor=report[0], reported=report[1], source="response", same_request=True)
    if event[0]:
        args.update(reroute_actor=event[0], same_turn=True, rerouted_to=event[1],
                    rerouted_from=OTHER if event[1] == TARGET else TARGET)
    code, info = assess(TARGET, selected=selected, strict=strict, check_usage=True,
                        usage_reader=None if kind == "no_reader" else read, **args)
    want = expected(selected, strict, report, event)
    got = info["evidence_status"], code, info["action"]
    if got != want or info["backend_route"] != "unverified" or calls > 1:
        raise AssertionError((selected, strict, report, event, kind, "expected", want,
                              "got", got, info["backend_route"], "reads", calls))
    return calls


def main():
    root = Path(__file__).resolve().parents[1]
    assess = runpy.run_path(str(root / "skills" / "model-quality-guard" / "scripts" / "route.py"))["assess"]
    cases = product((None, TARGET), (False, True), SIGNALS, SIGNALS, USAGE)
    checked = 0
    exercised = set()
    for case in cases:
        if check_case(assess, *case):
            exercised.add(case[-1])
        checked += 1
    if checked != 1568 or exercised != set(USAGE) - {"no_reader"}:
        raise AssertionError(("incomplete usage coverage", checked, sorted(exercised)))
    print(f"Passed {checked} main-assistant, actor and usage combinations")


if __name__ == "__main__":
    main()
