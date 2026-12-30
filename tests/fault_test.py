"""Kill and disk-full injection at every commit of one run. Needs strace. Usage: fault_test.py BINARY"""

import shutil
import signal
import sqlite3
import subprocess
import sys
import unittest

from engine import BINARY, report
from scenario import EFFECT, Scenario

MAX_CALLS = 200


class FaultTest(Scenario):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(shutil.which("strace"), "strace is required for fault injection")

    def clear(self):
        shutil.rmtree(self.state, ignore_errors=True)
        for name in ("calls.log", "effects.log", "finished.log", "pids.log"):
            (self.home / name).unlink(missing_ok=True)
        self.script(perform=[EFFECT], lookup=[{"from_record": True}])

    def inject(self, rule):
        command = ["strace", "-o", self.home / "trace.log", "-e", f"inject={rule}", BINARY,
                   *self.run_arguments("--key", "k", "--lease-seconds", "1")]
        return subprocess.run([str(part) for part in command], capture_output=True, text=True,
                              env={}, cwd=self.home, timeout=90)

    def injected(self, result):
        trace = (self.home / "trace.log").read_text()
        return result.returncode == -signal.SIGKILL or "(INJECTED)" in trace

    def converge(self, label):
        body = self.finish(self.start("--key", "k"), "succeeded")
        self.assertEqual(1, len(self.lines("effects.log")), label)
        connection = sqlite3.connect(self.state / "state.db")
        self.assertEqual("ok", connection.execute("PRAGMA integrity_check").fetchone()[0], label)
        self.assertEqual(1, connection.execute("SELECT count(*) FROM runs").fetchone()[0], label)
        connection.close()
        return body

    def sweep(self, rule):
        for call in range(1, MAX_CALLS):
            self.clear()
            result = self.inject(rule.format(call))
            if not self.injected(result):
                return call - 1
            label = f"{rule.format(call)}: exit {result.returncode} {result.stdout}{result.stderr}"
            if result.returncode not in (0, -signal.SIGKILL):
                self.assertIn(report(result)["code"][:7], ("E_STATE", "E_SYSTE"), label)
            self.converge(label)
        self.fail("the run never completed without an injected fault")

    def test_survives_a_kill_at_every_sync_call(self):
        total = 0
        for name in ("fsync", "fdatasync"):
            total += self.sweep(name + ":signal=SIGKILL:when={}")
        self.assertGreater(total, 3, "injection did not reach the commits")
        print(f"\nkilled at {total} sync calls", file=sys.stderr)

    def test_survives_a_disk_that_fills_at_any_write(self):
        total = self.sweep("pwrite64:error=ENOSPC:when={}+")
        self.assertGreater(total, 3, "injection did not reach the database writes")
        print(f"\nfilled the disk at {total} writes", file=sys.stderr)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
