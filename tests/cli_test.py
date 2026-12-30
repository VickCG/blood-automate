"""Black-box checks of command dispatch, stdout and exit codes. Usage: cli_test.py BINARY"""

import json
from pathlib import Path
import subprocess
import sys
import unittest

BINARY = str(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else "./blood-automate"


def invoke(*arguments):
    return subprocess.run([BINARY, *arguments], capture_output=True, text=True, env={}, timeout=30)


class CommandTest(unittest.TestCase):
    def test_reports_one_versioned_json_line(self):
        result = invoke("version")
        self.assertEqual((0, ""), (result.returncode, result.stderr))
        self.assertEqual(1, result.stdout.count("\n"))
        report = json.loads(result.stdout)
        self.assertEqual({"contract": 1, "name": "blood-automate", "version": "0.1.0-dev"}, report)

    def test_help_keeps_stdout_empty(self):
        result = invoke("help")
        self.assertEqual((0, ""), (result.returncode, result.stdout))
        self.assertIn("Usage: blood-automate", result.stderr)

    def test_refuses_unknown_arguments_before_doing_anything(self):
        for arguments in ((), ("",), ("Version",), ("version", "extra"), ("--version",),
                          ("help", "run"), ("x" * 100_000,)):
            with self.subTest(arguments=str(arguments)[:40]):
                result = invoke(*arguments)
                self.assertEqual((2, ""), (result.returncode, result.stdout))
                self.assertIn("E_USAGE", result.stderr)
                self.assertLess(len(result.stderr), 2048)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
