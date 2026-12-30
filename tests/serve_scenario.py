"""A scenario with a scheduler: workflows on a timer, the service file and its history."""

import signal
import subprocess
import time

from engine import BINARY, invoke, report
from scenario import Scenario


class ServeScenario(Scenario):
    def schedule(self, name, steps, **trigger):
        trigger = trigger or {"type": "interval", "every_seconds": 1}
        self.write(f"{name}.yaml", {"version": 1, "id": name, "trigger": trigger,
                                    "steps": steps})
        return {"workflow": f"{name}.yaml", "actions": "actions.yaml", "input": "input.json"}

    def configure(self, *entries, **connections):
        service = {"version": 1, "workflows": list(entries)}
        if connections:
            service["connections"] = connections
        self.write("serve.yaml", service)

    def serve(self, *extra):
        arguments = [BINARY, "serve", "serve.yaml", "--state", str(self.state), *extra]
        process = subprocess.Popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, env={}, cwd=self.home)
        self.addCleanup(self.reap, process)
        return process

    def stop(self, process):
        process.send_signal(signal.SIGTERM)
        output, errors = process.communicate(timeout=60)
        self.assertEqual(0, process.returncode, output + errors)
        return report(subprocess.CompletedProcess([], 0, output, errors))

    def history(self):
        if not (self.state / "state.db").exists():
            return {"triggers": [], "occurrences": []}
        result = invoke("schedule", "--state", self.state, cwd=self.home)
        if result.returncode != 0:
            return {"triggers": [], "occurrences": []}
        return report(result)

    def occurrences(self, disposition):
        return [entry for entry in self.history()["occurrences"]
                if entry["disposition"] == disposition]

    def wait_for(self, condition, seconds=40):
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, self.history())
            time.sleep(0.1)

    def has_status(self, run_id, status):
        body = self.inspect(run_id)
        self.assertIn("status", body)
        return body["status"] == status

    def peak(self, action):
        events = sorted((float(at), edge) for edge, name, at in
                        (line.split() for line in self.lines("spans.log")) if name == action)
        running, highest = 0, 0
        for _, edge in events:
            running += 1 if edge == "begin" else -1
            highest = max(highest, running)
        return highest
