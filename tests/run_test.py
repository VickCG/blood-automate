"""Running, inspecting and keeping runs. Usage: run_test.py BINARY"""

import hashlib
import sqlite3
import subprocess
import sys
import unittest

from engine import BINARY, invoke, report
from scenario import DONE, EFFECT, Scenario, action, step


class RunTest(Scenario):
    def test_runs_one_action_and_keeps_the_result(self):
        self.script(perform=[EFFECT])
        body = self.finish(self.start("--key", "first"), "succeeded")
        self.assertEqual(True, body["created"])
        self.assertEqual({"result": "done"}, self.steps(body)["send"]["output"])
        kept = self.inspect(body["run_id"])
        self.assertEqual(("succeeded", 1), (kept["status"], self.steps(kept)["send"]["attempt"]))
        self.assertNotIn("created", kept)
        self.assertEqual([f"{body['run_id']}.send"], self.lines("effects.log"))
        self.assertEqual([""], [name for name in self.lines("environment.log")
                                if name not in ("", "LC_CTYPE")] or [""])

    def test_records_ordered_events(self):
        self.script(perform=[EFFECT])
        self.finish(self.start(), "succeeded")
        connection = sqlite3.connect(self.state / "state.db")
        events = connection.execute("SELECT sequence, kind FROM events ORDER BY sequence")
        self.assertEqual([(1, "run_created"), (2, "step_ready"), (3, "step_running"),
                          (4, "step_succeeded"), (5, "run_succeeded")], events.fetchall())
        effect = connection.execute("SELECT phase FROM effects").fetchone()
        connection.close()
        self.assertEqual(("succeeded",), effect)

    def test_a_changed_workflow_is_a_new_revision(self):
        self.script(perform=[DONE])
        first = self.finish(self.start(), "succeeded")
        self.define(step("send"), step("again", needs=["send"]))
        second = self.finish(self.start(), "succeeded")
        self.assertEqual((1, 2), (first["revision"], second["revision"]))
        self.assertEqual(1, len(self.inspect(first["run_id"])["steps"]))

    def test_the_same_key_returns_the_same_run(self):
        self.script(perform=[EFFECT])
        first = self.finish(self.start("--key", "daily"), "succeeded")
        again = self.finish(self.start("--key", "daily"), "succeeded")
        self.assertEqual((first["run_id"], False), (again["run_id"], again["created"]))
        self.assertEqual(1, len(self.lines("effects.log")))

    def test_the_same_key_with_other_input_is_refused(self):
        self.script(perform=[EFFECT])
        self.finish(self.start("--key", "daily"), "succeeded")
        self.write("input.json", {"value": "v2"})
        refused = self.start("--key", "daily")
        self.assertEqual((2, "E_KEY_CONFLICT"), (refused.returncode, report(refused)["code"]))
        self.assertEqual(1, len(self.lines("effects.log")))

    def test_commands_that_run_at_once_wait_for_the_state(self):
        self.define(step("send", "local.record"))
        run_id = self.finish(self.start(), "succeeded")["run_id"]
        for _ in range(5):
            started = [self.launch() for _ in range(4)]
            started += [self.watch(run_id) for _ in range(4)]
            for process in started:
                output, errors = process.communicate(timeout=60)
                self.assertEqual(0, process.returncode, output + errors)

    def watch(self, run_id):
        process = subprocess.Popen([BINARY, "inspect", run_id, "--state", str(self.state)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env={}, cwd=self.home)
        self.addCleanup(self.reap, process)
        return process

    def test_follows_branches_and_joins(self):
        check = action("fake.check", self.home, output={"result": {"type": "string",
                                                                   "values": ["pass", "hold"]}})
        self.register(check, action("fake.send", self.home))
        self.define(step("check", "fake.check"),
                    step("publish", needs=["check"],
                         when={"step": "check", "field": "result", "equals": "pass"}),
                    step("review", needs=["check"],
                         when={"step": "check", "field": "result", "equals": "hold"}),
                    step("after", needs=["review"]),
                    step("report", needs=["publish"]))
        self.script("fake.check", perform=[{"reply": {"status": "succeeded",
                                                      "output": {"result": "hold"}}}])
        self.script(perform=[DONE])
        steps = self.steps(self.finish(self.start(), "succeeded"))
        self.assertEqual(("skipped", "branch_not_taken"),
                         (steps["publish"]["status"], steps["publish"]["code"]))
        self.assertEqual(["succeeded", "succeeded"],
                         [steps["review"]["status"], steps["after"]["status"]])
        self.assertEqual("upstream_skipped", steps["report"]["code"])

    def test_a_value_outside_the_contract_is_not_a_result(self):
        check = action("fake.send", self.home, lookup=None,
                       output={"result": {"type": "string", "values": ["pass"]}})
        self.register(check)
        self.script(perform=[{"reply": {"status": "succeeded", "output": {"result": "maybe"}}}])
        body = self.finish(self.start(), "needs_attention", 3)
        self.assertEqual("E_RESULT_INVALID", self.steps(body)["send"]["code"])

    def test_a_failed_step_blocks_only_what_needs_it(self):
        self.register(action("fake.send", self.home), action("fake.break", self.home))
        self.define(step("broken", "fake.break"), step("sibling"),
                    step("child", needs=["broken", "sibling"]))
        self.script("fake.break", perform=[{"reply": {"status": "failed", "code": "E_BROKEN"}}])
        self.script(perform=[DONE])
        steps = self.steps(self.finish(self.start(), "failed", 1))
        self.assertEqual(("failed", "E_BROKEN"),
                         (steps["broken"]["status"], steps["broken"]["code"]))
        self.assertEqual("succeeded", steps["sibling"]["status"])
        self.assertEqual(("skipped", "upstream_failed"),
                         (steps["child"]["status"], steps["child"]["code"]))

    def test_refuses_bad_input_before_creating_state(self):
        for value, code in (({}, "E_INPUT_MISSING"), ({"value": "v", "extra": 1},
                                                       "E_INPUT_UNKNOWN")):
            self.write("input.json", value)
            refused = self.start()
            self.assertEqual((2, code), (refused.returncode, report(refused)["code"]))
            self.assertFalse(self.state.exists())

    def test_refuses_a_missing_state_or_run(self):
        absent = invoke("inspect", "nothing", "--state", self.state)
        self.assertEqual((2, "E_STATE_MISSING"), (absent.returncode, report(absent)["code"]))
        self.assertFalse(self.state.exists())
        self.script(perform=[DONE])
        self.finish(self.start(), "succeeded")
        unknown = invoke("inspect", "nothing", "--state", self.state)
        self.assertEqual((2, "E_RUN_UNKNOWN"), (unknown.returncode, report(unknown)["code"]))

    def test_prunes_only_finished_runs(self):
        self.register(action("fake.send", self.home, mode="async", poll_seconds=3600))
        self.script(perform=[{"reply": {"status": "accepted", "handle": "job-1"}}])
        waiting = self.finish(self.start("--key", "a", "--wait-seconds", "0"), "waiting")
        self.script(perform=[DONE])
        done = self.finish(self.start("--key", "b"), "succeeded")
        kept = report(invoke("prune", "--state", self.state))
        self.assertEqual(0, kept["pruned"])
        pruned = report(invoke("prune", "--state", self.state, "--keep-days", "0"))
        self.assertEqual(1, pruned["pruned"])
        self.assertEqual("waiting", self.inspect(waiting["run_id"])["status"])
        gone = invoke("inspect", done["run_id"], "--state", self.state)
        self.assertEqual("E_RUN_UNKNOWN", report(gone)["code"])


class StateTest(Scenario):
    def database(self):
        return self.state / "state.db"

    def change(self, statement):
        connection = sqlite3.connect(self.database())
        connection.execute(statement)
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.close()

    def refuse(self, code, status=2):
        before = hashlib.sha256(self.database().read_bytes()).hexdigest()
        result = self.start()
        self.assertEqual((status, code), (result.returncode, report(result)["code"]),
                         result.stderr)
        self.assertEqual(before, hashlib.sha256(self.database().read_bytes()).hexdigest())

    def test_refuses_newer_state_without_touching_it(self):
        self.script(perform=[DONE])
        self.finish(self.start(), "succeeded")
        self.change("PRAGMA user_version=99")
        self.refuse("E_STATE_VERSION")

    def test_refuses_a_database_it_does_not_own(self):
        self.state.mkdir()
        self.change("CREATE TABLE other (value TEXT)")
        self.refuse("E_STATE_UNKNOWN")

    def test_refuses_a_corrupted_file_without_resetting_it(self):
        self.state.mkdir()
        self.database().write_bytes(b"not a database" * 400)
        self.refuse("E_STATE_CORRUPT", 1)

    def test_refuses_a_damaged_page_without_resetting_it(self):
        self.script(perform=[DONE])
        for number in range(5):
            self.finish(self.start("--key", str(number)), "succeeded")
        self.change("PRAGMA user_version=1")
        data = bytearray(self.database().read_bytes())
        page = int.from_bytes(data[16:18], "big")
        data[page * 3:page * 4] = b"\xab" * page
        self.database().write_bytes(data)
        self.refuse("E_STATE_CORRUPT", 1)

    def test_reports_a_read_only_state(self):
        self.script(perform=[EFFECT])
        self.finish(self.start("--key", "a"), "succeeded")
        for path in (*self.state.iterdir(), self.state):
            path.chmod(0o500)
        self.addCleanup(self.state.chmod, 0o700)
        result = self.start("--key", "b")
        self.assertIn(report(result)["code"], ("E_STATE", "E_STATE_IO"), result.stderr)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual(1, len(self.lines("effects.log")))


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
