"""A registered tool that plays an external system from a script. Usage: fake_tool.py HOME"""

import json
import os
from pathlib import Path
import signal
import sys
import time


def next_behaviour(home, action, operation):
    script = json.loads((home / "script.json").read_text())
    listed = script.get(action, {}).get(operation, [])
    if not listed:
        return {"reply": {"status": "absent"}}
    counter = home / f"{action}.{operation}.count"
    used = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(used + 1))
    return listed[min(used, len(listed) - 1)]


def note(home, name, line):
    with (home / name).open("a") as log:
        log.write(line + "\n")


def flood(size):
    block = b"x" * 65536
    for _ in range(size // len(block)):
        os.write(2, block)


def act(home, request, behaviour):
    if behaviour.get("ignore_term"):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if behaviour.get("effect"):
        note(home, "effects.log", request["request_key"])
    if behaviour.get("kill_engine"):
        os.kill(os.getppid(), signal.SIGKILL)
    if behaviour.get("flood"):
        flood(behaviour["flood"])
    note(home, "spans.log", f"begin {request['action']} {time.monotonic()}")
    time.sleep(behaviour.get("sleep", 0))
    note(home, "spans.log", f"end {request['action']} {time.monotonic()}")
    note(home, "finished.log", request["operation"])


def recorded(home, request):
    record = home / "effects.log"
    seen = record.exists() and request["request_key"] in record.read_text().splitlines()
    if seen:
        return {"reply": {"status": "succeeded", "output": {"result": "done"}}}
    return {"reply": {"status": "absent"}}


def main():
    home = Path(sys.argv[1])
    request = json.load(sys.stdin)
    operation = request["operation"]
    note(home, "calls.log", f"{operation} {request['request_key']} {request['attempt']}")
    note(home, "pids.log", str(os.getpid()))
    note(home, "environment.log", ",".join(sorted(os.environ)))
    behaviour = next_behaviour(home, request["action"], operation)
    act(home, request, behaviour)
    if behaviour.get("from_record"):
        behaviour = recorded(home, request)
    if "raw" in behaviour:
        sys.stdout.write(behaviour["raw"])
        return
    if "reply" in behaviour:
        sys.stdout.write(json.dumps({"protocol": 1, **behaviour["reply"]}))
    sys.exit(behaviour.get("exit", 0))


if __name__ == "__main__":
    main()
