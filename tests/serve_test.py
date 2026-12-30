"""The scheduler: timers, downtime, overlap, limits and restarts. Usage: serve_test.py BINARY"""

from pathlib import Path
import sqlite3
import sys
import time
import unittest

from engine import invoke, report
from scenario import DONE, EFFECT, action, step
from serve_scenario import ServeScenario

ACCEPTED = {"reply": {"status": "accepted", "handle": "job-1"}, "effect": True}
PENDING = {"reply": {"status": "pending", "handle": "job-1"}}
ABSENT = {"reply": {"status": "absent"}}
THROTTLED = {"reply": {"status": "retryable", "code": "E_THROTTLED"}}


class TimerTest(ServeScenario):
    def test_a_timer_starts_one_run_for_each_instant(self):
        self.script(perform=[EFFECT])
        self.configure(self.schedule("sample", [step("send")]))
        process = self.serve()
        self.wait_for(lambda: len(self.lines("effects.log")) >= 2)
        summary = self.stop(process)
        started = self.occurrences("started")
        instants = [entry["scheduled_ms"] for entry in started]
        self.assertEqual(len(instants), len(set(instants)))
        self.assertEqual({0}, {instant % 1000 for instant in instants})
        self.assertEqual({"UTC"}, {entry["timezone"] for entry in started})
        self.assertEqual({1}, {entry["revision"] for entry in started})
        self.assertGreaterEqual(summary["occurrences"], 2)
        self.assertEqual(0, summary["aborted"])
        keys = self.lines("effects.log")
        self.assertEqual(len(keys), len(set(keys)))

    def test_downtime_is_recorded_once_and_not_replayed(self):
        self.script(perform=[DONE])
        self.configure(self.schedule("sample", [step("send")]))
        process = self.serve()
        self.wait_for(lambda: self.occurrences("started"))
        self.stop(process)
        before = len(self.occurrences("started"))
        time.sleep(3.5)
        process = self.serve()
        self.wait_for(lambda: self.occurrences("missed"))
        self.stop(process)
        missed = self.occurrences("missed")
        self.assertEqual(1, len(missed), missed)
        self.assertGreaterEqual(missed[0]["missed"], 2)
        self.assertLessEqual(len(self.occurrences("started")) - before, 4)

    def test_an_unfinished_run_makes_the_next_instant_a_recorded_skip(self):
        self.script(perform=[{**DONE, "sleep": 4}])
        self.configure(self.schedule("sample", [step("send")]))
        process = self.serve("--workers", "4")
        self.wait_for(lambda: len(self.occurrences("skipped_overlap")) >= 2)
        self.stop(process)
        self.assertEqual(1, self.peak("fake.send"))

    def test_a_second_scheduler_is_refused(self):
        self.script(perform=[DONE])
        self.configure(self.schedule("sample", [step("send")]))
        process = self.serve()
        self.wait_for(lambda: self.occurrences("started"))
        second = invoke("serve", "serve.yaml", "--state", self.state, cwd=self.home)
        self.assertEqual((1, "E_BUSY"), (second.returncode, report(second)["code"]))
        self.stop(process)

    def test_killing_the_scheduler_never_doubles_an_instant(self):
        self.script(perform=[EFFECT], lookup=[{"from_record": True}])
        self.configure(self.schedule("sample", [step("send")]))
        for attempt in range(6):
            process = self.serve()
            time.sleep(0.4 + attempt * 0.23)
            process.kill()
            process.wait(timeout=30)
        started_before = len(self.occurrences("started"))
        process = self.serve()
        self.wait_for(lambda: len(self.occurrences("started")) >= max(3, started_before + 1))
        self.stop(process)
        connection = sqlite3.connect(self.state / "state.db")
        runs = connection.execute("SELECT count(*), count(DISTINCT request_key) FROM runs")
        total, distinct = runs.fetchone()
        started = connection.execute(
            "SELECT count(*) FROM occurrences WHERE disposition = 'started'").fetchone()[0]
        connection.close()
        self.assertEqual((total, total), (distinct, started))
        effects = self.lines("effects.log")
        self.assertEqual(len(effects), len(set(effects)))

    def test_what_cannot_be_scheduled_is_refused_before_it_starts(self):
        entry = self.schedule("sample", [step("send")])
        cases = [
            ((entry, entry), "E_PLAN_DUPLICATE"),
            ((self.schedule("zoned", [step("send")], type="interval", every_seconds=60,
                            timezone="Asia/Saigon"),), "E_PLAN_TIMEZONE"),
            (({**entry, "input": ""},), "E_INPUT_MISSING"),
        ]
        for entries, code in cases:
            self.configure(*entries)
            refused = invoke("serve", "serve.yaml", "--state", self.state, cwd=self.home)
            self.assertEqual((2, code), (refused.returncode, report(refused)["code"]))
        self.assertFalse((self.state / "state.db").exists())

    def test_the_schedule_prefix_is_not_a_manual_key(self):
        self.script(perform=[DONE])
        refused = self.start("--key", "schedule:1000")
        self.assertEqual((2, "E_USAGE"), (refused.returncode, report(refused)["code"]))


