"""A disposable workspace with a registry, a workflow, a state directory and a fake system."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from engine import BINARY, invoke, report

FAKE_TOOL = Path(__file__).resolve().with_name("fake_tool.py")
DONE = {"reply": {"status": "succeeded", "output": {"result": "done"}}}
EFFECT = {**DONE, "effect": True}


def action(name, home, **options):
    entry = {"name": name, "connector": "tool", "program": sys.executable,
             "arguments": [str(FAKE_TOOL), str(home)], "lookup": True,
             "input": {"result": "any"}, "output": {"result": "any"}}
    entry.update(options)
    return {key: value for key, value in entry.items() if value is not None}


def step(name, kind="fake.send", needs=(), **options):
    entry = {"id": name, "action": kind, "input": {"result": {"from": "run", "field": "value"}}}
    if needs:
        entry["needs"] = list(needs)
    entry.update(options)
    return entry


class Scenario(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.home = Path(self.work.name).resolve()
        self.state = self.home / "state"
        self.register(action("fake.send", self.home))
        self.define(step("send"))
        self.write("input.json", {"value": "v1"})

    def write(self, name, value):
        (self.home / name).write_text(json.dumps(value, ensure_ascii=False))
        return self.home / name

    def register(self, *actions):
        self.write("actions.yaml", {"version": 1, "actions": list(actions)})

    def define(self, *steps):
        self.write("workflow.yaml", {"version": 1, "id": "sample",
                                     "trigger": {"type": "manual"}, "steps": list(steps)})

    def script(self, name="fake.send", **operations):
        path = self.home / "script.json"
        known = json.loads(path.read_text()) if path.exists() else {}
        known[name] = operations
        self.write("script.json", known)
        for counter in self.home.glob(f"{name}.*.count"):
            counter.unlink()

    def run_arguments(self, *extra):
        return ["run", self.home / "workflow.yaml", "--state", self.state, "--actions",
                self.home / "actions.yaml", "--input", self.home / "input.json", *extra]

    def start(self, *extra):
        return invoke(*self.run_arguments(*extra), cwd=self.home, timeout=90)

    def launch(self, *extra):
        process = subprocess.Popen([BINARY, *map(str, self.run_arguments(*extra))],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   env={}, cwd=self.home)
        self.addCleanup(self.reap, process)
        return process

    def reap(self, process):
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=30)

    def resume(self, run_id, *extra):
        return invoke("resume", run_id, "--state", self.state, "--actions",
                      self.home / "actions.yaml", *extra, cwd=self.home, timeout=90)

    def inspect(self, run_id):
        return report(invoke("inspect", run_id, "--state", self.state, "--values",
                             cwd=self.home))

    def lines(self, name):
        path = self.home / name
        return path.read_text().splitlines() if path.exists() else []

    def operations(self):
        return [line.split()[0] for line in self.lines("calls.log")]

    def finish(self, result, status, code=0):
        self.assertEqual(code, result.returncode, result.stdout + result.stderr)
        body = report(result)
        self.assertEqual(status, body["status"], body)
        return body

    def steps(self, body):
        return {entry["id"]: entry for entry in body["steps"]}
