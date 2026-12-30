"""Measure child supervision limits with synthetic children and write JSON to stdout.

Usage: run_probe.py PROBE_BINARY
Needs Linux. It starts only processes of its own and stops every one of them.
"""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

PROBE = Path(sys.argv[1]).resolve()
PYTHON = sys.executable
FLOOD = ("import sys\n"
         "block = b'x' * 65536\n"
         "for _ in range({blocks}): sys.{stream}.buffer.write(block)\n"
         "print('done', flush=True)\n")
FAMILY = ("import subprocess, sys, time\n"
          "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
          "print(child.pid, flush=True)\n"
          "time.sleep(60)\n")
STUBBORN = ("import signal, time\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "time.sleep(60)\n")


def supervise(limit_ms, script):
    started = time.monotonic()
    result = subprocess.run([str(PROBE), str(limit_ms), PYTHON, "-c", script],
                            capture_output=True, text=True, timeout=120)
    lines = result.stdout.splitlines()
    return lines, round(time.monotonic() - started, 2), result.returncode


def is_alive(pid):
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except FileNotFoundError:
        return False
    return "State:\tZ" not in status


def check_flood(stream):
    lines, seconds, code = supervise(60000, FLOOD.format(blocks=4800, stream=stream))
    return {"stream": stream, "written_bytes": 4800 * 65536, "lines": lines[1:],
            "seconds": seconds, "exit": code}


def check_group_kill():
    probe = subprocess.Popen([str(PROBE), "500", PYTHON, "-c", FAMILY],
                             stdout=subprocess.PIPE, text=True)
    child = int(probe.stdout.readline().split("=")[1])
    rest = probe.stdout.read()
    probe.wait(timeout=60)
    time.sleep(0.3)
    return {"report": rest.splitlines()[0], "leader_alive_after": is_alive(child)}


def group_members(leader):
    members = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if int(fields[2]) == leader and fields[0] != "Z":
            members.append(int(entry.name))
    return members


def check_grandchild():
    probe = subprocess.Popen([str(PROBE), "1500", PYTHON, "-c", FAMILY],
                             stdout=subprocess.PIPE, text=True)
    child = int(probe.stdout.readline().split("=")[1])
    time.sleep(0.8)
    before = len(group_members(child))
    probe.communicate(timeout=60)
    time.sleep(0.3)
    return {"group_members_during": before, "group_members_after": len(group_members(child))}


def check_stubborn():
    lines, seconds, code = supervise(500, STUBBORN)
    return {"lines": lines[1:], "seconds": seconds, "exit": code}


def check_parent_killed():
    probe = subprocess.Popen([str(PROBE), "60000", PYTHON, "-c", STUBBORN],
                             stdout=subprocess.PIPE, text=True)
    child = int(probe.stdout.readline().split("=")[1])
    time.sleep(0.5)
    probe.send_signal(signal.SIGKILL)
    probe.wait()
    time.sleep(0.5)
    survived = is_alive(child)
    if survived:
        os.killpg(child, signal.SIGKILL)
    return {"child_survives_parent_sigkill": survived}


def main():
    print(json.dumps({
        "flood_stderr": check_flood("stderr"),
        "flood_stdout": check_flood("stdout"),
        "timeout_group_kill": check_group_kill(),
        "grandchild": check_grandchild(),
        "ignores_first_signal": check_stubborn(),
        "parent_killed": check_parent_killed(),
    }, indent=1))


if __name__ == "__main__":
    main()
