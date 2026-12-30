"""The delivery adapter against an installed engine. Usage: delivery_real_test.py BINARY ENGINE"""

import json
from pathlib import Path
import signal
import sys
import unittest

from delivery_inputs import (HEADER, baseline, delivery_job, interruptible_engine, rows,
                             sha256)
from delivery_scenario import DeliveryScenario

ENGINE = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
class RealDeliveryTest(DeliveryScenario):
    def setUp(self):
        super().setUp()
        self.assertTrue(ENGINE and ENGINE.is_file(), "pass the engine executable to this test")
        self.flag = self.home / "interrupt"
        self.program.write_text(interruptible_engine(ENGINE, self.flag))
        self.register_engine(self.program)

    def prepare(self, source, previous=None, **changes):
        job = delivery_job(self.attempt, source, previous)
        job.update(changes)
        self.register_job(job)

    def deliver(self, *extra):
        body = self.finish(self.start(*extra), "succeeded")
        steps = self.steps(body)
        branch = "eligible" if steps["eligible"]["status"] == "succeeded" else "held"
        return steps["process"], branch

    def quality(self):
        return json.loads((self.attempt / "delivery" / "quality.json").read_text())

    def test_a_populated_delivery_is_eligible(self):
        self.prepare(rows(50))
        process, branch = self.deliver()
        self.assertEqual(("eligible", "pass", 0), (branch, process["output"]["quality_status"],
                                                   process["output"]["rejected_rows"]))
        manifest = (self.attempt / "delivery" / "manifest.json").read_bytes()
        self.assertEqual(sha256(manifest), process["output"]["manifest_sha256"])

    def test_a_sharp_decline_is_held(self):
        self.prepare(rows(76), previous=baseline(132))
        process, branch = self.deliver()
        self.assertEqual(("held", "hold"), (branch, process["output"]["quality_status"]))
        self.assertIn("SHARP_DECLINE", self.quality()["reasons"])

    def test_an_unexpected_empty_delivery_is_held(self):
        self.prepare("")
        _, branch = self.deliver()
        self.assertEqual("held", branch)
        self.assertEqual(["EMPTY_INPUT"], self.quality()["reasons"])

    def test_rejected_rows_complete_the_step(self):
        self.prepare(rows(9) + rows(1, start=10, country="vn"))
        process, branch = self.deliver()
        self.assertEqual(("eligible", 1), (branch, process["output"]["rejected_rows"]))

    def test_an_input_that_changed_is_refused(self):
        self.prepare(rows(3))
        (self.attempt / "input" / "stores.csv").write_text(HEADER + rows(4))
        body = self.finish(self.start(), "failed", 1)
        self.assertEqual("E_INPUT_CHANGED", self.steps(body)["process"]["code"])

    def test_a_crash_after_publication_is_verified_not_repeated(self):
        self.prepare(rows(50))
        self.flag.write_text("after")
        crashed = self.start("--key", "daily", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        manifest = self.attempt / "delivery" / "manifest.json"
        published = (manifest.read_bytes(), manifest.stat().st_mtime_ns)
        process, branch = self.deliver("--key", "daily")
        self.assertEqual((1, "eligible"), (process["attempt"], branch))
        self.assertEqual(published, (manifest.read_bytes(), manifest.stat().st_mtime_ns))

    def test_a_killed_engine_resumes_the_same_attempt(self):
        self.prepare(rows(200_000))
        self.flag.write_text("midway")
        crashed = self.start("--key", "daily", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        self.assertFalse((self.attempt / "delivery" / "manifest.json").exists(),
                         "the engine finished before it was stopped")
        process, branch = self.deliver("--key", "daily")
        self.assertEqual((2, "eligible", "attempt-01"),
                         (process["attempt"], branch, process["output"]["attempt_id"]))


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
