import unittest

from probe import cli_advice, plan


class ProbeTests(unittest.TestCase):
    def test_running_daemon_may_lag_the_cli(self):
        info = plan(cli="0.180.0", minimum="0.177.1", web="ok", minimum_verified=True,
                    daemon_status="running", daemon_cli="0.180.0", app_server="0.169.0")
        self.assertEqual(info["cli_check"], "meets_supplied_minimum")
        self.assertEqual(info["runtime_relation"], "server_older")
        self.assertEqual(info["compatibility"], "unverified")
        self.assertEqual(info["cli_notice"], "check_running_service")

    def test_unconfirmed_service_is_never_assumed(self):
        for state in ("stopped", "unknown", "unsupported", "unavailable"):
            self.assertEqual(plan(cli="0.180.0", daemon_status=state,
                                  app_server="0.169.0")["runtime_relation"], "unknown")
        self.assertEqual(plan(cli="0.180.0", daemon_status="running")["runtime_relation"], "unknown")

    def test_runtime_and_cli_channel_mismatch(self):
        for version, expected in (("1.10.0", "server_newer"), ("1.9.9", "same")):
            self.assertEqual(plan(cli="1.9.9", daemon_status="running",
                                  app_server=version)["runtime_relation"], expected)
        info = plan(cli="1.2.0", daemon_cli="1.1.0", app_server="1.2.0", daemon_status="running")
        self.assertEqual(info["runtime_relation"], "cli_source_conflict")
        self.assertEqual(info["cli_notice"], "check_sources_and_channel")
        with self.assertRaises(ValueError):
            plan(cli="1.2.0", daemon_status="fake")

    def test_offline_wins(self):
        self.assertEqual(plan(offline=True, web="ok", local="ok")["network"], "offline")
        self.assertEqual(plan(web="failed")["network"], "offline")

    def test_web_and_shell_are_separate(self):
        self.assertEqual(plan(web="ok", local="failed")["network"], "verified_web_tool")
        self.assertEqual(plan(web="failed", local="ok")["network"], "verified_local_target_only")

    def test_hardware_visibility_is_insufficient(self):
        self.assertEqual(plan(gpu="visible", needs_gpu=True)["compute"], "cpu_or_manual")
        self.assertEqual(plan(gpu="workload_verified")["compute"], "cpu_or_manual")
        self.assertEqual(plan(gpu="workload_verified", needs_gpu=True)["compute"], "gpu_eligible")

    def test_version_scope(self):
        self.assertEqual(plan()["cli_check"], "unknown")
        self.assertEqual(plan(cli="0.169.0", minimum="0.177.1")["cli_check"], "below_minimum")
        self.assertEqual(plan(cli="1.10.0", minimum="1.9.9")["cli_check"], "meets_supplied_minimum")
        for version in (None, "1.2.dev", "1.2.3-rc"):
            with self.assertRaises(ValueError):
                plan(cli=version, minimum="1.2.3")

    def test_reject_string_flags(self):
        with self.assertRaises(ValueError):
            plan(gpu="workload_verified", needs_gpu="false")

    def test_current_minimum_and_release_are_independent(self):
        info = plan(cli="codex-cli 0.177.1", minimum="0.177.1", stable="0.180.0",
                    web="ok", minimum_verified=True, release_verified=True)
        self.assertEqual(info["cli_check"], "meets_supplied_minimum")
        self.assertEqual(info["stable_relation"], "newer_available")
        self.assertEqual(info["cli_notice"], "review_optional_update")
        self.assertEqual(info["compatibility"], "unverified")

    def test_later_requirement_changes_advice(self):
        info = plan(cli="0.180.0", minimum="0.181.0", web="ok", minimum_verified=True)
        self.assertEqual(info["cli_notice"], "below_verified_minimum")
        self.assertEqual(info["stable_relation"], "unknown")

    def test_illustrative_patch_is_not_a_release(self):
        info = plan(cli="0.177.1", minimum="0.177.1", stable="0.177.2",
                    web="ok", minimum_verified=True)
        self.assertEqual(info["stable_relation"], "unknown")
        self.assertEqual(info["cli_notice"], "minimum_met_only")

    def test_offline_suppresses_freshness_claims(self):
        info = plan(cli="0.169.0", minimum="0.177.1", stable="0.180.0",
                    minimum_verified=True, release_verified=True, web="ok", offline=True)
        self.assertEqual(info["cli_notice"], "verify_minimum")
        self.assertEqual(info["stable_relation"], "unknown")
        self.assertEqual(info["cli_check"], "below_minimum")

    def test_unavailable_or_conflicting_sources(self):
        self.assertEqual(plan(cli="0.180.0")["cli_notice"], "verify_minimum")
        self.assertEqual(plan(cli="0.180.0", stable="0.180.0", release_verified=True,
                              local="ok")["stable_relation"], "same")
        self.assertEqual(plan(cli="0.179.0", minimum="0.181.0", stable="0.180.0",
                              minimum_verified=True, release_verified=True,
                              web="ok")["cli_notice"], "check_sources_and_channel")
        self.assertEqual(plan(cli="0.190.0", minimum="0.177.1", stable="0.180.0",
                              minimum_verified=True, release_verified=True,
                              web="ok")["cli_notice"], "check_sources_and_channel")

    def test_refuse_prerelease_and_incomplete_attestations(self):
        for kwargs in ({"stable": "0.190.0-alpha.1"}, {"minimum_verified": True},
                       {"release_verified": True}, {"release_verified": "false"},
                       {"stable": "0.177.2 example"}, {"cli": "codex-cli 0.181.0-rc.1"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan(**{"cli": "0.179.0", **kwargs})

    def test_helper_requires_real_verification_flags(self):
        with self.assertRaises(ValueError):
            cli_advice("0.169.0", "0.177.1", "0.180.0", "false", "false")
        with self.assertRaises(ValueError):
            cli_advice("0.169.0", None, None, False, True)

    def test_even_unused_version_inputs_are_validated(self):
        for opts in (dict(daemon_status="stopped", app_server="private@example.invalid"),
                     dict(daemon_status="unknown", daemon_cli="not-a-version"),
                     dict(daemon_status="running", daemon_cli="not-a-version"),
                     dict(cli="0.169.0", daemon_status="running",
                          daemon_cli="0.170.0", app_server="private@example.invalid")):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                plan(**opts)
