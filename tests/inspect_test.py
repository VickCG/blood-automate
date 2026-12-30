"""What an operator sees about one run. Usage: inspect_test.py BINARY"""

import sys
import unittest

from engine import invoke, report
from scenario import DONE, Scenario, action, step

SECRET = "customer-value-7391"


class InspectTest(Scenario):
    def look(self, run_id, *options):
        result = invoke("inspect", run_id, "--state", self.state, *options, cwd=self.home)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return result.stdout

    def echoed_run(self):
        self.define(step("send", "local.record"))
        self.write("input.json", {"value": SECRET})
        return self.finish(self.start(), "succeeded")["run_id"]

    def test_values_stay_hidden_unless_they_are_asked_for(self):
        run_id = self.echoed_run()
        for options in ((), ("--text",)):
            self.assertNotIn(SECRET, self.look(run_id, *options))
            self.assertIn(SECRET, self.look(run_id, "--values", *options))
        body = report(invoke("inspect", run_id, "--state", self.state, cwd=self.home))
        self.assertEqual((False, {"result": "[redacted]"}),
                         (body["values_shown"], body["steps"][0]["output"]))

    def test_a_finished_run_offers_nothing_more(self):
        run_id = self.echoed_run()
        body = self.inspect(run_id)
        self.assertEqual(([], "", "", 0), (body["next_actions"], body["current_step"],
                                           body["hold_reason"], body["next_wake_ms"]))
        self.assertEqual(body["updated_ms"] - body["created_ms"], body["elapsed_ms"])
        self.assertIn("you can    nothing", self.look(run_id, "--text"))

    def test_a_held_run_says_why_and_what_is_allowed(self):
        self.register(action("fake.send", self.home, lookup=None))
        self.script(perform=[{"raw": "not a reply"}])
        run_id = self.finish(self.start(), "needs_attention", 3)["run_id"]
        body = self.inspect(run_id)
        held = self.steps(body)["send"]
        self.assertEqual(("send", held["code"]), (body["current_step"], body["hold_reason"]))
        self.assertTrue(held["code"])
        self.assertEqual(["resume", "cancel"], body["next_actions"])
        kinds = [event["kind"] for event in body["events"]]
        self.assertEqual(("run_created", "run_needs_attention"), (kinds[0], kinds[-1]))
        text = self.look(run_id, "--text")
        for expected in (f"hold       {held['code']}", "you can    resume, cancel",
                         "TIMELINE\n+0.000s  run_created", "needs_attention"):
            self.assertIn(expected, text)

    def test_a_waiting_run_shows_its_next_wake(self):
        self.register(action("fake.send", self.home, mode="async", poll_seconds=3600))
        self.script(perform=[{"reply": {"status": "accepted", "handle": "job-1"}}])
        run_id = self.finish(self.start("--wait-seconds", "0"), "waiting")["run_id"]
        body = self.inspect(run_id)
        self.assertGreater(body["next_wake_ms"], body["updated_ms"])
        self.assertIn("next wake  in 3", self.look(run_id, "--text"))
        self.assertNotIn("job-1", self.look(run_id, "--values"))

    def test_options_are_switches(self):
        self.script(perform=[DONE])
        run_id = self.finish(self.start(), "succeeded")["run_id"]
        refused = invoke("inspect", run_id, "--state", self.state, "--values", "--values")
        self.assertEqual((2, "E_USAGE"), (refused.returncode, report(refused)["code"]))


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
