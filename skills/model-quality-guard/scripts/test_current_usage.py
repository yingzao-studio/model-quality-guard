"""Offline regression cases. Never starts a CLI, reads a real thread, or uses the network."""
import io
import json
import unittest
from unittest import mock

import current_usage as adapter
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
            json.dumps({"id": 2, "result": reply("gpt-6.3-astra")}).encode() + b"\n")
        with mock.patch.object(adapter, "checked_cli", return_value="fake.exe"), \
             mock.patch.object(adapter, "os", mock.Mock(environ={"CODEX_THREAD_ID": CHAT})), \
             mock.patch.object(adapter.subprocess, "Popen", return_value=fake) as popen:
            self.assertEqual(read()["models"], ["gpt-6.3-astra"])
            popen.assert_called_once()
        self.assertEqual([i["method"] for i in fake.stdin.requests],
                         ["initialize", "initialized", "account/usage/read"])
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
