"""Offline regression cases. Never starts a CLI, reads a real thread, or uses the network."""
import io
import json
import stat
import unittest
from unittest import mock

import current_usage as adapter
import route
from current_usage import project, request_for as request, Unavailable as err
from route import assess, attach_current_usage

CHAT = "00000000-" + "0000-" * 3 + "000000000001"
OTHER = CHAT[:-1] + "2"


def reply(*names, thread=CHAT):
    return {"threadUsage": {"threadId": thread, "estimatedUsageCreditsMicros": 4567,
            "groups": [{"model": value, "extra": "discard-me"} for value in names]},
            "summary": {"marker": "discard-me"}}


class CurrentUsageTests(unittest.TestCase):
    def test_no_account_or_empty_id(self):
        self.assertEqual(request(CHAT), {"method": "account/usage/read",
                                         "params": {"threadId": CHAT}, "id": 2})
        for thread in (None, "", CHAT[:-1] + "0", 4, "title", CHAT + "\n"):
            with self.assertRaisesRegex(err, "no_current_thread"):
                request(thread)

    def test_missing_null_malformed(self):
        for data, code in [({"summary": {}}, "missing"), ({"threadUsage": None}, "null"),
                           ({"threadUsage": 12}, "invalid")]:
            with self.assertRaisesRegex(err, "thread_usage_" + code):
                project(data, CHAT)

    def test_reject_other_chat(self):
        with self.assertRaisesRegex(err, "thread_mismatch"):
            project(reply("gpt-6.3-astra", thread=OTHER), CHAT)

    def test_minimal(self):
        data = project(reply("gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.3-astra"), CHAT)
        self.assertEqual(data["models"], ["gpt-6.3-astra", "gpt-6.2-astra"])
        self.assertEqual(data["downgrade_inference"], "none")
        self.assertEqual(data["actor"], "unattributed")
        self.assertEqual(data["backend_route"], "unverified")
        for secret in ("4567", CHAT, "discard-me", "summary"):
            self.assertNotIn(secret, json.dumps(data))

    def test_partial(self):
        data = project(reply("gpt-6.3-astra", None, "not an id"), CHAT)
        self.assertEqual((data["status"], data["models"]), ("partial", ["gpt-6.3-astra"]))

    def test_no_breakdown(self):
        for row in (reply(), reply(None), reply("not an id"), reply("auto")):
            with self.assertRaisesRegex(err, "no_model_breakdown"):
                project(row, CHAT)

    def test_excess(self):
        with self.assertRaisesRegex(err, "too_many_models"):
            project(reply(*["gpt-1-" + str(i) for i in range(65)]), CHAT)
        with self.assertRaisesRegex(err, "invalid_groups"):
            project(reply(*[None] * 513), CHAT)

    def test_classify_error(self):
        classify = adapter.classify_error
        self.assertEqual(classify("request failed: 401", 2), "access_unavailable")
        self.assertEqual(classify("connection failure: 403", 2), "access_unavailable")
        self.assertEqual(classify("request timed out", 2), "timeout")
        self.assertEqual(classify("dns failed", 2), "connection_error")

    def test_stdio_messages(self):
        read = adapter.read_current

        class Pipe(io.BytesIO):
            def close(self):
                self.requests = [json.loads(x) for x in self.getvalue().splitlines()]
                super().close()

        fake = mock.Mock()
        fake.stdin = Pipe()
        fake.stdout = io.BytesIO(b'{"id":1,"result":{}}\n{"method":"ignored"}\n' +
            b'{"id":3,"result":{"account":{"type":"chatgpt","planType":"business"}}}\n' +
            json.dumps({"id": 2, "result": reply("gpt-6.3-astra")}).encode() + b"\n")
        with mock.patch.object(adapter, "checked_cli", return_value="fake.exe"), \
             mock.patch.object(adapter, "os", mock.Mock(environ={"CODEX_THREAD_ID": CHAT})), \
             mock.patch.object(adapter.subprocess, "Popen", return_value=fake) as popen:
            self.assertEqual(read()["models"], ["gpt-6.3-astra"])
            popen.assert_called_once()
        self.assertEqual([i["method"] for i in fake.stdin.requests],
                         ["initialize", "initialized", "account/read", "account/usage/read"])
        self.assertEqual(fake.stdin.requests[-1], request(CHAT))

    def test_never_bypass_proxy(self):
        read = adapter.read_current
        with mock.patch.object(adapter, "checked_cli", return_value="fake.exe"), \
             mock.patch.object(adapter, "os", mock.Mock(environ={"HTTPS_PROXY": "x", "CODEX_THREAD_ID": CHAT})), \
             mock.patch.object(adapter.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(err, "proxy_environment_not_reviewed"):
                read()
            popen.assert_not_called()

    def test_no_ambient_thread_no_process(self):
        with mock.patch.object(adapter, "os", mock.Mock(environ={})), \
             mock.patch.object(adapter, "checked_cli") as cli:
            self.assertEqual(adapter.check()["status"], "no_current_thread")
            cli.assert_not_called()

    def test_null_and_group_data_never_grade_main(self):
        for opts in ({}, {"strict": True}, {"blocked": True},
                     {"same_request": True, "reported": "6.2 Astra", "source": "message"},
                     {"same_request": True, "reported": "6.3 Astra", "source": "message"}):
            for row in ({"threadUsage": None}, reply("gpt-6.2-astra"), reply(None),
                        reply("gpt-6.2-astra", "gpt-6.3-astra")):
                code, result = assess("6.3 Astra", selected="6.3 Astra", **opts)
                before = dict(result)
                with mock.patch.object(adapter, "read_current", side_effect=lambda: project(row, CHAT)) as read:
                    attach_current_usage(result, prompted=False)
                    read.assert_called_once_with()
                info = result.pop("usage_check")
                before.pop("usage_check")
                self.assertEqual(before, result)
                self.assertEqual(info["downgrade_inference"], "none")
                if not opts:
                    self.assertEqual((code, result["evidence_status"], result["action"]),
                                     (0, "blue", "continue_with_review"))
                if row["threadUsage"] is None:
                    self.assertEqual(info["status"], "thread_usage_null")
                    self.assertIn("View usage", info["hint"])
                    self.assertIn("null", info["hint"])

    def test_prompt_suppression_and_redacted_errors(self):
        for error, status in ((err("thread_usage_null"), "thread_usage_null"),
                              (adapter.queue.Empty(), "timeout"),
                              (OSError("discard-me"), "local_error"),
                              (RuntimeError("discard-me"), "reader_error")):
            with mock.patch.object(adapter, "read_current", side_effect=error):
                _, result = assess("6.3 Astra", selected="6.3 Astra")
                attach_current_usage(result, prompted=True)
                self.assertEqual(result["usage_check"]["status"], status)
                self.assertIsNone(result["usage_check"]["hint"])
                self.assertNotIn("discard-me", json.dumps(result))

    def test_version_mismatch_stops_before_rpc(self):
        with mock.patch.object(adapter, "os", mock.Mock(environ={"CODEX_THREAD_ID": CHAT})), \
             mock.patch.object(adapter, "checked_cli", side_effect=err("recheck_cli_and_schema")), \
             mock.patch.object(adapter.subprocess, "Popen") as popen:
            self.assertEqual(adapter.check()["status"], "recheck_cli_and_schema")
            popen.assert_not_called()

    def test_rejects_duplicate_keys(self):
        with self.assertRaises(ValueError):
            adapter.decode(b'{"id":2,"result":{"threadUsage":null,"threadUsage":{}}}')

    def test_ignore_moving_alias(self):
        with self.assertRaisesRegex(err, "no_model_breakdown"):
            project(reply("gpt-6-latest", "gpt-6-auto", "gpt-6.3-automatic",
                          "gpt-6.3.null", "gpt-6.3_latest", "gpt-6.3-none"), CHAT)

    def test_foreign_module_is_not_called(self):
        _, result = assess("6.3 Astra", selected="6.3 Astra")
        with mock.patch.object(adapter, "__file__", "elsewhere.py"), \
             mock.patch.object(adapter, "check") as check:
            attach_current_usage(result, prompted=False)
        check.assert_not_called()
        self.assertEqual(result["usage_check"]["status"], "reader_error")
        self.assertEqual(result["evidence_status"], "blue")

    def test_standalone_needs_explicit_scope_and_never_accepts_ids(self):
        for arguments in ([], ["--current-main", OTHER], ["--thread", OTHER]):
            with mock.patch.object(adapter.sys, "argv", ["reader", *arguments]), \
                 mock.patch.object(adapter, "check") as check, \
                 mock.patch("builtins.print") as output:
                self.assertEqual(adapter.main(), 2)
                check.assert_not_called()
                self.assertNotIn(OTHER, str(output.call_args))

    def test_standalone_null_is_inconclusive(self):
        with mock.patch.object(adapter.sys, "argv", ["reader", "--current-main"]), \
             mock.patch.object(adapter, "read_current", side_effect=err("thread_usage_null")), \
             mock.patch("builtins.print") as output:
            self.assertEqual(adapter.main(), 2)
            row = json.loads(output.call_args.args[0])
            self.assertEqual(row["status"], "thread_usage_null")
            self.assertIn("View usage", row["hint"])


def desktop(**overrides):
    row = dict(accountId="example-space", userId=None, bound=True, planType="plus",
               windows=[[300, 123456]])
    return {**row, **overrides}


def simulate(plan="plus", *, snapshot=None, prior=False, account="example-space",
             mode="chatgpt", usage=None, binding=False, limit_plan=None):
    messages = []

    def send(msg):
        messages.append(msg)
        if msg["method"] == "account/read":
            return {"userId": "example-user", "account": {"type": mode, "planType": plan,
                    "email": "hide@example.invalid", "workspaceName": "hidden title"}}
        if msg["method"] == "account/rateLimits/read":
            return {"accountId": account, "ordinaryUsageAllowed": binding,
                    "rateLimits": {"planType": limit_plan or plan, "primary": {"windowDurationMins": 300,
                                   "resetsAt": 123456}}}
        if msg["method"] == "account/usage/read":
            return usage if usage is not None else reply("gpt-6.2-astra")
        raise AssertionError("unexpected method")

    return adapter.query(send, CHAT, snapshot, prior), messages


class PlanTests(unittest.TestCase):
    def test_personal_plans_never_request_thread(self):
        for plan in ("free", "go", "plus", "pro", "prolite", "promax"):
            out, messages = simulate(plan)
            self.assertEqual(out["status"], "personal_plan")
            self.assertEqual(out["account_check"]["plan_family"], "personal")
            self.assertEqual(messages, [{"id": 3, "method": "account/read",
                                         "params": {"refreshToken": False}}])
            self.assertFalse(out["thread_requested"])

    def test_unknown_or_unlisted_plans_skip(self):
        for plan in ("team", "enterprise", "edu", "edu_plus", "self_serve_business_prolite",
                     "unknown", "pro_future", "business2", None, False, [], "Business"):
            out, messages = simulate(plan)
            self.assertEqual(len(messages), 1)
            self.assertFalse(out["thread_requested"])
            self.assertNotIn("pro_future", json.dumps(out))

    def test_only_reviewed_organization_plans_estimate(self):
        for plan in ("business", "ent26", "enterprise_cbp_usage_based", "enterprise_cbp_automation"):
            out, msgs = simulate(plan)
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[-1], request(CHAT))
            self.assertTrue(out["thread_requested"])
            self.assertEqual(out["status"], "available")

    def test_workspace_equality_does_not_identify_person(self):
        out, msgs = simulate(snapshot=desktop())
        self.assertEqual(msgs[1], {"id": 4, "method": "account/rateLimits/read",
                         "params": {"excludeResetCreditDetails": True, "supportsLunaReserve": False}})
        self.assertEqual(len(msgs), 2)
        info = out["account_check"]
        self.assertEqual((info["workspace"], info["user"]), ("match", "unknown"))
        self.assertEqual(info["reset_windows"], "match")
        self.assertEqual(info["plan_relation"], "match")
        for secret in ("example-space", "example-user", "hide@", "hidden title", "123456", CHAT):
            self.assertNotIn(secret, json.dumps(out))

    def test_same_plan_and_resets_cannot_override_conflicts(self):
        for override in ({"accountId": "another-space"}, {"userId": "another-user"}):
            out, msgs = simulate("business", snapshot=desktop(planType="business", **override))
            self.assertEqual(out["status"], "account_conflict")
            self.assertEqual([m["method"] for m in msgs], ["account/read"] if "userId" in override
                             else ["account/read", "account/rateLimits/read"])
            self.assertFalse(out["thread_requested"])

    def test_missing_unbound_and_plan_mismatch(self):
        for row, account, binding, count in (
                (desktop(accountId=None), None, False, 1),
                (desktop(bound=False), "example-space", False, 1),
                (desktop(), None, False, 2),
                (desktop(), "example-space", None, 2)):
            row["planType"] = "business"
            out, msgs = simulate("business", snapshot=row, account=account, binding=binding)
            self.assertFalse(out["thread_requested"])
            self.assertEqual(len(msgs), count)
            self.assertEqual(out["status"], "workspace_unverified")
            self.assertEqual(out["account_check"]["workspace"], "unknown")
        out, msgs = simulate("business", snapshot=desktop())
        self.assertEqual((out["status"], len(msgs)), ("account_conflict", 1))
        self.assertEqual(out["account_check"]["plan_relation"], "different")

    def test_cli_internal_plan_conflict(self):
        out, msgs = simulate("business", snapshot=desktop(planType="business"), limit_plan="plus")
        self.assertEqual((out["status"], len(msgs)), ("account_conflict", 2))
        self.assertEqual(out["account_check"]["cli_snapshot_plan_relation"], "different")
        self.assertFalse(out["thread_requested"])

    def test_window_difference_is_context_only(self):
        snap = desktop(planType="business", userId="example-user", windows=[[300, 111111]])
        out, msgs = simulate("business", snapshot=snap)
        self.assertEqual(out["account_check"]["reset_windows"], "different")
        self.assertEqual(out["account_check"]["user"], "match")
        self.assertEqual(len(msgs), 3)
        self.assertEqual(msgs[2], request(CHAT))

    def test_null_not_retried_in_same_task(self):
        first, msgs = simulate("business", usage={"threadUsage": None})
        self.assertEqual(first["status"], "thread_usage_null")
        self.assertEqual(len(msgs), 2)
        again, msgs = simulate("business", prior=True)
        self.assertEqual(again["status"], "prior_null")
        self.assertFalse(again["thread_requested"])
        self.assertEqual(len(msgs), 1)

    def test_no_other_provider_or_implicit_login(self):
        for mode in ("apiKey", "amazonBedrock", None):
            out, msgs = simulate(snapshot=desktop(), mode=mode)
            self.assertEqual((out["status"], len(msgs)), ("no_chatgpt_session", 1))

    def test_invalid_projection_never_contacts_cli(self):
        for obj in (desktop(email="do-not-return"), desktop(bound="yes"),
                    desktop(accountId=""), desktop(windows=[[True, 1]]), {}, [], None):
            with mock.patch.object(adapter, "read_current") as reader:
                out = adapter.check(desktop_input=io.BytesIO(json.dumps(obj).encode()))
                self.assertEqual(out["status"], "invalid_desktop")
                self.assertNotIn("do-not-return", json.dumps(out))
                reader.assert_not_called()

    def test_personal_alternative_is_scoped_and_independent(self):
        for source, count in (("personal_plan", 1), ("account_conflict", 0)):
            info, _ = simulate(snapshot=desktop(accountId="example-space" if count else "other"))
            self.assertEqual(info["status"], source)
            reader = mock.Mock(return_value={"source": "top_chats", "expectedChat": "A",
                              "chat": "A", "models": ["6.2 Astra"]})
            code, result = assess("6.3 Astra", selected="6.3 Astra")
            with mock.patch.object(adapter, "check", return_value=info):
                attach_current_usage(result, prompted=False, top_chats_reader=reader, expected_chat="A")
            self.assertEqual((code, result["evidence_status"]), (0, "blue"))
            self.assertEqual(reader.call_count, count)
            self.assertEqual(result["usage_check"]["models"], ["gpt-6.2-astra"] if count else [])

    def test_desktop_pipe_three_way_request_order(self):
        for plan in ("business", "plus"):
            frames = [(1, {}), (3, {"account": {"type": "chatgpt", "planType": plan}}),
                      (4, {"accountId": "example-space", "ordinaryUsageAllowed": False})]
            if plan == "business":
                frames.append((2, reply("gpt-6.2-astra")))
            child = mock.Mock()
            child.stdout = io.BytesIO(b"".join(json.dumps({"id": i, "result": obj}).encode() + b"\n"
                                               for i, obj in frames))
            child.stdin = mock.Mock()
            payload = io.BytesIO(json.dumps(desktop(planType=plan)).encode())
            with mock.patch.object(adapter, "checked_cli", return_value="fake.exe"), \
                 mock.patch.object(adapter, "os", mock.Mock(environ={"CODEX_THREAD_ID": CHAT})), \
                 mock.patch.object(adapter.subprocess, "Popen", return_value=child):
                out = adapter.check(desktop_input=payload)
            calls = [json.loads(arg.args[0]) for arg in child.stdin.write.call_args_list]
            self.assertEqual([m.get("id") for m in calls], [1, None] + [i for i, _ in frames[1:]])
            self.assertEqual(out["thread_requested"], plan == "business")
            self.assertEqual(out["account_check"]["workspace"], "match")
            self.assertNotIn("example-space", json.dumps(out))

    def test_private_pipe_required(self):
        stream = io.BytesIO(json.dumps(desktop()).encode())
        stream.isatty = lambda: True
        for bad in (stream, io.BytesIO(b'{"bound":true,"bound":false}'), io.BytesIO(b"0" * 4097)):
            with mock.patch.object(adapter, "read_current") as read:
                self.assertEqual(adapter.check(desktop_input=bad)["status"], "invalid_desktop")
                read.assert_not_called()

    def test_alternative_does_not_accept_manual_or_other_chat(self):
        for row in ({"source": "manual", "models": ["6.2 Astra"]},
                    {"source": "by_model"}, {"source": "top_chats", "expectedChat": "A",
                    "chat": "B", "models": ["6.2 Astra"]}):
            code, result = assess("6.3 Astra", selected="6.3 Astra")
            info, _ = simulate()
            with mock.patch.object(adapter, "check", return_value=info):
                attach_current_usage(result, prompted=False, top_chats_reader=lambda: row, expected_chat="A")
            self.assertEqual(result["usage_check"]["models"], [])
            self.assertIn("Top chats", result["usage_check"]["hint"])
            self.assertEqual((code, result["evidence_status"]), (0, "blue"))

    def test_no_reader_is_distinct_from_empty_or_unavailable(self):
        cases = [(None, False, "no_reader"),
                 (mock.Mock(return_value=None), True, "unavailable"),
                 (mock.Mock(return_value=dict(source="top_chats", chat="A", models=[])), True, "empty")]
        for reader, attempted, state in cases:
            info, msgs = simulate()
            code, result = assess("6.3 Astra", selected="6.3 Astra")
            with mock.patch.object(adapter, "check", return_value=info):
                attach_current_usage(result, prompted=False, expected_chat="A", top_chats_reader=reader)
            out = result["usage_check"]
            self.assertEqual((code, result["evidence_status"]), (0, "blue"))
            self.assertEqual((len(msgs), out["thread_requested"]), (1, False))
            self.assertEqual((out["top_chats_attempted"], out["alternative_status"]), (attempted, state))
            self.assertEqual((out["status"], out["models"]), ("personal_plan", []))
            self.assertIn("Analytics", out["hint"])
            self.assertIn("Chats", out["hint"])
            if reader:
                reader.assert_called_once_with()

    def test_callback_cannot_supply_its_own_chat_binding(self):
        for row in (dict(source="top_chats", chat="other", models=["6.2 Astra"]),
                    dict(source="top_chats", chat="other", expectedChat="other", models=["6.2 Astra"]),
                    dict(source="top_chats", chat="local", expectedChat="other", models=["6.2 Astra"])):
            info, _ = simulate()
            code, result = assess("6.3 Astra", selected="6.3 Astra")
            with mock.patch.object(adapter, "check", return_value=info):
                attach_current_usage(result, prompted=True, expected_chat="local", top_chats_reader=lambda: row)
            out = result["usage_check"]
            self.assertEqual((out["alternative_status"], out["models"]), ("other_chat", []))
            self.assertEqual((code, result["evidence_status"], out["hint"]), (0, "blue", None))
            self.assertNotIn("6.2", json.dumps(out))

    def test_missing_host_alias_does_not_invoke_callback(self):
        for expected in (None, "", "a b", 1, True):
            info, _ = simulate()
            reader = mock.Mock()
            _, result = assess("6.3 Astra", selected="6.3 Astra")
            with mock.patch.object(adapter, "check", return_value=info):
                attach_current_usage(result, prompted=False, expected_chat=expected, top_chats_reader=reader)
            reader.assert_not_called()
            out = result["usage_check"]
            self.assertEqual((out["alternative_status"], out["top_chats_attempted"]), ("unbound_chat", False))

    def test_host_first_without_cli_preserves_main_result(self):
        row = dict(source="top_chats", chat="private_alias", models=["6.2 Astra"], partial=True)
        reader = mock.Mock(return_value=row)
        args = dict(selected="6.3 Astra", expected_chat="private_alias", top_chats_reader=reader)
        with mock.patch.object(adapter, "check") as cli:
            self.assertIsNone(assess("6.3 Astra", **args)[1]["usage_check"])
            reader.assert_not_called()
            code, result = assess("6.3 Astra", check_usage=True, **args)
            cli.assert_not_called()
        reader.assert_called_once_with()
        out = result["usage_check"]
        self.assertEqual((out["status"], out["models"]), ("partial", ["gpt-6.2-astra"]))
        self.assertTrue(out["top_chats_attempted"])
        self.assertEqual((code, result["evidence_status"], result["backend_route"]), (0, "blue", "unverified"))
        self.assertNotIn("private_alias", json.dumps(result))

    def test_scoped_reader_errors_and_untrusted_sources(self):
        for reader, expected in ((mock.Mock(side_effect=PermissionError("secret")), "denied"),
                                 (mock.Mock(side_effect=TimeoutError("secret")), "timeout"),
                                 (mock.Mock(side_effect=RuntimeError("secret")), "reader_error"),
                                 (mock.Mock(return_value=dict(source="manual", models=["6.2 Astra"])), "invalid"),
                                 (mock.Mock(return_value=dict(source="by_model")), "invalid"),
                                 (mock.Mock(return_value=dict(source="top_chats", chat="A", models=[],
                                                              title="secret")), "invalid")):
            code, result = assess("6.3 Astra", selected="6.3 Astra", check_usage=True, strict=True,
                                  top_chats_reader=reader, expected_chat="A", usage_prompted=True)
            reader.assert_called_once_with()
            out = result["usage_check"]
            self.assertEqual((code, out["status"], out["models"], out["hint"]), (3, expected, [], None))
            self.assertNotIn("secret", json.dumps(result))

    def test_projection_is_not_an_automatic_read(self):
        row = dict(source="top_chats", chat="A", expectedChat="A", models=["6.3 Astra"])
        _, result = assess("6.3 Astra", check_usage=True, usage_reader=lambda: row)
        out = result["usage_check"]
        self.assertEqual((out["source"], out["top_chats_attempted"]), ("supplied_projection", False))
        self.assertEqual(result["backend_route"], "unverified")

    def test_account_gate_suppresses_top_chats(self):
        for state in ("workspace_unverified", "invalid_desktop", "account_conflict",
                      "no_chatgpt_session", "thread_mismatch", "access_unavailable"):
            reader = mock.Mock()
            _, result = assess("6.3 Astra", selected="6.3 Astra")
            with mock.patch.object(adapter, "check", return_value=adapter.unavailable(state)):
                attach_current_usage(result, prompted=False, expected_chat="A", top_chats_reader=reader)
            reader.assert_not_called()
            out = result["usage_check"]
            self.assertEqual((out["status"], out["top_chats_attempted"]), (state, False))
            self.assertNotIn("Top chats", out["hint"])

    def test_standalone_stops_on_access_or_identity_conflict(self):
        for state in ("workspace_unverified", "invalid_desktop", "account_conflict",
                      "no_chatgpt_session", "thread_mismatch", "access_unavailable"):
            with mock.patch.object(adapter.sys, "argv", ["reader", "--current-main"]), \
                 mock.patch.object(adapter, "check", return_value=adapter.unavailable(state)), \
                 mock.patch("builtins.print") as output:
                self.assertEqual(adapter.main(), 2)
                out = json.loads(output.call_args.args[0])
            self.assertEqual(out["status"], state)
            self.assertIn("Stop", out["hint"])
            self.assertNotIn("Top chats", out["hint"])

    def test_mixed_readers_never_erase_the_main_decision(self):
        for opts in (dict(selected="6.3 Astra"), dict(selected="6.3 Astra", strict=True),
                     dict(blocked=True), dict(reported="6.2 Astra", same_request=True, source="response")):
            plain_code, plain = assess("6.3 Astra", **opts)
            scoped, projection = mock.Mock(), mock.Mock()
            code, result = assess("6.3 Astra", check_usage=True, expected_chat="A", usage_reader=projection,
                                  top_chats_reader=scoped, **opts)
            scoped.assert_not_called()
            projection.assert_not_called()
            self.assertEqual(result["usage_check"]["status"], "invalid")
            self.assertFalse(result["usage_check"]["top_chats_attempted"])
            result["usage_check"] = None
            self.assertEqual((code, result), (plain_code, plain))


