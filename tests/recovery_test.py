"""Crashes, retries, waits, cancellation and ownership. Usage: recovery_test.py BINARY"""

import os
from pathlib import Path
import resource
import signal
import sys
import time
import unittest

from engine import invoke, report
from scenario import DONE, EFFECT, Scenario, action, step

ACCEPTED = {"reply": {"status": "accepted", "handle": "job-1"}, "effect": True}
PENDING = {"reply": {"status": "pending", "handle": "job-1"}}
ABSENT = {"reply": {"status": "absent"}}
LOST = {"effect": True, "kill_engine": True}


def retryable(code="E_BUSY_TARGET"):
    return {"reply": {"status": "retryable", "code": code}}


class CrashTest(Scenario):
    def crash(self):
        result = self.start("--key", "k", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, result.returncode, result.stdout + result.stderr)
        self.settle_worker()
        return self.run_id()

    def settle_worker(self):
        deadline = time.monotonic() + 30
        while len(self.lines("finished.log")) < len(self.lines("calls.log")):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.05)
        time.sleep(0.1)

    def run_id(self):
        return self.lines("calls.log")[0].split()[1].split(".")[0]

    def test_a_lost_reply_is_recovered_by_lookup(self):
        self.script(perform=[LOST], lookup=[DONE])
        body = self.finish(self.resume(self.crash()), "succeeded")
        self.assertEqual(1, self.steps(body)["send"]["attempt"])
        self.assertEqual(["perform", "lookup"], self.operations())
        self.assertEqual(1, len(self.lines("effects.log")))

    def test_an_effect_proven_absent_is_performed_again(self):
        self.script(perform=[{"kill_engine": True}, EFFECT], lookup=[ABSENT])
        body = self.finish(self.resume(self.crash()), "succeeded")
        self.assertEqual(2, self.steps(body)["send"]["attempt"])
        self.assertEqual(["perform", "lookup", "perform"], self.operations())
        self.assertEqual(1, len(self.lines("effects.log")))
        keys = {line.split()[1] for line in self.lines("calls.log")}
        self.assertEqual(1, len(keys), "the logical effect key changed")

    def test_an_unknowable_outcome_waits_for_an_operator(self):
        self.script(perform=[LOST], lookup=[{"reply": {"status": "unknown"}}, DONE])
        run_id = self.crash()
        blocked = self.finish(self.resume(run_id), "needs_attention", 3)
        self.assertEqual("needs_attention", self.steps(blocked)["send"]["status"])
        self.assertEqual(1, len(self.lines("effects.log")))
        self.finish(self.resume(run_id), "succeeded")
        self.assertEqual(1, len(self.lines("effects.log")))

    def test_an_action_without_lookup_is_never_repeated(self):
        self.register(action("fake.send", self.home, lookup=None))
        self.script(perform=[LOST])
        run_id = self.crash()
        for _ in range(2):
            body = self.finish(self.resume(run_id), "needs_attention", 3)
            self.assertEqual("E_OUTCOME_UNKNOWN", self.steps(body)["send"]["code"])
        self.assertEqual(["perform"], self.operations())

    def test_a_worker_that_outlives_its_engine_is_not_doubled(self):
        self.script(perform=[{"kill_engine": True, "effect": True, "sleep": 4}], lookup=[DONE])
        result = self.start("--key", "k", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, result.returncode)
        run_id = self.run_id()
        early = self.finish(self.resume(run_id, "--wait-seconds", "0"), "running")
        self.assertEqual("E_WORKER_ALIVE", self.steps(early)["send"]["code"])
        self.assertEqual(["perform"], self.operations())
        self.settle_worker()
        time.sleep(2)
        self.finish(self.resume(run_id), "succeeded")
        self.assertEqual(["perform", "lookup"], self.operations())

    def test_a_stale_owner_cannot_write_after_takeover(self):
        self.script(perform=[{**EFFECT, "sleep": 2}], lookup=[DONE])
        owner = self.launch("--key", "k", "--lease-seconds", "1")
        self.wait_for_calls(1)
        run_id = self.run_id()
        owner.send_signal(signal.SIGSTOP)
        self.settle_worker()
        time.sleep(1.5)
        taken = self.finish(self.resume(run_id), "succeeded")
        owner.send_signal(signal.SIGCONT)
        output, _ = owner.communicate(timeout=30)
        self.assertEqual(1, owner.returncode, output)
        self.assertIn("E_LEASE_LOST", output)
        self.assertEqual(taken["steps"], self.inspect(run_id)["steps"])
        self.assertEqual(1, len(self.lines("effects.log")))

    def test_a_second_invocation_does_not_run_a_held_step(self):
        self.script(perform=[{**EFFECT, "sleep": 3}])
        owner = self.launch("--key", "k")
        self.wait_for_calls(1)
        second = self.finish(self.start("--key", "k"), "running")
        self.assertEqual(False, second["created"])
        refused = self.resume(second["run_id"])
        self.assertEqual((1, "E_BUSY"), (refused.returncode, report(refused)["code"]))
        output, _ = owner.communicate(timeout=30)
        self.assertEqual(0, owner.returncode, output)
        self.assertEqual(["perform"], self.operations())

    def wait_for_calls(self, count):
        deadline = time.monotonic() + 30
        while len(self.lines("calls.log")) < count:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)

    def test_resume_keeps_the_approved_definition_and_adapters(self):
        self.register(action("fake.send", self.home, mode="async", poll_seconds=1))
        self.script(perform=[ACCEPTED], poll=[DONE])
        waiting = self.finish(self.start("--wait-seconds", "0"), "waiting")
        self.register(action("fake.send", self.home, mode="async", arguments=["elsewhere"]))
        refused = self.resume(waiting["run_id"])
        self.assertEqual((2, "E_ADAPTER_DRIFT"), (refused.returncode, report(refused)["code"]))
        self.register(action("fake.send", self.home, mode="async", poll_seconds=1))
        self.define(step("other"))
        body = self.finish(self.resume(waiting["run_id"]), "succeeded")
        self.assertEqual(["send"], [entry["id"] for entry in body["steps"]])


