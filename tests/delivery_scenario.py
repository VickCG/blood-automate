"""A registered delivery engine, one job registration and the quality branch workflow."""

import hashlib
import json
from pathlib import Path
import sys

from scenario import Scenario

FAKE_ETL = Path(__file__).resolve().with_name("fake_etl.py")
JOB = {"version": 1, "run_id": "run-1", "attempt_id": "attempt-01", "directory": "."}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class DeliveryScenario(Scenario):
    def setUp(self):
        super().setUp()
        self.attempt = self.home / "attempts" / "one"
        self.attempt.mkdir(parents=True)
        self.jobs = self.home / "jobs"
        self.jobs.mkdir()
        self.program = self.home / "engine"
        self.program.write_text(f"#!{sys.executable}\n" + FAKE_ETL.read_text())
        self.program.chmod(0o755)
        self.register_job(JOB)
        self.register_engine(self.program)
        self.define_quality_branch()
        self.write("input.json", {"value": "daily-1"})
        self.behave()

    def register_job(self, job, handle="daily-1"):
        data = json.dumps(job).encode()
        (self.attempt / "job.json").write_bytes(data)
        self.write(f"jobs/{handle}.json", {"version": 1, "directory": str(self.attempt),
                                           "job_sha256": sha256(data)})

    def register_engine(self, program, digest=None):
        self.register({"name": "blood_etl.bundle", "connector": "blood_etl",
                       "program": str(program), "jobs_directory": str(self.jobs),
                       "program_sha256": digest or sha256(Path(program).read_bytes())})

    def define_quality_branch(self, **options):
        branch = {"action": "local.record", "needs": ["process"],
                  "input": {"result": {"from": "process", "field": "manifest_handle"}}}
        when = {"step": "process", "field": "quality_status"}
        self.define({"id": "process", "action": "blood_etl.bundle",
                     "input": {"job": {"from": "run", "field": "value"}}, **options},
                    {"id": "eligible", "when": {**when, "equals": "pass"}, **branch},
                    {"id": "held", "when": {**when, "equals": "hold"}, **branch})

    def behave(self, **commands):
        (self.attempt / "behaviour.json").write_text(json.dumps(commands))
        for counter in self.attempt.glob("*.count"):
            counter.unlink()

    def commands(self):
        path = self.attempt / "calls.log"
        return path.read_text().split() if path.exists() else []

    def publications(self):
        path = self.attempt / "publications.log"
        return len(path.read_text().split()) if path.exists() else 0
