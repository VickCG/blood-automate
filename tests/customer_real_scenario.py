"""The customer workflow over an installed engine, with a synthetic application."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys

from customer_test import FAKE_CUSTOMER, CustomerScenario
from delivery_scenario import sha256
from engine import invoke, report

ENGINE = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None
FIRST_REVISION = 3


class RealCustomerScenario(CustomerScenario):
    def engine_program(self):
        self.assertTrue(ENGINE and ENGINE.is_file(), "pass the engine executable to this test")
        return ENGINE

    def setUp(self):
        super().setUp()
        self.change(verifies_parts=True, engine=str(ENGINE))

    def source(self, period, **shape):
        self.change(sources={**self.customer()["sources"], period: shape})

    def run_period(self, name, *extra):
        self.period(name)
        return self.start("--key", name, *extra)

    def start_again(self, name, *extra):
        """Repeat a start with the input already on disk, as a caller that retries does."""
        return self.start("--key", name, *extra)

    def crash_at_import(self, member, name="p1"):
        self.change(**{member: "customer.import"})
        crashed = self.run_period(name, "--lease-seconds", "1")
        self.assertEqual(-signal.SIGKILL, crashed.returncode, crashed.stdout + crashed.stderr)

    def effects(self):
        state = self.customer()
        return (state["commits"], len(state["publications"]), state["revision"],
                len(state["notices"]))

    def imports(self, operation="perform"):
        return self.customer()["calls"].count(f"customer.import {operation}")

    def delivery_of(self, handle="job-1"):
        return Path(self.customer()["deliveries"][handle]["directory"]) / "delivery"

    def reasons_of(self, handle):
        return json.loads((self.delivery_of(handle) / "quality.json").read_text())["reasons"]

    def ask(self, action, **inputs):
        """Send one request straight to the application, outside any workflow."""
        return self.ask_as(f"direct.{len(self.customer()['calls'])}", action, inputs)

    def ask_as(self, request_key, action, inputs):
        request = {"protocol": 1, "operation": "perform", "action": action,
                   "request_key": request_key, "handle": "", "attempt": 1, "input": inputs}
        answered = subprocess.run([sys.executable, str(FAKE_CUSTOMER), str(self.home)],
                                  input=json.dumps(request), capture_output=True, text=True,
                                  env={}, timeout=60, check=True)
        return json.loads(answered.stdout)

    def register_program(self, program, digest=None):
        path = self.home / "actions.yaml"
        content = path.read_text().replace(f"program: {ENGINE}\n", f"program: {program}\n")
        approved = digest or sha256(Path(program).read_bytes())
        path.write_text(content.replace(sha256(ENGINE.read_bytes()), approved))

    def inspected(self, run_id):
        return report(invoke("inspect", run_id, "--state", self.state, "--values",
                             cwd=self.home))

    def evidence(self, case, run_id):
        """Append what a reviewer needs. It never holds a row or a credential."""
        target = os.environ.get("CUSTOMER_EVIDENCE")
        if not target:
            return
        body = self.inspected(run_id)
        steps = {entry["id"]: [entry["status"], entry.get("attempt", 0)]
                 for entry in body["steps"]}
        state = self.customer()
        record = {"case": case, "run_id": run_id, "status": body["status"], "steps": steps,
                  "delivery_sha256": self.digest_of(body),
                  "initial_revision": FIRST_REVISION, "revision": state["revision"],
                  "receipts": [entry["receipt"] for entry in state["receipts"].values()],
                  "commits": state["commits"], "notices": len(state["notices"])}
        with open(target, "a") as output:
            output.write(json.dumps(record) + "\n")

    def digest_of(self, body):
        process = self.steps(body).get("process", {})
        return process.get("output", {}).get("manifest_sha256")
