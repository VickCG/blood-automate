"""A customer import and an unrelated export through registered actions. Usage: BINARY"""

import json
import re
import signal
import sys
import unittest

from delivery_scenario import DeliveryScenario, sha256
from engine import ROOT, invoke, report
from scenario import Scenario

FAKE_CUSTOMER = ROOT / "tests" / "fake_customer.py"


class CustomerScenario(DeliveryScenario):
    def engine_program(self):
        return self.program

    def setUp(self):
        super().setUp()
        self.program = self.engine_program()
        registry = (ROOT / "examples/customer_import/actions.yaml").read_text()
        arguments = json.dumps([str(FAKE_CUSTOMER), str(self.home)])
        registry = registry.replace("program: /opt/customer/actions",
                                    f"program: {sys.executable}\n    arguments: {arguments}")
        registry = registry.replace("/opt/blood-etl/blood-etl", str(self.program))
        registry = registry.replace("0" * 64, sha256(self.program.read_bytes()))
        registry = registry.replace("/var/lib/automation/jobs", str(self.jobs))
        registry = registry.replace("poll_seconds: 60", "poll_seconds: 1")
        (self.home / "actions.yaml").write_text(registry)
        workflow = ROOT / "examples/customer_import/workflow.yaml"
        (self.home / "workflow.yaml").write_text(workflow.read_text())
        self.write("customer.json", {
            "allowed": True, "crawls": {}, "crawl_polls": 1, "crawl_outcome": "complete",
            "prepared": {}, "deliveries": {}, "reviews": {}, "decisions": {}, "receipts": {},
            "publications": [], "notices": {}, "notice_failures": 0, "revision": 3,
            "next_quality": "pass", "lose_reply_of": "", "unresolved": "", "calls": [],
            "crash_before_commit": "", "commits": 0, "canonical": {}, "sources": {},
            "verifies_parts": False, "engine": str(self.program)})
        self.period("p1")

    def period(self, name):
        self.write("input.json", {"source": "example-source", "period": name,
                                  "expected_revision": self.customer()["revision"]})

    def customer(self):
        return json.loads((self.home / "customer.json").read_text())

    def change(self, **members):
        self.write("customer.json", {**self.customer(), **members})

    def called(self, name):
        return [call for call in self.customer()["calls"] if call.startswith(name + " ")]

    def published(self):
        return [entry["period"] for entry in self.customer()["publications"]]

    def status_of(self, body, *names):
        steps = self.steps(body)
        return [steps[name]["status"] for name in names]

    def held_period(self, name="p1"):
        self.change(next_quality="hold")
        self.period(name)
        body = self.finish(self.start("--key", name, "--wait-seconds", "5"), "waiting")
        self.assertEqual(["waiting"], self.status_of(body, "review_held"))
        return body["run_id"]


