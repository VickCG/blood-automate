"""Evidence collection, one authorized re-evaluation and one publication. Usage: BINARY"""

import json
import signal
import sys
import unittest

from engine import ROOT
from scenario import Scenario

FAKE_EVIDENCE = ROOT / "tests" / "fake_evidence.py"


class EvidenceTest(Scenario):
    def setUp(self):
        super().setUp()
        example = ROOT / "examples/evidence_review"
        arguments = json.dumps([str(FAKE_EVIDENCE), str(self.home)])
        registry = (example / "actions.yaml").read_text()
        registry = registry.replace("program: /opt/application/actions",
                                    f"program: {sys.executable}\n    arguments: {arguments}")
        for seconds in ("poll_seconds: 30", "poll_seconds: 60"):
            registry = registry.replace(seconds, "poll_seconds: 1")
        (self.home / "actions.yaml").write_text(registry)
        (self.home / "workflow.yaml").write_text((example / "workflow.yaml").read_text())
        self.write("input.json", {"source": "example-source", "period": "p1"})
        self.write("application.json", {
            "prepare_state": "unresolved", "decision": "approved", "readiness": "pass",
            "records": {}, "jobs": {}, "pages": [], "navigations": 0, "revision": 3,
            "publications": [], "notices": [], "calls": [], "kill_before": "",
            "kill_after": "", "import_disposition": "published"})

    def application(self):
        return json.loads((self.home / "application.json").read_text())

    def change(self, **members):
        self.write("application.json", {**self.application(), **members})

    def effects(self):
        state = self.application()
        return (state["navigations"], state["publications"], state["revision"],
                state["notices"])

    def status_of(self, body, *names):
        steps = self.steps(body)
        return [steps[name]["status"] for name in names]

    def complete(self, *extra):
        return self.finish(self.start("--key", "p1", "--wait-seconds", "10", *extra),
                           "succeeded")

    def published_once(self):
        return (1, ["delivery-p1-resolved"], 4, ["evidence.notify"])

    def test_one_start_publishes_once_and_repeats_nothing(self):
        first = self.complete()
        self.assertEqual(self.published_once(), self.effects())
        self.assertEqual(["succeeded", "skipped", "skipped"], self.status_of(
            first, "import_resolved", "keep_visible", "import_clear"))
        calls = len(self.application()["calls"])
        again = self.complete()
        self.assertEqual(first["run_id"], again["run_id"])
        self.assertEqual(calls, len(self.application()["calls"]))

    def test_a_clear_period_reads_no_page(self):
        self.change(prepare_state="clear")
        body = self.complete()
        self.assertEqual(["skipped", "skipped", "skipped", "succeeded"], self.status_of(
            body, "crawl", "decide", "reprocess", "import_clear"))
        self.assertEqual((0, ["delivery-p1"], 4, ["evidence.notify"]), self.effects())

    def test_a_held_period_without_open_pairs_stays_visible(self):
        self.change(prepare_state="clear", import_disposition="hold")
        body = self.complete()
        self.assertEqual(["succeeded", "succeeded", "skipped"], self.status_of(
            body, "import_clear", "keep_held", "notify_clear"))
        self.assertEqual((0, [], 3, ["evidence.escalate"]), self.effects())

    def test_a_persistent_conflict_stays_visible_after_one_pass(self):
        self.change(readiness="hold")
        body = self.complete()
        self.assertEqual(["succeeded", "skipped", "skipped"], self.status_of(
            body, "keep_visible", "import_resolved", "notify_resolved"))
        self.assertEqual((1, [], 3, ["evidence.escalate"]), self.effects())
        reprocessed = [call for call in self.application()["calls"]
                       if call == "evidence.reprocess perform"]
        self.assertEqual(1, len(reprocessed))

    def test_a_denied_review_publishes_and_announces_nothing(self):
        self.change(decision="denied")
        result = self.start("--key", "p1", "--wait-seconds", "10")
        body = self.finish(result, "stopped", 1)
        self.assertEqual("E_REVIEW_DENIED", self.steps(body)["decide"]["code"])
        self.assertEqual((1, [], 3, []), self.effects())

    def interrupted(self, member, call):
        self.change(**{member: call})
        crashed = self.start("--key", "p1", "--lease-seconds", "1", "--wait-seconds", "10")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        body = self.complete()
        self.assertEqual(self.published_once(), self.effects())
        return body

    def test_termination_before_the_batch_is_registered(self):
        self.interrupted("kill_before", "evidence.crawl perform")

    def test_termination_after_the_capture_is_stored(self):
        self.interrupted("kill_after", "evidence.crawl poll")

    def test_a_lost_acknowledgement_of_the_publication(self):
        self.interrupted("kill_after", "evidence.import perform")
        calls = [call for call in self.application()["calls"]
                 if call.startswith("evidence.import")]
        self.assertEqual(["evidence.import perform", "evidence.import lookup"], calls)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
