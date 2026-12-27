"""Synthetic labels only. These tests do not exercise a live service."""
import json
import unittest
from unittest import mock

from route import assess, parse_evidence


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
        self.assertReport(assess("6.2 Sol", selected="GPT-6.2-Sol"), 0, "unknown")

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
        self.assertReport(result, 0, "unknown")
        self.assertEqual(result[1]["action"], "continue_with_review")
        self.assertEqual(result[1]["evidence_status"], "blue")
        self.assertIsNone(result[1]["alert"])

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

    def test_blue_is_usable_and_strict_is_opt_in(self):
        for strict in (False, True):
            result = assess("6.3 Astra", selected="GPT-6.3-Astra", strict=strict)
            self.assertReport(result, 3 if strict else 0, "unknown")
            self.assertEqual(result[1]["evidence_status"], "blue")
            self.assertEqual(result[1]["action"],
                             "hold_dependent_work" if strict else "continue_with_review")
            self.assertEqual(bool(result[1]["alert"]), strict)

    def test_no_selection_no_colour(self):
        for config in (None, "6.3 Astra"):
            result = assess("6.3 Astra", configured=config)
            self.assertReport(result, 3, "unknown")
            self.assertIsNone(result[1]["evidence_status"])
            self.assertIsNone(result[1]["alert"])

    def test_green_and_red_require_a_bound_report(self):
        for model, colour in (("6.3 Astra", "green"), ("6.2 Astra", "red")):
            for source in ("message", "response"):
                result = assess("6.3 Astra", reported=model, source=source, same_request=True)
                self.assertEqual(result[1]["evidence_status"], colour)
                self.assertEqual(bool(result[1]["alert"]), colour == "red")
                self.assertEqual(result[1]["backend_route"], "unverified")
                for opts in (dict(source=source), dict(source="untrusted", same_request=True)):
                    code, data = assess("6.3 Astra", selected="6.3 Astra", reported=model, **opts)
                    self.assertEqual((code, data["evidence_status"]), (0, "blue"))
                    self.assertEqual(data["report_relation"], "unknown")

    def test_yellow_conflicts_and_red_priority(self):
        for opts, reason in ((dict(blocked=True), "blocked"),
                             (dict(selected="6.2 Astra"), "selection_conflict"),
                             (dict(configured="6.2 Astra"), "configuration_conflict"),
                             (dict(rerouted_from="6.3 Astra", rerouted_to="6.2 Astra",
                                   same_turn=True), "reroute_unresolved")):
            for model, colour in ((None, "yellow"), ("6.3 Astra", "yellow"), ("6.2 Astra", "red")):
                code, data = (self.reported(model, **opts) if model else assess("6.3 Astra", **opts))
                self.assertEqual((code, data["evidence_status"]), (4, colour))
                self.assertIn(reason, data["reasons"])
                self.assertTrue(data["alert"])
                self.assertEqual(data["action"], "hold_dependent_work")
                self.assertNotIn("已降档", data["alert"])

    def test_return_requires_resolution(self):
        event = dict(rerouted_from="6.2 Astra", rerouted_to="6.3 Astra", same_turn=True)
        self.assertEqual(assess("6.3 Astra", **event)[1]["evidence_status"], "yellow")
        self.assertEqual(self.reported("6.3 Astra", **event)[1]["evidence_status"], "green")
        self.assertEqual(self.reported("6.3 Astra", blocked=True, **event)[1]["evidence_status"], "yellow")

    def test_ambiguous_reports_never_turn_red(self):
        for model in ("auto", "alias:latest", "6.2", "unknown"):
            code, data = self.reported(model)
            self.assertEqual((code, data["evidence_status"]), (4, "yellow"))
            self.assertIn("ambiguous_report", data["reasons"])

    def test_structured_response_requires_matching_id_and_completed_status(self):
        for identifier, status, expected in (("corr_A", "completed", "red"),
                                              ("corr_B", "completed", "blue"),
                                              ("corr_A", "in_progress", "blue"),
                                              ("corr_A", "failed", "blue")):
            snapshot = {"expected": {"responseId": "corr_A"},
                        "response": {"id": identifier, "object": "response",
                                     "model": "6.2 Astra", "status": status}}
            code, data = assess("6.3 Astra", selected="6.3 Astra", evidence=snapshot)
            self.assertEqual(data["evidence_status"], expected)
            self.assertEqual(code, 4 if expected == "red" else 0)
            self.assertNotIn("corr_", json.dumps(data))
            self.assertEqual(data["backend_route"], "unverified")
            self.assertEqual(bool(data["ignored"]), expected == "blue")

    def test_structured_reroute_requires_both_identifiers(self):
        for thread, turn, colour in (("ctx_A", "ctx_B", "yellow"), ("ctx_C", "ctx_B", "blue"),
                                     ("ctx_A", "ctx_C", "blue")):
            snapshot = {"expected": {"threadId": "ctx_A", "turnId": "ctx_B"},
                        "reroute": {"method": "model/rerouted",
                                    "params": {"threadId": thread, "turnId": turn,
                                               "fromModel": "6.3 Astra", "toModel": "6.2 Astra"}}}
            code, data = assess("6.3 Astra", selected="6.3 Astra", evidence=snapshot)
            self.assertEqual(data["evidence_status"], colour)
            self.assertEqual(code, 4 if colour == "yellow" else 0)
            self.assertNotIn("ctx_", json.dumps(data))
            self.assertEqual(data["reroute"] is None, colour == "blue")

    def test_structured_input_rejects_ambiguous_sources(self):
        snapshot = {"expected": {"responseId": "a"},
                    "response": {"id": "a", "object": "response", "status": "completed",
                                 "model": "6.3 Astra"}}
        for obj in ({}, [], {"expected": {}}, dict(snapshot, prompt="do not ingest"),
                    dict(snapshot, expected={"responseId": True}),
                    dict(snapshot, response=dict(snapshot["response"], object="message")),
                    dict(snapshot, response=dict(snapshot["response"], output="private")),
                    dict(snapshot, reroute={"method": "model/verification", "params": {}})):
            with self.assertRaises(ValueError):
                assess("6.3 Astra", evidence=obj)
        with self.assertRaises(ValueError):
            self.reported("6.2 Astra", evidence=snapshot)
        with self.assertRaises(ValueError):
            assess("6.3 Astra", evidence=snapshot, same_turn=True)
        self.assertEqual(assess("6.3 Astra", evidence=snapshot)[1]["evidence_status"], "green")

    def test_projection_has_a_size_limit_and_unique_fields(self):
        for raw in (b'{}' + b' ' * 8191, b'null', b'{"a":1,"a":2}', b'{"a":{"k":1,"k":2}}',
                    b'\xff', b'{}{}', b'[' * 1200):
            with self.assertRaises(ValueError):
                parse_evidence(raw)
        self.assertEqual(parse_evidence(b'{"abc":true}'), {"abc": True})

    def test_projection_cannot_hide_a_conflicting_event(self):
        snapshot = {"expected": {"threadId": "t", "turnId": "u", "responseId": "r"},
                    "response": {"id": "r", "object": "response", "status": "completed",
                                 "model": "6.3 Astra"},
                    "reroute": {"method": "model/rerouted",
                                "params": {"threadId": "t", "turnId": "u",
                                           "fromModel": "6.3 Astra", "toModel": "6.2 Astra"}}}
        code, data = assess("6.3 Astra", evidence=snapshot)
        self.assertEqual((code, data["evidence_status"]), (4, "yellow"))
        self.assertEqual(data["reasons"], ["reroute_unresolved"])
        snapshot["reroute"]["params"]["turnId"] = "other"
        code, data = assess("6.3 Astra", evidence=snapshot)
        self.assertEqual((code, data["evidence_status"]), (0, "green"))
        self.assertEqual(data["ignored"], ["other_thread_or_turn"])
        snapshot["reroute"]["method"] = "model/verification"
        with self.assertRaises(ValueError):
            assess("6.3 Astra", evidence=snapshot)

    def test_usage_is_on_demand_and_reads_once(self):
        calls = []

        def read_current():
            calls.append(1)
            return {"source": "top_chats", "expectedChat": "alias_A", "chat": "alias_A",
                    "models": ["6.2 Astra", "GPT-6.2-Astra", "6.3 Astra"]}

        options = dict(selected="6.3 Astra", usage_reader=read_current)
        self.assertIsNone(assess("6.3 Astra", **options)[1]["usage_check"])
        self.assertEqual(calls, [])
        result = assess("6.3 Astra", check_usage=True, **options)
        self.assertReport(result, 0, "unknown")
        summary = result[1]["usage_check"]
        self.assertEqual(calls, [1])
        self.assertEqual(summary["status"], "available")
        self.assertEqual(summary["models"], ["gpt-6.2-astra", "gpt-6.3-astra"])
        self.assertEqual(summary["scope"], "chat_lifetime_including_subagents")
        self.assertIsNone(summary["hint"])
        self.assertNotIn("alias_A", json.dumps(result))

    def test_usage_never_sets_main_colour(self):
        for models in (["6.3 Astra"], ["6.2 Astra"], ["6.2 Astra", "6.3 Astra"]):
            def read_current():
                return {"source": "top_chats", "expectedChat": "A", "chat": "A", "models": models}
            for expected, opts in ((None, {}), ("blue", {"selected": "6.3 Astra"}),
                                   ("yellow", {"blocked": True}),
                                   ("green", dict(reported="6.3 Astra", source="message", same_request=True)),
                                   ("red", dict(reported="6.2 Astra", source="response", same_request=True))):
                normal = assess("6.3 Astra", **opts)
                code, data = assess("6.3 Astra", check_usage=True, usage_reader=read_current, **opts)
                self.assertEqual((code, data["evidence_status"]), (normal[0], expected))
                for key in ("alert", "action", "reasons", "reported", "backend_route"):
                    self.assertEqual(data[key], normal[1][key])
                self.assertEqual(data["usage_check"]["downgrade_inference"], "none")

    def test_usage_missing_or_wrong_scope_prompts_once(self):
        records = [(None, "unavailable"), ({"source": "by_model"}, "account_only"),
                   ({"source": "top_chats", "chat": "B", "expectedChat": "A",
                     "models": ["other-private-model"]}, "other_chat"),
                   ({"source": "top_chats", "chat": "A", "expectedChat": "A", "models": []}, "empty")]
        for sample, status in records:
            for prompted in (False, True):
                code, data = assess("6.3 Astra", selected="6.3 Astra", check_usage=True,
                                    usage_reader=lambda: sample, usage_prompted=prompted)
                info = data["usage_check"]
                self.assertEqual((code, info["status"], info["models"]), (0, status, []))
                self.assertEqual("Top chats" in (info["hint"] or ""), not prompted)
                self.assertNotIn("other-private-model", json.dumps(data))
                self.assertIsNone(data["alert"])

    def test_usage_denied_or_failed_keeps_main_result(self):
        for exc in (PermissionError, TimeoutError, RuntimeError):
            def unavailable():
                raise exc("do not disclose details")
            result = self.reported("6.2 Astra", check_usage=True, usage_reader=unavailable)
            self.assertReport(result, 4, "older_astra")
            self.assertEqual(result[1]["evidence_status"], "red")
            self.assertTrue(result[1]["usage_check"]["hint"])
            self.assertNotIn("do not disclose", json.dumps(result))
        info = assess("6.3 Astra", check_usage=True)[1]["usage_check"]
        self.assertEqual(info["status"], "unavailable")
        self.assertIn("Usage & billing", info["hint"])

    def test_usage_rejects_unscoped_or_sensitive_payloads(self):
        good = dict(source="top_chats", chat="A", expectedChat="A", models=["6.2 Astra"])
        for invalid in ([], {}, dict(good, chat=True), dict(good, expectedChat=""),
                        dict(good, models="6.2 Astra"), dict(good, models=["6.3 Astra"] * 65),
                        dict(good, models=[{"actor": "main", "model": "6.2 Astra"}]),
                        dict(good, credits="private"), dict(good, email="private"),
                        dict(good, models=[None]), dict(good, source="by_model")):
            code, data = assess("6.3 Astra", selected="6.3 Astra", check_usage=True,
                                usage_reader=lambda: invalid)
            self.assertEqual((code, data["usage_check"]["status"]), (0, "invalid"))
            self.assertEqual(data["usage_check"]["models"], [])
            self.assertNotIn("private", json.dumps(data))
        with self.assertRaises(ValueError):
            assess("6.3 Astra", check_usage="false")

    def test_manual_usage_and_partial_data_are_separate(self):
        manual = dict(source="manual", models=["6.2 Astra"])
        partial = dict(source="top_chats", expectedChat="A", chat="A", models=["6.3 Astra"], partial=True)
        for row, state in ((manual, "manual"), (partial, "partial")):
            code, data = assess("6.3 Astra", selected="6.3 Astra", check_usage=True, usage_reader=lambda: row)
            self.assertEqual((code, data["evidence_status"]), (0, "blue"))
            self.assertEqual(data["usage_check"]["status"], state)
            self.assertEqual(data["usage_check"]["downgrade_inference"], "none")

    def test_subagent_or_unknown_report_cannot_grade_main(self):
        for actor in ("subagent", "unknown"):
            for model in ("6.2 Astra", "6.3 Astra"):
                result = self.reported(model, selected="6.3 Astra", report_actor=actor)
                self.assertReport(result, 0, "unknown")
                self.assertEqual(result[1]["evidence_status"], "blue")
                self.assertIsNone(result[1]["reported"])
                self.assertIn("report_" + actor, result[1]["ignored"])
                held = self.reported(model, selected="6.3 Astra", strict=True, report_actor=actor)
                self.assertReport(held, 3, "unknown")
                self.assertEqual(held[1]["action"], "hold_dependent_work")

    def test_report_and_event_actors_are_independent(self):
        event = dict(rerouted_from="6.3 Astra", rerouted_to="6.2 Astra", same_turn=True)
        for actor in ("subagent", "unknown"):
            data = self.reported("6.3 Astra", report_actor="main", reroute_actor=actor, **event)[1]
            self.assertEqual(data["evidence_status"], "green")
            self.assertIsNone(data["reroute"])
            self.assertIn("reroute_" + actor, data["ignored"])
            data = self.reported("6.2 Astra", report_actor=actor, reroute_actor="main", **event)[1]
            self.assertEqual(data["evidence_status"], "yellow")
            self.assertIsNotNone(data["reroute"])
        with self.assertRaises(ValueError):
            self.reported("6.2 Astra", report_actor="guess")

    def test_projected_actors_cannot_override_main(self):
        evidence = {"expected": {"threadId": "A", "turnId": "B", "responseId": "C"},
                    "response": {"actor": "subagent", "object": "response", "id": "C",
                                 "status": "completed", "model": "6.2 Astra"},
                    "reroute": {"actor": "unknown", "method": "model/rerouted",
                                "params": {"threadId": "A", "turnId": "B",
                                           "fromModel": "6.3 Astra", "toModel": "6.2 Astra"}}}
        result = assess("6.3 Astra", selected="6.3 Astra", evidence=evidence)
        self.assertReport(result, 0, "unknown")
        self.assertEqual(result[1]["evidence_status"], "blue")
        self.assertIsNone(result[1]["reroute"])
        with self.assertRaises(ValueError):
            assess("6.3 Astra", evidence=evidence, report_actor="main")
        evidence["response"]["actor"] = "main"
        self.assertEqual(assess("6.3 Astra", evidence=evidence)[1]["evidence_status"], "red")

    def test_usage_only_displays_recognizable_model_labels(self):
        for item in ("unknown", "auto", "6.2", "gpt-6-latest", "not-a-model", "demo@example.invalid",
                     "https://example.invalid", "sk-fake-token", "12345678", "/private/example"):
            sample = {"source": "top_chats", "chat": "A", "expectedChat": "A", "models": [item]}
            info = assess("6.3 Astra", check_usage=True, usage_reader=lambda: sample)[1]["usage_check"]
            self.assertEqual((info["status"], info["models"]), ("invalid", []))
            self.assertTrue(info["hint"])
            self.assertNotIn(item, json.dumps(info))

    def test_usage_distinguishes_timeout_denial_and_reader_failure(self):
        for error, status in ((TimeoutError, "timeout"), (PermissionError, "denied"),
                              (TypeError, "reader_error"), (RuntimeError, "reader_error")):
            def broken():
                raise error("private diagnostic")
            code, data = assess("6.3 Astra", selected="6.3 Astra", check_usage=True, usage_reader=broken)
            self.assertEqual((code, data["usage_check"]["status"]), (0, status))
            self.assertNotIn("private diagnostic", json.dumps(data))

    def test_ignored_actors_need_no_parseable_model(self):
        evidence = {"expected": {"threadId": "A", "turnId": "B", "responseId": "C"},
                    "response": {"actor": "subagent", "object": "response", "id": "C",
                                 "status": "completed", "model": "irrelevant data"},
                    "reroute": {"actor": "unknown", "method": "model/rerouted",
                                "params": {"threadId": "A", "turnId": "B",
                                           "fromModel": None, "toModel": "irrelevant data"}}}
        code, data = assess("6.3 Astra", selected="6.3 Astra", evidence=evidence)
        self.assertEqual((code, data["evidence_status"]), (0, "blue"))
        self.assertEqual(data["ignored"], ["report_subagent", "reroute_unknown"])
        self.assertNotIn("irrelevant data", json.dumps(data))
        evidence["response"].update(actor="main", model="6.2 Astra")
        self.assertEqual(assess("6.3 Astra", evidence=evidence)[1]["evidence_status"], "red")


