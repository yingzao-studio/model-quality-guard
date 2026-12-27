"""Synthetic labels only. These tests do not exercise a live service."""
import unittest

from route import assess


class RouteTests(unittest.TestCase):
    def test_sol_display_variants_are_the_same_id(self):
        for model in ("GPT-6.2-Sol", "6.2 Sol", " GPT‑6.2 Sol ", "gpt 6.2  SOL"):
            with self.subTest(model=model):
                result = assess("gpt-6.2-sol", configured=model, selected=model, reported=model,
                                source="message", same_request=True)
                self.assertReport(result, 0, "match")
                self.assertEqual(result[1]["selected"], "gpt-6.2-sol")

    def test_normalization_is_narrow(self):
        for model in ("6.2 Astra", "gpt-6.2-sol-mini", "gpt-6.2-sol-2099-12-01", "6.2"):
            with self.subTest(model=model):
                self.assertReport(self.reported(model, target="6.2 Sol"), 4, "different_id")
        self.assertReport(self.reported("vendor/X", target="vendor/x"), 4, "different_id")
        self.assertReport(assess("6.2 Sol", selected="GPT-6.2-Sol"), 3, "unknown")

    def assertReport(self, result, code, relation):
        self.assertEqual(result[0], code)
        self.assertEqual(result[1]["report_relation"], relation)
        self.assertEqual(result[1]["backend_route"], "unverified")

    def reported(self, name, target="6.3 Astra", **kwargs):
        return assess(target, reported=name, same_request=True, source="response", **kwargs)

    def test_explicit_astra_regression(self):
        self.assertReport(self.reported("GPT-6.2 Astra"), 4, "older_astra")

    def test_selection_is_not_a_receipt(self):
        result = assess("6.3 Astra", configured="gpt-6.3-astra", selected="6.3 Astra")
        self.assertReport(result, 3, "unknown")
        self.assertEqual(result[1]["action"], "independent_work_only")

    def test_wrong_selection_holds_without_alleging_fallback(self):
        result = assess("6.3 Astra", configured="6.3 Astra", selected="6.2 Astra")
        self.assertReport(result, 4, "unknown")
        self.assertEqual(result[1]["plan_relation"], "older_astra")

    def test_override_visible(self):
        result = self.reported("gpt-6.3-astra", configured="6.2 Astra", selected="6.3 Astra")
        self.assertReport(result, 0, "match")
        self.assertEqual(result[1]["configured_relation"], "older_astra")

    def test_unbound_or_self_report(self):
        for source, same in (("response", False), ("message", False), ("untrusted", True)):
            result = assess("6.3 Astra", reported="6.3 Astra", source=source,
                            same_request=same, strict=True)
            self.assertReport(result, 3, "unknown")
            self.assertEqual(result[1]["action"], "hold_dependent_work")

    def test_no_downgrade_inference_across_families_or_snapshots(self):
        for other in ("gpt-6.2-sol", "gpt-6.3-astra-2099-01-01", "6.2", "gpt-6.3-astra-mini"):
            self.assertReport(self.reported(other), 4, "different_id")

    def test_numeric_tuple_and_no_silent_upgrade(self):
        self.assertReport(self.reported("6.10 Astra"), 4, "newer_astra")
        self.assertReport(self.reported("6.9 Astra", target="6.10 Astra"), 4, "older_astra")

    def test_provider_neutral_exact_id(self):
        self.assertReport(assess("acme/x1", source="message", reported="acme/x1",
                          same_request=True, strict=True), 0, "match")
        self.assertReport(self.reported("acme/X1", target="acme/x1"), 4, "different_id")

    def test_limit_overrides_old_matching_report(self):
        result = self.reported("6.3 Astra", blocked=True)
        self.assertReport(result, 4, "match")
        self.assertEqual(result[1]["action"], "hold_dependent_work")

    def test_bad_input(self):
        for target in ("", "6.3", "auto", "default", "chat-latest", "a\nb", "  ", "alias:latest"):
            with self.assertRaises(ValueError):
                assess(target)
        with self.assertRaises(ValueError):
            assess("6.3 Astra", source="response")

    def test_automatic_aliases_cannot_pin_a_model(self):
        for name in ("openrouter/auto", "vendor@latest", "pool:default", "router-auto"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.reported(name, target=name)

    def test_explicit_unicode_astra(self):
        self.assertReport(self.reported("GPT‑6.2 Astra"), 4, "older_astra")

    def test_string_is_not_a_confirmation(self):
        with self.assertRaises(ValueError):
            assess("6.3 Astra", reported="6.3 Astra", source="response", same_request="false")

    def test_reroute_event_is_not_a_final_receipt(self):
        result = assess("6.3 Astra", selected="6.3 Astra", rerouted_from="6.3 Astra",
                        rerouted_to="6.2 Astra", same_turn=True)
        self.assertReport(result, 4, "unknown")
        self.assertEqual(result[1]["reroute"]["to_relation"], "older_astra")
        self.assertEqual(result[1]["reroute"]["from"], "gpt-6.3-astra")

    def test_return_to_target_requires_matching_report(self):
        flags = dict(selected="6.3 Astra", rerouted_from="6.2 Astra",
                     rerouted_to="6.3 Astra", same_turn=True)
        self.assertReport(assess("6.3 Astra", **flags), 4, "unknown")
        self.assertReport(self.reported("6.3 Astra", **flags), 0, "match")
        self.assertReport(self.reported("6.2 Astra", **flags), 4, "older_astra")
        flags.update(rerouted_from="6.3 Astra", rerouted_to="6.2 Astra")
        self.assertReport(self.reported("6.3 Astra", **flags), 4, "match")

    def test_unrelated_or_missing_event_is_not_proof(self):
        for event in ({}, {"rerouted_from": "6.3 Astra", "rerouted_to": "6.2 Astra"}):
            result = assess("6.3 Astra", selected="6.3 Astra", strict=True, **event)
            self.assertReport(result, 3, "unknown")
            self.assertIsNone(result[1]["reroute"])
        for flags in ({"same_turn": True}, {"rerouted_to": "6.2 Astra"}, {"same_turn": "false"}):
            with self.assertRaises(ValueError):
                assess("6.3 Astra", **flags)