class RetryTest(Scenario):
    def test_retries_with_delay_until_it_succeeds(self):
        self.script(perform=[retryable(), retryable(), EFFECT])
        started = time.monotonic()
        body = self.finish(self.start(), "succeeded")
        self.assertGreaterEqual(time.monotonic() - started, 3.0)
        self.assertEqual(3, self.steps(body)["send"]["attempt"])

    def test_stops_at_the_attempt_budget_across_restarts(self):
        self.define(step("send", max_attempts=2))
        self.script(perform=[retryable()])
        first = self.finish(self.start("--wait-seconds", "0"), "waiting")
        self.assertEqual("retry_wait", self.steps(first)["send"]["status"])
        time.sleep(1.5)
        body = self.finish(self.resume(first["run_id"]), "failed", 1)
        self.assertEqual(2, self.steps(body)["send"]["attempt"])
        self.assertEqual(2, len(self.lines("calls.log")))

    def test_never_retries_a_refusal_of_permission_or_policy(self):
        for number, code in enumerate(("E_PERMISSION", "E_POLICY", "E_SIGNATURE")):
            self.script(perform=[retryable(code)])
            body = self.finish(self.start("--key", str(number)), "failed", 1)
            self.assertEqual((1, code), (self.steps(body)["send"]["attempt"],
                                         self.steps(body)["send"]["code"]))

    def test_stops_at_the_total_deadline(self):
        self.define(step("send", deadline_seconds=1, max_attempts=10))
        self.script(perform=[retryable()])
        body = self.finish(self.start(), "failed", 1)
        self.assertEqual("E_DEADLINE", self.steps(body)["send"]["code"])

    def test_a_program_that_cannot_start_is_retried_then_failed(self):
        self.register(action("fake.send", self.home, program="/nonexistent/tool"))
        self.define(step("send", max_attempts=2))
        body = self.finish(self.start(), "failed", 1)
        self.assertEqual(2, self.steps(body)["send"]["attempt"])