class TurnAuditTests(unittest.TestCase):
    def event(self, actor="main", **changes):
        params = dict(threadId="ctx", turnId="now", fromModel="gpt-6.3-astra",
                      toModel="gpt-6.2-astra", reason="futureReason")
        params.update(changes)
        return dict(method="model/rerouted", actor=actor, params=params)

    def check(self, events, coverage="partial", **options):
        row = dict(turnId="now", coverage=coverage, events=events)
        batch = dict(threadId="ctx", currentTurnId="now", turns=[row])
        return assess("6.3 Astra", selected="6.3 Astra", turn_snapshot=batch, **options)

    def test_official_reason_is_accepted_but_never_disclosed(self):
        sample = self.event(reason="highRiskCyberActivity")
        evidence = dict(expected=dict(threadId="ctx", turnId="now"), reroute=sample)
        code, data = assess("6.3 Astra", selected="6.3 Astra", evidence=evidence)
        self.assertEqual((code, data["evidence_status"]), (4, "yellow"))
        self.assertNotIn("highRiskCyberActivity", json.dumps(data))
        del sample["actor"]
        code, data = assess("6.3 Astra", selected="6.3 Astra", evidence=evidence)
        self.assertEqual((code, data["reroute"]), (0, None))
        self.assertIn("reroute_unknown", data["ignored"])

    def test_history_and_partial_never_assert_no_reroute(self):
        for coverage in ("history", "partial", "unavailable", "live_complete"):
            code, data = self.check([], coverage)
            status = "not_observed" if coverage == "live_complete" else "unverifiable"
            self.assertEqual(data["turn_audit"]["turns"][0]["status"], status)
            self.assertEqual((code, data["evidence_status"], data["backend_route"]), (0, "blue", "unverified"))
            self.assertEqual(data["usage_check"]["policy"], "current_chat_only")
            self.assertFalse(data["usage_check"]["top_chats_attempted"])
        self.assertEqual(self.check([], strict=True)[0], 3)

    def test_binding_and_actor_before_grading(self):
        unknown = self.event()
        del unknown["actor"]
        items = [self.event("subagent"), self.event("unknown"), unknown,
                 self.event(threadId="other"), self.event(turnId="other")]
        code, data = self.check(items, "live_complete")
        row = data["turn_audit"]["turns"][0]
        self.assertEqual((row["subagent"], row["unattributed"], row["unbound"]), (1, 2, 2))
        self.assertEqual((code, row["status"], data["reroute"]), (0, "unverifiable", None))
        self.assertNotIn("6.2", json.dumps(data))

    def test_same_pair_coalesces_different_pairs_do_not_cancel(self):
        first = self.event()
        back = self.event(fromModel="6.2 Astra", toModel="6.3 Astra")
        for events in ([first, first], [first, back], [back, first]):
            code, data = self.check(events)
            row = data["turn_audit"]["turns"][0]
            self.assertEqual((code, row["status"], data["evidence_status"]), (4, "observed", "yellow"))
            self.assertEqual(len(row["pairs"]), 1 if events[0] == events[1] else 2)
            self.assertEqual(data["report_relation"], "unknown")
            self.assertNotIn("futureReason", json.dumps(data))

    def test_prior_turn_does_not_change_current_grade(self):
        past = dict(turnId="past", coverage="partial", events=[self.event(turnId="past")])
        now = dict(turnId="now", coverage="history", events=[])
        for active in ("now", None):
            batch = dict(threadId="ctx", currentTurnId=active, turns=[now, past])
            code, data = assess("6.3 Astra", selected="6.3 Astra", turn_snapshot=batch)
            self.assertEqual((code, data["evidence_status"], data["reroute"]), (0, "blue", None))
            self.assertEqual([r["status"] for r in data["turn_audit"]["turns"]], ["unverifiable", "observed"])
            self.assertNotIn("past", json.dumps(data["turn_audit"]))

    def test_malformed_events_do_not_hide_valid_ones(self):
        bad = [None, self.event(reason=""), self.event(toModel="GPT-6.3-Astra"),
               self.event(email="private"), self.event(toModel="auto"), self.event(reason=123),
               dict(self.event(), method="model/verification"), self.event(fromModel="private@example.org")]
        missing = self.event()
        del missing["params"]["reason"]
        bad.append(missing)
        for extra in ([], [self.event()]):
            code, data = self.check(bad + extra, "live_complete")
            row = data["turn_audit"]["turns"][0]
            self.assertEqual(row["invalid"], len(bad))
            self.assertEqual(row["status"], "observed" if extra else "unverifiable")
            self.assertEqual(code, 4 if extra else 0)
            self.assertNotIn("private", json.dumps(data))

    def test_reject_ambiguous_or_oversized_turns(self):
        row = dict(turnId="now", coverage="history", events=[])
        base = dict(threadId="ctx", currentTurnId="now", turns=[row])
        for batch in (dict(base, currentTurnId="missing"), dict(base, turns=[row, row]),
                      dict(base, turns=[]), dict(base, threadId=""), dict(base, extra="private"),
                      dict(base, turns=[dict(row, coverage="complete")]),
                      dict(base, turns=[dict(row, events=[self.event()] * 33)]),
                      dict(base, turns=[dict(row, turnId=str(n)) for n in range(129)])):
            with self.assertRaises(ValueError):
                assess("6.3 Astra", turn_snapshot=batch)
        for opts in (dict(reported="6.3 Astra"), dict(rerouted_to="6.2 Astra"),
                     dict(check_usage=True), dict(usage_reader=lambda: None), dict(evidence={})):
            with self.assertRaises(ValueError):
                assess("6.3 Astra", turn_snapshot=base, **opts)

    def test_legacy_rejects_unsafe_or_equivalent_models(self):
        for value in ("private@example.org", "GPT-6.3-Astra", "gpt-6.3-latest"):
            item = self.event(toModel=value)
            del item["params"]["reason"]
            evidence = dict(expected=dict(threadId="ctx", turnId="now"), reroute=item)
            with self.assertRaises(ValueError):
                assess("6.3 Astra", selected="6.3 Astra", evidence=evidence)

    def test_reject_inconsistent_coverage_and_non_string_actor(self):
        for coverage in ("unavailable", mock.ANY):
            with self.assertRaises(ValueError):
                self.check([self.event()], coverage)
        code, data = self.check([self.event(mock.ANY)], "live_complete")
        row = data["turn_audit"]["turns"][0]
        self.assertEqual((code, row["status"], row["invalid"]), (0, "unverifiable", 1))
        self.assertIsNone(data["reroute"])

    def test_bounded_turn_input_rejects_duplicate_keys_and_overflow(self):
        valid = b'{"turns":[]}'
        self.assertEqual(parse_evidence(valid.ljust(65536), limit=65536), {"turns": []})
        for raw in (valid.ljust(65537), b'{"turns":[],"turns":[]}'):
            with self.assertRaises(ValueError):
                parse_evidence(raw, limit=65536)