class CurrentChatOnlyTests(unittest.TestCase):
    def test_no_reader_has_no_broad_fallback(self):
        for prompted in (False, True):
            code, result = assess("6.3 Astra", selected="6.3 Astra", current_chat_only=True,
                                  usage_prompted=prompted)
            info = result["usage_check"]
            self.assertEqual((info["policy"], info["status"]), ("current_chat_only", "no_reader"))
            self.assertFalse(info["top_chats_attempted"])
            self.assertEqual(info["cli_analytics"], "excluded_multi_chat")
            self.assertEqual(info["models"], [])
            self.assertEqual(bool(info["hint"]), not prompted)
            for term in ("Top chats", "Analytics", "View usage", "/usage"):
                self.assertNotIn(term, info["hint"] or "")
            self.assertEqual((code, result["action"], result["evidence_status"]),
                             (0, "continue_with_review", "blue"))

    def test_exclude_multi_chat_before_reading(self):
        for scope in ("cli_analytics", "multi_chat", "unknown", "filter_after_read", None, True, mock.ANY):
            reader = mock.Mock(return_value=dict(source="top_chats", chat="A", models=["6.2 Astra"]))
            code, result = assess("6.3 Astra", selected="6.3 Astra", current_chat_only=True,
                                  check_usage=True, reader_scope=scope, expected_chat="A",
                                  top_chats_reader=reader)
            reader.assert_not_called()
            info = result["usage_check"]
            self.assertEqual((code, info["status"], info["models"]), (0, "scope_blocked", []))
            self.assertFalse(info["top_chats_attempted"])

    def test_no_legacy_reader_or_later_account_access(self):
        for direct in (None, mock.Mock()):
            legacy = mock.Mock()
            _, result = assess("6.3 Astra", current_chat_only=True, usage_reader=legacy,
                               reader_scope="single_chat", expected_chat="A", top_chats_reader=direct)
            legacy.assert_not_called()
            if direct:
                direct.assert_not_called()
            self.assertEqual(result["usage_check"]["status"], "scope_blocked")
            snapshot = json.dumps(result)
            stream, later = mock.Mock(), mock.Mock()
            with mock.patch.object(adapter, "check") as check:
                attach_current_usage(result, prompted=False, desktop_input=stream,
                                     top_chats_reader=later, expected_chat="A")
            check.assert_not_called()
            later.assert_not_called()
            self.assertEqual(stream.mock_calls, [])
            self.assertEqual(json.dumps(result), snapshot)

    def test_pre_scoped_reader_still_needs_independent_binding(self):
        for expected, returned, status, attempts in (
                (None, "local", "unbound_chat", 0), ("local", "different", "other_chat", 1),
                ("local", "local", "available", 1)):
            reader = mock.Mock(return_value=dict(source="top_chats", chat=returned, models=["6.2 Astra"]))
            code, result = assess("6.3 Astra", current_chat_only=True, selected="6.3 Astra",
                                  expected_chat=expected, top_chats_reader=reader, reader_scope="single_chat")
            info = result["usage_check"]
            self.assertEqual((reader.call_count, info["status"]), (attempts, status))
            self.assertEqual(info["models"], ["gpt-6.2-astra"] if status == "available" else [])
            self.assertNotIn("local", json.dumps(info))
            self.assertNotIn("Analytics", info["hint"] or "")
            self.assertEqual((code, result["evidence_status"], result["backend_route"]), (0, "blue", "unverified"))

    def test_no_promotion_on_missing_or_denied_usage(self):
        for opts in ({}, dict(configured="6.3 Astra"), dict(selected="6.3 Astra", strict=True),
                     dict(blocked=True), dict(selected="6.3 Astra", rerouted_from="6.3 Astra",
                                              rerouted_to="6.2 Astra", same_turn=True),
                     dict(reported="6.2 Astra", same_request=True, source="response"),
                     dict(reported="6.3 Astra", same_request=True, source="response")):
            before = assess("6.3 Astra", **opts)
            reader = mock.Mock(side_effect=PermissionError("private"))
            code, result = assess("6.3 Astra", current_chat_only=True, **opts, expected_chat="A",
                                  top_chats_reader=reader, reader_scope="single_chat")
            reader.assert_called_once_with()
            info = result["usage_check"]
            self.assertEqual(info["status"], "denied")
            self.assertNotIn("private", json.dumps(info))
            self.assertNotIn("Top chats", info["hint"] or "")
            result["usage_check"] = None
            self.assertEqual(before, (code, result))

    def test_conflicting_flags_rejected_before_input_or_cli(self):
        for flags in (["--usage-stdin"], ["--current-usage"], ["--current-usage", "--desktop-stdin"],
                      ["--desktop-stdin"], ["--prior-null"]):
            args = ["route", "--target", "6.3 Astra", "--current-chat-only"] + flags
            with mock.patch.object(route.sys, "argv", args), mock.patch.object(route.sys, "stdin") as stream, \
                 mock.patch.object(route.sys, "stderr", io.StringIO()), mock.patch.object(adapter, "check") as cli:
                with self.assertRaises(SystemExit) as caught:
                    route.main()
                self.assertEqual(caught.exception.code, 2)
                cli.assert_not_called()
                self.assertEqual(stream.mock_calls, [])

    def test_scoped_cli_never_opens_account_or_promotes_choice(self):
        args = ["route", "--target", "6.3 Astra", "--selected", "6.3 Astra", "--current-chat-only"]
        with mock.patch.object(route.sys, "argv", args), mock.patch.object(adapter, "check") as cli, \
             mock.patch("builtins.print") as output:
            self.assertEqual(route.main(), 0)
            result = json.loads(output.call_args.args[0])
        cli.assert_not_called()
        self.assertEqual((result["evidence_status"], result["report_relation"]), ("blue", "unknown"))
        self.assertEqual(result["usage_check"]["cli_analytics"], "excluded_multi_chat")

    def test_single_chat_per_response_evidence(self):
        args = ["route", "--target", "6.3 Astra", "--selected", "6.3 Astra",
                "--current-chat-only", "--evidence-stdin"]
        for actor, key, code, colour in (("main", "local", 4, "red"), ("subagent", "local", 0, "blue"),
                                          ("unknown", "local", 0, "blue"), ("main", "other", 0, "blue")):
            data = {"expected": {"responseId": "local"},
                    "response": {"id": key, "object": "response", "status": "completed",
                                 "model": "6.2 Astra", "actor": actor}}
            with mock.patch.object(route.sys, "argv", args), mock.patch.object(route.sys, "stdin") as stream, \
                 mock.patch.object(adapter, "check") as cli, mock.patch("builtins.print") as output:
                stream.buffer = io.BytesIO(json.dumps(data).encode())
                self.assertEqual(route.main(), code)
                result = json.loads(output.call_args.args[0])
            cli.assert_not_called()
            self.assertEqual((result["evidence_status"], result["backend_route"]), (colour, "unverified"))
            self.assertEqual(result["usage_check"]["policy"], "current_chat_only")
            self.assertNotIn("local", json.dumps(result))

    def test_desktop_file_redirection_stops_before_read(self):
        for mode in (stat.S_IFREG, stat.S_IFCHR, stat.S_IFDIR):
            stream = mock.Mock(spec=["isatty", "fileno", "read"])
            stream.isatty.return_value = False
            stream.fileno.return_value = 7
            with mock.patch.object(adapter.os, "fstat", return_value=mock.Mock(st_mode=mode)), \
                 mock.patch.object(adapter, "read_current") as cli:
                result = adapter.check(desktop_input=stream)
            self.assertEqual(result["status"], "invalid_desktop")
            stream.read.assert_not_called()
            cli.assert_not_called()

        with mock.patch.object(adapter.os, "fstat", side_effect=OSError), \
             mock.patch.object(adapter, "read_current") as cli:
            self.assertEqual(adapter.check(desktop_input=stream)["status"], "invalid_desktop")
        stream.read.assert_not_called()
        cli.assert_not_called()

    def test_anonymous_pipe_accepts_minimal_desktop_projection(self):
        stream = mock.Mock(spec=["isatty", "fileno", "read"])
        stream.isatty.return_value = False
        stream.fileno.return_value = 7
        stream.read.return_value = json.dumps(desktop()).encode()
        with mock.patch.object(adapter.os, "fstat", return_value=mock.Mock(st_mode=stat.S_IFIFO)), \
             mock.patch.object(adapter, "read_current", return_value={"status": "fixture"}) as cli:
            result = adapter.check(desktop_input=stream)
        self.assertEqual(result["status"], "fixture")
        cli.assert_called_once()
