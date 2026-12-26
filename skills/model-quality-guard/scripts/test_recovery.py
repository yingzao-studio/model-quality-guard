import unittest

from recovery import advise


class RecoveryTests(unittest.TestCase):
    def test_pending_queue_prevents_duplicate_submission(self):
        for symptom in ("queued", "pending"):
            result = advise(symptom, safe=True, waited=True, retries=1)
            self.assertEqual(result["action"], "preserve_progress_wait_for_original")
            self.assertEqual(result["requests_sent"], 0)
            self.assertEqual(result["route_inference"], "none")

    def test_unclassified_429_requires_details(self):
        result = advise("429", status="incident", quality="fail", safe=True, waited=True)
        self.assertEqual(result["action"], "resolve_cause_first")
        self.assertEqual(result["route_inference"], "none")
        self.assertEqual(result["requests_sent"], 0)

    def test_incident_and_quality_do_not_imply_route(self):
        for status in ("incident", "clear", "unknown"):
            result = advise("quality", status=status, quality="fail")
            self.assertEqual(result["route_inference"], "none")
            self.assertEqual(result["action"], "verify_same_task_and_counterexample")

    def test_no_replay_on_uncertainty(self):
        self.assertEqual(advise("timeout")["action"], "check_prior_outcome_do_not_replay")
        for cause in ("quota", "unknown", "auth", "invalid_request"):
            self.assertEqual(advise(cause, safe=True, waited=True)["action"], "resolve_cause_first")

    def test_bounded_transient_recovery(self):
        for cause in ("rate_limit", "overload", "timeout"):
            self.assertEqual(advise(cause, safe=True)["action"], "respect_delay_or_defer")
            for flags in ({"retries": 2}, {"stop": True}, {"held": True}):
                self.assertNotEqual(advise(cause, safe=True, waited=True, **flags)["action"],
                                    "one_retry_eligible")
            result = advise(cause, safe=True, waited=True, retries=1)
            self.assertEqual(result["action"], "one_retry_eligible")
            self.assertEqual(result["requests_sent"], 0)

    def test_invalid_counts(self):
        with self.assertRaises(ValueError):
            advise("timeout", safe=True, retries=-1)