class ImportTest(CustomerScenario):
    def test_a_good_period_creates_one_receipt(self):
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(["succeeded", "skipped", "skipped", "succeeded"], self.status_of(
            body, "import_passed", "review_held", "import_approved", "notify"))
        self.assertEqual(["p1"], self.published())
        self.assertEqual((1, 1), (len(self.customer()["receipts"]),
                                  len(self.customer()["notices"])))
        self.assertEqual({}, self.customer()["reviews"])

    def test_a_held_period_publishes_nothing_until_it_is_approved(self):
        run_id = self.held_period()
        self.assertEqual(([], 1, 3), (self.published(), len(self.customer()["reviews"]),
                                      self.customer()["revision"]))
        self.assertEqual([], self.called("customer.import"))
        self.finish(self.resume(run_id, "--wait-seconds", "0"), "waiting")
        self.change(decisions={"p1": "approved"})
        body = self.finish(self.resume(run_id), "succeeded")
        self.assertEqual(["skipped", "succeeded", "succeeded"], self.status_of(
            body, "import_passed", "import_approved", "notify_approved"))
        self.assertEqual((["p1"], 1), (self.published(), len(self.customer()["reviews"])))

    def test_denial_and_expiry_keep_the_previous_baseline(self):
        for name, decision in (("p1", "denied"), ("p2", "expired")):
            run_id = self.held_period(name)
            self.change(decisions={**self.customer()["decisions"], name: decision})
            body = self.finish(self.resume(run_id), "stopped", 1)
            self.assertEqual(f"E_REVIEW_{decision.upper()}",
                             self.steps(body)["review_held"]["code"])
        self.assertEqual(([], 3), (self.published(), self.customer()["revision"]))

    def test_an_approval_releases_only_its_own_period(self):
        first = self.held_period("p1")
        second = self.held_period("p2")
        self.change(decisions={"p1": "approved"})
        self.finish(self.resume(second, "--wait-seconds", "0"), "waiting")
        self.assertEqual([], self.published())
        self.finish(self.resume(first), "succeeded")
        self.assertEqual(["p1"], self.published())

    def test_a_newer_baseline_wins_and_asks_for_review(self):
        self.change(competing_publication=1)
        body = self.finish(self.start("--wait-seconds", "5"), "waiting")
        self.assertEqual("hold", self.steps(body)["import_passed"]["output"]["disposition"])
        self.assertEqual(["waiting", "skipped"], self.status_of(body, "review_refused", "notify"))
        self.assertEqual(([], 1), (self.published(), len(self.customer()["reviews"])))

    def test_expired_permission_and_revoked_approval_stop_the_import(self):
        self.change(expire_permission=True)
        body = self.finish(self.start("--key", "expired"), "stopped", 1)
        self.assertEqual("E_PERMISSION", self.steps(body)["import_passed"]["code"])
        self.change(allowed=True)
        run_id = self.held_period("p2")
        self.change(decisions={"p2": "approved"}, revoke_approval=True)
        body = self.finish(self.resume(run_id), "stopped", 1)
        self.assertEqual("E_APPROVAL_REVOKED", self.steps(body)["import_approved"]["code"])
        self.assertEqual([], self.published())

    def test_a_lost_import_response_is_answered_by_its_receipt(self):
        self.change(lose_reply_of="customer.import")
        crashed = self.start("--key", "daily", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        self.assertEqual(["p1"], self.published())
        body = self.finish(self.start("--key", "daily"), "succeeded")
        self.assertEqual(1, self.steps(body)["import_passed"]["attempt"])
        self.assertEqual(["p1"], self.published())
        self.assertEqual(["customer.import perform", "customer.import lookup"],
                         self.called("customer.import"))

    def test_an_unresolved_import_stops_safely(self):
        self.change(lose_reply_of="customer.import", unresolved="customer.import")
        self.start("--key", "daily", "--lease-seconds", "1")
        body = self.finish(self.start("--key", "daily"), "needs_attention", 3)
        self.assertEqual(["needs_attention", "pending"],
                         self.status_of(body, "import_passed", "notify"))
        self.assertEqual(["p1"], self.published())

    def test_a_failed_crawl_never_reaches_processing(self):
        for name, outcome, status in (("p1", "failed", "failed"), ("p2", "denied", "stopped")):
            self.change(crawl_outcome=outcome)
            self.period(name)
            body = self.finish(self.start("--key", name), status, 1)
            self.assertEqual(["skipped", "skipped"], self.status_of(body, "prepare", "process"))
        self.assertEqual([], self.called("customer.prepare_delivery"))

    def test_a_restart_polls_the_crawl_it_already_requested(self):
        self.change(crawl_polls=2)
        waiting = self.finish(self.start("--wait-seconds", "0"), "waiting")
        self.finish(self.resume(waiting["run_id"]), "succeeded")
        self.assertEqual(1, len(self.customer()["crawls"]))
        performs = [call for call in self.called("customer.crawl") if call.endswith("perform")]
        self.assertEqual(1, len(performs))

    def test_a_failed_notice_repeats_nothing_else(self):
        self.change(notice_failures=2)
        body = self.finish(self.start(), "succeeded")
        self.assertEqual(3, self.steps(body)["notify"]["attempt"])
        self.assertEqual((["p1"], 1, 1), (self.published(), len(self.called("customer.import")),
                                          len(self.customer()["crawls"])))

    def test_a_notice_whose_reply_was_lost_is_sent_once(self):
        self.change(lose_reply_of="customer.notify")
        crashed = self.start("--key", "daily", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        self.finish(self.start("--key", "daily"), "succeeded")
        self.assertEqual(1, len(self.customer()["notices"]))
        self.assertEqual(["customer.notify perform", "customer.notify lookup"],
                         self.called("customer.notify"))


class SecondCustomerTest(Scenario):
    def test_an_inventory_export_uses_the_same_engine(self):
        registry = (ROOT / "examples/inventory_export/actions.yaml").read_text()
        arguments = json.dumps([str(ROOT / "tests/fake_tool.py"), str(self.home)])
        registry = registry.replace("program: /opt/warehouse/actions",
                                    f"program: {sys.executable}\n    arguments: {arguments}")
        (self.home / "actions.yaml").write_text(registry)
        workflow = ROOT / "examples/inventory_export/workflow.yaml"
        (self.home / "workflow.yaml").write_text(workflow.read_text())
        self.write("input.json", {"site": "north"})

        def answers(name, **output):
            self.script(name, perform=[{"reply": {"status": "succeeded", "output": output}}])

        answers("warehouse.export", file="export-1")
        answers("warehouse.upload", receipt="r-1")
        answers("warehouse.alert", notice="n-1")
        for status, expected in (("complete", ["succeeded", "skipped"]),
                                 ("short", ["skipped", "succeeded"])):
            answers("warehouse.check_counts", status=status, missing=4)
            steps = self.steps(self.finish(self.start("--key", status), "succeeded"))
            self.assertEqual(expected, [steps["upload"]["status"], steps["alert"]["status"]])

    def test_the_engine_names_no_customer(self):
        specific = re.compile(r"crawl|customer|warehouse|inventory|listing", re.IGNORECASE)
        for layer in ("core", "runner", "storage"):
            for path in (ROOT / "src" / layer).glob("*.blood"):
                self.assertIsNone(specific.search(path.read_text()), path)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
