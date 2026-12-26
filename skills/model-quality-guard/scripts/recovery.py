"""Classify a reported incident. This helper never waits, retries or changes providers."""
import argparse
import json

SYMPTOMS = ("queued", "pending", "429", "slow", "quality", "rate_limit", "overload", "timeout", "quota",
            "auth", "invalid_request", "unknown")


def advise(symptom, *, safe=False, waited=False, stop=False, held=False,
           retries=0, status="unknown", quality="unknown"):
    if symptom not in SYMPTOMS or type(retries) is not int or retries < 0:
        raise ValueError("invalid symptom or retry count")
    if not all(isinstance(flag, bool) for flag in (safe, waited, stop, held)):
        raise ValueError("flags must be boolean")
    if held:
        action = "hold_model_dependent_work"
    elif stop or retries >= 2:
        action = "stop_retries"
    elif symptom in {"queued", "pending"}:
        action = "preserve_progress_wait_for_original"
    elif symptom in {"slow", "quality"}:
        action = "verify_same_task_and_counterexample"
    elif symptom not in {"rate_limit", "overload", "timeout"}:
        action = "resolve_cause_first"
    elif not safe:
        action = "check_prior_outcome_do_not_replay"
    elif not waited:
        action = "respect_delay_or_defer"
    else:
        action = "one_retry_eligible"
    return {"symptom": symptom, "visible_service_status": status, "task_quality": quality,
            "route_inference": "none", "action": action, "requests_sent": 0}


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("symptom", choices=SYMPTOMS)
    p.add_argument("--status", choices=("incident", "clear", "unknown"), default="unknown")
    p.add_argument("--quality", choices=("pass", "fail", "unknown"), default="unknown")
    p.add_argument("--held", action="store_true", help="model policy requires a hold")
    p.add_argument("--stop", action="store_true", help="stop signal, deadline or budget exhausted")
    p.add_argument("--safe", action="store_true", help="authorized and confirmed safe to repeat")
    p.add_argument("--waited", action="store_true", help="required delay already respected")
    p.add_argument("--retries", default=0, type=int, help="prior retries of the same operation")
    try:
        print(json.dumps(advise(**vars(p.parse_args()))))
    except ValueError as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