class QueueTest(ServeScenario):
    def lanes(self, **connections):
        self.register(action("fake.slow", self.home, connection="slow"),
                      action("fake.fast", self.home, connection="fast"))
        self.script("fake.slow", perform=[{**DONE, "sleep": 2}])
        self.script("fake.fast", perform=[DONE])
        self.configure(self.schedule("slow-one", [step("send", "fake.slow")]),
                       self.schedule("slow-two", [step("send", "fake.slow")]),
                       self.schedule("quick", [step("send", "fake.fast")]), **connections)

    def test_a_slow_connection_does_not_hold_back_another(self):
        self.lanes()
        process = self.serve("--workers", "3")
        self.wait_for(lambda: len(self.lines("spans.log")) >= 16)
        self.stop(process)
        self.assertEqual(1, self.peak("fake.slow"))
        slow_begins = [line for line in self.lines("spans.log")
                       if line.startswith("begin fake.slow")]
        fast_ends = [line for line in self.lines("spans.log")
                     if line.startswith("end fake.fast")]
        self.assertGreater(len(fast_ends), len(slow_begins))

    def test_a_declared_connection_limit_is_honoured(self):
        self.lanes(slow=2)
        process = self.serve("--workers", "3")
        self.wait_for(lambda: self.peak("fake.slow") == 2)
        self.stop(process)
        self.assertEqual(2, self.peak("fake.slow"))


    def test_repeated_timeouts_do_not_stop_the_other_connection(self):
        self.lanes()
        self.script("fake.slow", perform=[{"sleep": 60}], lookup=[ABSENT])
        limits = {"timeout_seconds": 1, "max_attempts": 1}
        self.configure(*[self.schedule(f"slow-{n}", [step("send", "fake.slow", **limits)])
                         for n in range(3)],
                       self.schedule("quick", [step("send", "fake.fast")]))
        process = self.serve("--workers", "2")
        self.wait_for(lambda: len(self.lines("calls.log")) >= 12, seconds=90)
        self.stop(process)
        left = [pid for pid in self.lines("pids.log") if Path(f"/proc/{pid}").exists()]
        self.assertEqual([], left)
        finished = sqlite3.connect(self.state / "state.db")
        ended = dict(finished.execute(
            "SELECT workflow_id = 'quick', count(*) FROM runs "
            "WHERE status IN ('succeeded', 'failed') GROUP BY 1").fetchall())
        finished.close()
        self.assertGreaterEqual(ended.get(1, 0), 3)
        self.assertGreaterEqual(ended.get(0, 0), 2)


class PickUpTest(ServeScenario):
    def waiting_run(self):
        remote = action("fake.send", self.home, mode="async", poll_seconds=1)
        self.register(remote)
        self.script(perform=[ACCEPTED], poll=[PENDING, DONE])
        body = self.finish(self.start("--wait-seconds", "0"), "waiting")
        return body["run_id"]

    def serve_manual(self):
        self.configure({"workflow": "workflow.yaml", "actions": "actions.yaml",
                        "input": "input.json"})
        return self.serve()

    def test_a_waiting_run_is_picked_up_when_it_is_due(self):
        run_id = self.waiting_run()
        process = self.serve_manual()
        self.wait_for(lambda: self.has_status(run_id, "succeeded"))
        self.stop(process)
        self.assertEqual(["perform", "poll", "poll"], self.operations())

    def test_a_result_committed_just_before_a_crash_is_published(self):
        self.script(perform=[DONE])
        run_id = self.finish(self.start(), "succeeded")["run_id"]
        connection = sqlite3.connect(self.state / "state.db")
        connection.execute("UPDATE runs SET status = 'running', wake_ms = 0")
        connection.commit()
        connection.close()
        process = self.serve_manual()
        self.wait_for(lambda: self.has_status(run_id, "succeeded"))
        self.stop(process)
        self.assertEqual(["perform"], self.operations())

    def test_an_old_run_keeps_its_definition_while_a_new_one_is_served(self):
        run_id = self.waiting_run()
        self.define(step("send"), step("again", needs=["send"]))
        process = self.serve_manual()
        self.wait_for(lambda: self.has_status(run_id, "succeeded"))
        self.stop(process)
        body = self.inspect(run_id)
        self.assertEqual((1, ["send"]), (body["revision"], [s["id"] for s in body["steps"]]))

    def test_a_cancelled_run_is_stopped_while_the_scheduler_runs(self):
        self.script(perform=[{"sleep": 30}], lookup=[ABSENT])
        self.configure(self.schedule("sample", [step("send")]))
        process = self.serve()
        self.wait_for(lambda: self.lines("calls.log"))
        run_id = self.lines("calls.log")[0].split()[1].split(".")[0]
        self.assertEqual(0, invoke("cancel", run_id, "--state", self.state).returncode)
        self.wait_for(lambda: self.has_status(run_id, "cancelled"))
        self.stop(process)

    def test_a_throttled_action_is_retried_after_its_delay(self):
        self.script(perform=[THROTTLED, EFFECT])
        run_id = self.finish(self.start("--wait-seconds", "0"), "waiting")["run_id"]
        process = self.serve_manual()
        self.wait_for(lambda: self.has_status(run_id, "succeeded"))
        self.stop(process)
        self.assertEqual(["perform", "perform"], self.operations())


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