class ReleaseRouteTests(unittest.TestCase):
    def test_equivalent_manual_reroute_does_not_pause_work(self):
        for destination in ("GPT-6.3-Astra", "6.3 Astra", "GPT‑6.3 Astra"):
            code, info = assess("6.3 Astra", selected="6.3 Astra", same_turn=True,
                                rerouted_from="gpt-6.3-astra", rerouted_to=destination)
            self.assertEqual((code, info["evidence_status"], info["reroute"]), (0, "blue", None))
            self.assertIn("equivalent_reroute", info["ignored"])
        code, info = assess("6.3 Astra", selected="6.3 Astra", same_turn=True,
                            rerouted_from="6.3 Astra", rerouted_to="6.2 Astra")
        self.assertEqual((code, info["evidence_status"]), (4, "yellow"))

        code, info = assess("gpt-5.2", selected="gpt-5.2", same_turn=True,
                            rerouted_from="gpt-5.2", rerouted_to="GPT-5.2")
        self.assertEqual((code, info["reroute"]), (0, None))
        code, info = assess("vendor/x", selected="vendor/x", same_turn=True,
                            rerouted_from="vendor/x", rerouted_to="vendor/X")
        self.assertEqual((code, info["evidence_status"]), (4, "yellow"))

    def test_non_model_input_never_reaches_output(self):
        for item in ("private@example.invalid", "https://example.invalid", "file:///sample",
                     "sk-test-placeholder", "ghp_placeholder", "github_pat_placeholder"):
            snapshot = dict(expected={"responseId": "x"}, response={
                "actor": "main", "object": "response", "id": "x", "model": item, "status": "completed"})
            for opts in ({"reported": item}, {"configured": item}, {"selected": item},
                         {"evidence": snapshot}, {"same_turn": True, "rerouted_from": item,
                                                  "rerouted_to": "6.3 Astra"}):
                with self.subTest(item=item, field=next(iter(opts))):
                    with self.assertRaises(ValueError) as caught:
                        assess("6.3 Astra", **opts)
                    self.assertNotIn(item, str(caught.exception))
        for model in ("acme/x1", "vendor/model@20260101", "vendor/model@v1"):
            self.assertEqual(assess(model, selected=model)[0], 0)
            self.assertEqual(assess(model, selected=model.upper())[1]["evidence_status"], "yellow")
        self.assertEqual(assess("acme/x1", selected="vendor@latest")[1]["evidence_status"], "yellow")
