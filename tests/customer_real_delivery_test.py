"""The whole customer path over a real engine. Usage: customer_real_delivery_test.py BINARY ENGINE

Set CUSTOMER_EVIDENCE to a file to collect one line per scenario. The application is simulated."""

import shutil
import signal
import sys
import unittest

from customer_real_scenario import ENGINE, FIRST_REVISION, RealCustomerScenario
from delivery_inputs import interruptible_engine
from delivery_scenario import sha256

FIRST_PART = "candidates/part-000001.jsonl"


def substitute(part, outside):
    data = part.read_bytes()
    part.write_bytes(data.replace(b"Example Shop 1", b"Example Shop 9", 1))


def remove(part, outside):
    part.unlink()


def escape(part, outside):
    shutil.copy(part, outside)
    part.unlink()
    part.symlink_to(outside)


class DeliveryPathTest(RealCustomerScenario):
    def test_v1_01_a_repeated_start_publishes_once(self):
        self.source("p1", rows=50)
        body = self.finish(self.run_period("p1"), "succeeded")
        again = self.finish(self.start_again("p1"), "succeeded")
        self.assertEqual(body["run_id"], again["run_id"])
        self.assertEqual((1, 1, FIRST_REVISION + 1, 1), self.effects())
        self.assertEqual(50, len(self.customer()["canonical"]))
        manifest = (self.delivery_of() / "manifest.json").read_bytes()
        self.assertEqual(sha256(manifest), self.digest_of(self.inspected(body["run_id"])))
        self.evidence("V1-01", body["run_id"])

    def test_v1_02_an_empty_or_blocked_period_closes_nothing(self):
        self.source("p1", rows=0)
        self.source("p2", rows=9, rejected=1, thresholds={"max_reject_percent": 0})
        for name in ("p1", "p2"):
            run_id = self.held_period(name)
            self.evidence(f"V1-02 {name}", run_id)
        self.assertEqual(["EMPTY_INPUT"], self.reasons_of("job-1"))
        self.assertEqual(["REJECT_RATE"], self.reasons_of("job-2"))
        self.assertEqual((0, 0, FIRST_REVISION, 0), self.effects())
        self.assertEqual(0, self.imports())

    def test_v1_03_an_approval_releases_only_its_own_delivery(self):
        for name in ("p1", "p2"):
            self.source(name, rows=0)
        first, second = self.held_period("p1"), self.held_period("p2")
        self.change(decisions={"p1": "approved"})
        self.finish(self.resume(second, "--wait-seconds", "0"), "waiting")
        self.finish(self.resume(first), "succeeded")
        other = self.ask("customer.import_approved", delivery="job-2",
                         digest=sha256((self.delivery_of("job-2") / "manifest.json").read_bytes()),
                         expected_revision=self.customer()["revision"],
                         authorization="authorization-1")
        self.assertEqual(("denied", "E_APPROVAL_REVOKED"), (other["status"], other["code"]))
        self.assertEqual(["p1"], self.published())
        self.assertEqual(1, self.customer()["commits"])
        self.evidence("V1-03", first)

    def test_v1_04_denied_expired_or_revoked_keeps_the_revision(self):
        for name, decision in (("p1", "denied"), ("p2", "expired"), ("p3", "approved")):
            self.source(name, rows=0)
            run_id = self.held_period(name)
            self.change(decisions={**self.customer()["decisions"], name: decision},
                        revoke_approval=decision == "approved")
            body = self.finish(self.resume(run_id), "stopped", 1)
            step = "import_approved" if decision == "approved" else "review_held"
            code = "E_APPROVAL_REVOKED" if decision == "approved" \
                else f"E_REVIEW_{decision.upper()}"
            self.assertEqual(code, self.steps(body)[step]["code"])
            self.evidence(f"V1-04 {decision}", run_id)
        self.assertEqual((0, 0, FIRST_REVISION, 0), self.effects())

    def test_v1_05_a_newer_revision_holds_the_import(self):
        self.source("p1", rows=20)
        self.change(competing_at_import=1)
        body = self.finish(self.run_period("p1", "--wait-seconds", "5"), "waiting")
        self.assertEqual("hold", self.steps(body)["import_passed"]["output"]["disposition"])
        self.assertEqual(["waiting", "skipped"], self.status_of(body, "review_refused", "notify"))
        self.assertEqual((1, 0, FIRST_REVISION + 1, 0), self.effects())
        self.assertEqual({}, self.customer()["canonical"])
        self.evidence("V1-05", body["run_id"])

    def test_v1_07_a_lost_reply_is_recovered_like_an_uninterrupted_run(self):
        for name in ("p1", "p2", "p3"):
            self.source(name, rows=30)
        control = self.finish(self.run_period("p1"), "succeeded")
        self.assertEqual((1, 1, FIRST_REVISION + 1, 1), self.effects())
        self.crash_at_import("lose_reply_of", "p2")
        self.assertEqual((2, 2, FIRST_REVISION + 2, 1), self.effects())
        recovered = self.finish(self.start_again("p2"), "succeeded")
        self.assertEqual((2, 2, FIRST_REVISION + 2, 2), self.effects())
        self.assertEqual((2, 1), (self.imports(), self.imports("lookup")))
        steps = self.steps(recovered)
        self.assertEqual(("receipt-2", 1), (steps["import_passed"]["output"]["receipt"],
                                            steps["import_passed"]["attempt"]))
        self.assertEqual("receipt-1",
                         self.steps(control)["import_passed"]["output"]["receipt"])
        self.evidence("V1-07 after commit", recovered["run_id"])

    def test_v1_07_a_crash_before_commit_is_retried_after_an_absent_lookup(self):
        self.source("p1", rows=30)
        self.crash_at_import("crash_before_commit")
        self.assertEqual((0, 0, FIRST_REVISION, 0), self.effects())
        body = self.finish(self.start_again("p1"), "succeeded")
        self.assertEqual((1, 1, FIRST_REVISION + 1, 1), self.effects())
        self.assertEqual(["customer.import perform", "customer.import lookup",
                          "customer.import perform"], self.called("customer.import"))
        self.evidence("V1-07 before commit", body["run_id"])

    def test_v1_08_an_unknown_outcome_writes_nothing_more(self):
        self.source("p1", rows=30)
        self.change(unresolved="customer.import")
        self.crash_at_import("lose_reply_of")
        paused = self.finish(self.start_again("p1"), "needs_attention", 3)
        self.assertEqual(["needs_attention", "pending"],
                         self.status_of(paused, "import_passed", "notify"))
        self.assertEqual((1, 1, FIRST_REVISION + 1, 0), self.effects())
        self.evidence("V1-08 paused", paused["run_id"])
        self.change(unresolved="")
        body = self.finish(self.resume(paused["run_id"]), "succeeded")
        self.assertEqual("receipt-1", self.steps(body)["import_passed"]["output"]["receipt"])
        self.assertEqual((1, 1, FIRST_REVISION + 1, 1), self.effects())
        self.assertEqual(1, self.imports())
        self.evidence("V1-08 reconciled", body["run_id"])

    def test_v1_09_a_failed_notice_repeats_only_the_notice(self):
        self.source("p1", rows=30)
        self.change(notice_failures=1)
        body = self.finish(self.run_period("p1"), "succeeded")
        self.assertEqual(2, self.steps(body)["notify"]["attempt"])
        self.assertEqual(1, self.steps(body)["process"]["attempt"])
        self.assertEqual((1, 1), (self.imports(), len(self.customer()["crawls"])))
        self.assertEqual(1, len(list((self.home / "attempts").glob("[0-9]*"))))
        self.assertEqual((1, 1, FIRST_REVISION + 1, 1), self.effects())
        self.evidence("V1-09", body["run_id"])


