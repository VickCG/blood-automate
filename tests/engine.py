"""Run the built executable for integration tests. The binary path is the first argument."""

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BINARY = str(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else str(ROOT / "blood-automate")


def invoke(*arguments, cwd=None, timeout=60):
    return subprocess.run([BINARY, *map(str, arguments)], capture_output=True, text=True,
                          env={}, cwd=cwd, timeout=timeout)


def report(result):
    lines = result.stdout.splitlines()
    assert len(lines) == 1, f"expected one result line: {result.stdout!r} {result.stderr!r}"
    return json.loads(lines[0])
