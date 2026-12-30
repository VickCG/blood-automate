"""The delivery adapter against a fake engine. Usage: etl_test.py BINARY"""

import signal
import sys
import unittest

from delivery_scenario import JOB, DeliveryScenario

COMMANDS = ["bundle-check", "bundle-status", "bundle"]


class DeliveryTest(DeliveryScenario):
    def process(self, body):
        return self.steps(body)["process"]

    def branches(self, body):
        steps = self.steps(body)
        return steps["eligible"]["status"], steps["held"]["status"]

    def fails_with(self, code, attempts=1):
        body = self.finish(self.start(), "failed", 1)
        self.assertEqual((code, attempts),
                         (self.process(body)["code"], self.process(body)["attempt"]))
        self.assertEqual(("skipped", "skipped"), self.branches(body))

    def test_a_passing_delivery_takes_the_eligible_branch(self):
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(("succeeded", "skipped"), self.branches(body))
        output = self.process(body)["output"]
        self.assertEqual(("pass", "daily-1", "run-1", "attempt-01", 0),
                         (output["quality_status"], output["manifest_handle"], output["run_id"],
                          output["attempt_id"], output["rejected_rows"]))
        self.assertRegex(output["manifest_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(COMMANDS, self.commands())

    def test_a_held_delivery_is_never_eligible(self):
        self.behave(bundle=[{"quality": "hold"}])
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(("skipped", "succeeded"), self.branches(body))

    def test_rejected_rows_complete_with_their_count(self):
        self.behave(bundle=[{"rejected": 7}])
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(7, self.process(body)["output"]["rejected_rows"])

    def test_an_exit_code_alone_is_not_an_approval(self):
        cases = (({"missing_manifest": True}, "E_DELIVERY_MANIFEST"),
                 ({"stale_digest": True}, "E_DELIVERY_DIGEST"),
                 ({"contract": "2.0"}, "E_DELIVERY_CONTRACT"),
                 ({"quality": "unsure"}, "E_DELIVERY_QUALITY"),
                 ({"run_id": "run-2"}, "E_DELIVERY_IDENTITY"),
                 ({"stdout": "done"}, "E_DELIVERY_REPORT"),
                 ({"stdout": ""}, "E_DELIVERY_REPORT"))
        for number, (behaviour, code) in enumerate(cases):
            with self.subTest(code=code, number=number):
                self.behave(bundle=[behaviour])
                (self.attempt / "delivery" / "manifest.json").unlink(missing_ok=True)
                body = self.finish(self.start("--key", str(number)), "failed", 1)
                self.assertEqual(code, self.process(body)["code"])
                self.assertEqual(("skipped", "skipped"), self.branches(body))

    def test_a_sandbox_failure_is_never_retried(self):
        self.behave(**{"bundle-check": [{"refuse": "E_SANDBOX"}]})
        self.fails_with("E_SANDBOX")
        self.assertEqual(["bundle-check"], self.commands())

    def test_refusals_keep_their_code(self):
        self.behave(bundle=[{"refuse": "E_SCHEMA"}])
        self.fails_with("E_SCHEMA")

    def test_an_invalid_job_is_refused_by_the_engine(self):
        self.behave(**{"bundle-check": [{"refuse": "E_PLAN", "exit": 2}]})
        self.fails_with("E_PLAN")

    def test_a_locked_attempt_is_retried(self):
        self.behave(bundle=[{"refuse": "E_LOCKED"}, {}])
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(2, self.process(body)["attempt"])
        self.assertEqual(1, self.publications())

    def test_heavy_diagnostics_do_not_hide_the_code(self):
        self.behave(bundle=[{"flood": 8 * 1024 * 1024, "refuse": "E_SCHEMA"}])
        self.fails_with("E_SCHEMA")

    def test_never_runs_a_program_that_is_not_the_approved_one(self):
        self.register_engine(self.program, "0" * 64)
        self.fails_with("E_BINARY_DIGEST")
        self.assertEqual([], self.commands())

    def test_refuses_a_job_it_was_not_given(self):
        for value, code in (("absent", "E_JOB_UNKNOWN"), ("../one", "E_JOB_HANDLE"),
                            (7, "E_INPUT_TYPE")):
            self.write("input.json", {"value": value})
            if code == "E_INPUT_TYPE":
                refused = self.start()
                self.assertEqual(2, refused.returncode, refused.stdout)
                continue
            self.fails_with(code)
        (self.attempt / "job.json").write_text(str(dict(JOB, run_id="other")))
        self.write("input.json", {"value": "daily-1"})
        self.fails_with("E_JOB_CHANGED")
        self.assertEqual([], self.commands())

    def test_a_crash_after_publication_publishes_once(self):
        self.behave(bundle=[{"kill_engine": True}, {}])
        crashed = self.start("--key", "daily", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        body = self.finish(self.start("--key", "daily"), "succeeded")
        self.assertEqual(1, self.process(body)["attempt"])
        self.assertEqual(("succeeded", "skipped"), self.branches(body))
        self.assertEqual(1, self.publications())
        self.assertEqual(COMMANDS + ["bundle-status", "bundle"], self.commands())

    def test_an_interrupted_attempt_is_resumed_in_place(self):
        self.define_quality_branch(timeout_seconds=2)
        self.behave(bundle=[{"sleep": 60}, {}])
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(2, self.process(body)["attempt"])
        self.assertEqual(1, self.publications())

    def test_keeps_paths_and_records_out_of_the_state(self):
        self.finish(self.start(), "succeeded")
        kept = b"".join(path.read_bytes() for path in self.state.iterdir())
        self.assertNotIn(str(self.attempt).encode(), kept)
        self.assertNotIn(str(self.jobs).encode(), kept)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
