"""The delivery adapter against an installed engine. Usage: delivery_real_test.py BINARY ENGINE"""

import hashlib
import json
from pathlib import Path
import signal
import sys
import unittest

from delivery_scenario import DeliveryScenario

ENGINE = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
HEADER = "store_code,country,store_name,address,lat,lng\n"
PLAN = {"version": 1, "rules_version": "example-1", "format": "csv",
        "columns": {"sourceRecordId": "store_code", "countryCode": "country",
                    "name": "store_name", "address": "address", "latitude": "lat",
                    "longitude": "lng"}}
WRAPPER = """import os, pathlib, signal, subprocess, sys, time
engine, flag = {engine!r}, pathlib.Path({flag!r})
mode = flag.read_text() if flag.exists() and sys.argv[1] == "bundle" else ""
if mode:
    flag.unlink()
process = subprocess.Popen([engine, *sys.argv[1:]])
if mode == "midway":
    part = pathlib.Path("delivery/candidates/part-000001.jsonl")
    while process.poll() is None and not part.exists():
        time.sleep(0.001)
    process.kill()
status = process.wait()
if mode:
    os.kill(os.getppid(), signal.SIGKILL)
    sys.exit(1)
sys.exit(status)
"""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def rows(count, start=1, country="VN"):
    return "".join(f"E{index:06d},{country},Example Shop {index},{index} Example Road,,\n"
                   for index in range(start, start + count))


def baseline(count):
    entries = ({"ref": f"previous-{index}", "candidate": {
        "sourceRecordId": f"E{index:06d}", "countryCode": "VN", "name": f"Example Shop {index}",
        "address": f"{index} Example Road"}} for index in range(1, count + 1))
    return "".join(json.dumps(entry) + "\n" for entry in entries)


class RealDeliveryTest(DeliveryScenario):
    def setUp(self):
        super().setUp()
        self.assertTrue(ENGINE and ENGINE.is_file(), "pass the engine executable to this test")
        self.flag = self.home / "interrupt"
        wrapper = f"#!{sys.executable}\n" + WRAPPER.format(engine=str(ENGINE),
                                                            flag=str(self.flag))
        self.program.write_text(wrapper)
        self.register_engine(self.program)

    def add_input(self, name, text):
        (self.attempt / "input").mkdir(exist_ok=True)
        data = text.encode()
        (self.attempt / "input" / name).write_bytes(data)
        return {"path": f"input/{name}", "sha256": sha256(data)}

    def prepare(self, source, previous=None, **changes):
        job = {"version": 1, "mode": "ingestion", "run_id": "example-run",
               "attempt_id": "attempt-01", "sequence": 1, "workspace_id": "example",
               "source_id": "example-source", "snapshot_id": "example-snapshot",
               "directory": ".", "plan": self.add_input("plan.json", json.dumps(PLAN)),
               "input": self.add_input("stores.csv", HEADER + source),
               "evidence_prefix": "example", "coverage": "complete", "allow_empty": False,
               "baseline": None, "decisions": None,
               "thresholds": {"max_decline_percent": 20, "max_reject_percent": 100,
                              "min_gps_percent": None}}
        if previous is not None:
            job["mode"] = "comparison"
            job["baseline"] = {"id": "previous", **self.add_input("previous.jsonl", previous)}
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