class RefusalTest(RealCustomerScenario):
    def refused_part(self, damage, code):
        self.source("p1", rows=30)
        self.crash_at_import("crash_before_commit")
        damage(self.delivery_of() / FIRST_PART, self.home / "outside.jsonl")
        body = self.finish(self.run_period("p1"), "failed", 1)
        self.assertEqual(code, self.steps(body)["import_passed"]["code"])
        self.assertEqual((0, 0, FIRST_REVISION, 0), self.effects())
        self.evidence(f"V1-06 {damage.__name__}", body["run_id"])

    def test_v1_06_a_substituted_part_is_refused(self):
        self.refused_part(substitute, "E_DELIVERY_DIGEST")

    def test_v1_06_a_missing_part_is_refused(self):
        self.refused_part(remove, "E_DELIVERY_PART")

    def test_v1_06_an_escaped_part_is_refused(self):
        self.refused_part(escape, "E_DELIVERY_PATH")

    def test_v1_10_an_interrupted_bundle_is_finished_before_any_import(self):
        wrapper = self.home / "engine-wrapper"
        flag = self.home / "interrupt"
        wrapper.write_text(interruptible_engine(ENGINE, flag))
        wrapper.chmod(0o755)
        self.register_program(wrapper)
        self.source("p1", rows=200_000)
        flag.write_text("midway")
        crashed = self.run_period("p1", "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)
        self.assertFalse((self.delivery_of() / "manifest.json").exists(),
                         "the engine finished before it was stopped")
        self.assertEqual((0, 0), (self.customer()["commits"], self.imports()))
        body = self.finish(self.start_again("p1"), "succeeded")
        process = self.steps(body)["process"]
        self.assertEqual((2, "attempt-01"), (process["attempt"], process["output"]["attempt_id"]))
        self.assertEqual((1, 1, FIRST_REVISION + 1, 1), self.effects())
        self.evidence("V1-10", body["run_id"])

    def test_v1_11_a_version_2_delivery_never_reaches_the_import(self):
        self.source("p1", rows=5, version=2)
        self.source("p2", rows=5, version=2, development=True)
        for name in ("p1", "p2"):
            body = self.finish(self.run_period(name), "failed", 1)
            self.assertEqual("E_UNSUPPORTED", self.steps(body)["process"]["code"])
            self.evidence(f"V1-11 {name}", body["run_id"])
        self.assertEqual(0, self.imports())
        manifest = (self.delivery_of("job-2") / "manifest.json").read_bytes()
        direct = self.ask("customer.import", delivery="job-2", digest=sha256(manifest),
                          expected_revision=FIRST_REVISION)
        self.assertEqual(("failed", "E_DELIVERY_CONTRACT"), (direct["status"], direct["code"]))
        self.assertEqual((0, 0, FIRST_REVISION, 0), self.effects())

    def test_a_request_key_is_bound_to_its_first_input(self):
        self.source("p1", rows=5)
        self.finish(self.run_period("p1"), "succeeded")
        digest = sha256((self.delivery_of() / "manifest.json").read_bytes())
        first = dict(delivery="job-1", digest=digest, expected_revision=FIRST_REVISION)
        answered = self.ask_as("direct.bound", "customer.import", first)
        recorded = self.effects()
        self.assertEqual(answered, self.ask_as("direct.bound", "customer.import", first))
        changed = self.ask_as("direct.bound", "customer.import",
                              dict(first, expected_revision=FIRST_REVISION + 1))
        self.assertEqual(("failed", "E_REQUEST_CONFLICT"),
                         (changed["status"], changed.get("code")), answered)
        self.assertEqual(recorded, self.effects())
        self.assertEqual((1, FIRST_REVISION + 1), (recorded[1], recorded[2]))

    def test_an_unregistered_engine_is_refused_before_processing(self):
        other = self.home / "other-engine"
        shutil.copy(ENGINE, other)
        with other.open("ab") as output:
            output.write(b"\n")
        self.register_program(other, sha256(ENGINE.read_bytes()))
        self.source("p1", rows=5)
        body = self.finish(self.run_period("p1"), "failed", 1)
        self.assertEqual("E_BINARY_DIGEST", self.steps(body)["process"]["code"])
        self.assertFalse(self.delivery_of().exists())

    def test_a_success_without_files_is_not_a_delivery(self):
        fake = self.home / "silent-engine"
        fake.write_text(f"#!{sys.executable}\n"
                        "import json, sys\n"
                        "state = 'absent' if sys.argv[1] == 'bundle-status' else 'published'\n"
                        "print(json.dumps({'state': state, 'run_id': 'delivery-1',"
                        " 'attempt_id': 'attempt-01', 'quality_status': 'pass',"
                        " 'counts': {'rejected': 0}, 'manifest_sha256': '0' * 64}))\n")
        fake.chmod(0o755)
        self.register_program(fake)
        self.source("p1", rows=5)
        body = self.finish(self.run_period("p1"), "failed", 1)
        self.assertEqual("E_DELIVERY_MANIFEST", self.steps(body)["process"]["code"])
        self.assertEqual((0, 0, FIRST_REVISION, 0), self.effects())


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