class WaitTest(Scenario):
    def setUp(self):
        super().setUp()
        self.register(action("fake.send", self.home, mode="async", poll_seconds=1))

    def test_polls_until_the_job_finishes(self):
        self.script(perform=[ACCEPTED], poll=[PENDING, PENDING, DONE])
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(["perform", "poll", "poll", "poll"], self.operations())
        self.assertEqual(1, self.steps(body)["send"]["attempt"])

    def test_a_wait_outlives_the_process(self):
        self.script(perform=[ACCEPTED], poll=[DONE])
        waiting = self.finish(self.start("--wait-seconds", "0"), "waiting")
        time.sleep(1.2)
        self.finish(self.resume(waiting["run_id"]), "succeeded")
        self.assertEqual(1, len(self.lines("effects.log")))

    def test_a_wait_past_its_deadline_stops(self):
        self.define(step("send", deadline_seconds=2))
        self.script(perform=[ACCEPTED], poll=[PENDING])
        body = self.finish(self.start(), "stopped", 1)
        self.assertEqual("E_DEADLINE", self.steps(body)["send"]["code"])

    def test_cancel_stops_new_work_and_reports_what_it_cannot_stop(self):
        self.define(step("send"), step("next", needs=["send"]))
        self.script(perform=[ACCEPTED], poll=[PENDING])
        waiting = self.finish(self.start("--wait-seconds", "0"), "waiting")
        asked = report(invoke("cancel", waiting["run_id"], "--state", self.state))
        self.assertEqual(True, asked["cancel_requested"])
        body = self.finish(self.resume(waiting["run_id"]), "needs_attention", 3)
        self.assertEqual("E_CANCEL_PENDING", self.steps(body)["send"]["code"])
        self.assertEqual("cancelled", self.steps(body)["next"]["status"])
        self.assertEqual(1, len(self.lines("effects.log")))


class ProcessTest(Scenario):
    def is_gone(self):
        return all(not Path(f"/proc/{pid}").exists() for pid in self.lines("pids.log"))

    def test_cancel_stops_a_running_tool_and_looks_up_its_effect(self):
        self.define(step("send"), step("next", needs=["send"]))
        self.script(perform=[{"sleep": 60}], lookup=[ABSENT])
        owner = self.launch("--key", "k")
        deadline = time.monotonic() + 30
        while not self.lines("calls.log"):
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        run_id = self.lines("calls.log")[0].split()[1].split(".")[0]
        invoke("cancel", run_id, "--state", self.state)
        output, _ = owner.communicate(timeout=30)
        self.assertEqual(1, owner.returncode, output)
        self.assertIn('"status":"cancelled"', output)
        self.assertEqual(["perform", "lookup"], self.operations())
        self.assertTrue(self.is_gone())

    def test_a_timeout_stops_a_tool_that_ignores_the_first_request(self):
        self.define(step("send", timeout_seconds=1))
        self.script(perform=[{"effect": True, "ignore_term": True, "sleep": 60}], lookup=[DONE])
        started = time.monotonic()
        self.finish(self.start(), "succeeded")
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(["perform", "lookup"], self.operations())
        self.assertTrue(self.is_gone())

    def test_a_flood_is_drained_in_bounded_memory(self):
        self.script(perform=[{**EFFECT, "flood": 200 * 1024 * 1024}])
        self.finish(self.start(), "succeeded")
        peak_kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        self.assertLess(peak_kib, 100 * 1024)

    def test_an_oversized_reply_is_not_a_result(self):
        self.script(perform=[{"effect": True, "raw": "x" * 200_000}], lookup=[DONE])
        self.finish(self.start(), "succeeded")
        self.assertEqual(["perform", "lookup"], self.operations())


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
