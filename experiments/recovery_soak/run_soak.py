"""Kill the scheduler and its workers again and again, then count every effect.

Usage: run_soak.py BINARY [ROUNDS] [SEED]
"""

import collections
import json
import os
from pathlib import Path
import platform
import random
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

BINARY = str(Path(sys.argv[1]).resolve())
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 60
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else 1
TARGET = str(Path(__file__).resolve().with_name("target.py"))
EVENTS = ("kill_scheduler", "kill_worker", "stop", "approve", "withdraw",
          "bad_configuration", "second_scheduler")


def write(home, name, value):
    (home / name).write_text(json.dumps(value))


def step(name, action, needs=()):
    entry = {"id": name, "action": action,
             "input": {"result": {"from": "run", "field": "value"}}}
    return {**entry, "needs": list(needs)} if needs else entry


def workflows(home, is_scheduled):
    plans = {"daily": (2, [step("send", "soak.send")]),
             "approval": (3, [step("send", "soak.send"),
                              step("review", "soak.review", ["send"]),
                              step("notify", "soak.send", ["review"])])}
    for name, (every, steps) in plans.items():
        timer = {"type": "interval", "every_seconds": every}
        write(home, f"{name}.yaml", {"version": 1, "id": name, "steps": steps,
                                     "trigger": timer if is_scheduled else {"type": "manual"}})


def prepare(home):
    fields = {"input": {"result": "any"}, "output": {"result": "any"}, "lookup": True,
              "program": sys.executable, "arguments": [TARGET, str(home)],
              "connector": "tool"}
    write(home, "actions.yaml", {"version": 1, "actions": [
        {"name": "soak.send", "connection": "sends", **fields},
        {"name": "soak.review", "connection": "reviews", "mode": "async",
         "poll_seconds": 1, **fields}]})
    write(home, "input.json", {"value": "soak"})
    write(home, "serve.yaml", {"version": 1, "workflows": [
        {"workflow": f"{name}.yaml", "actions": "actions.yaml", "input": "input.json"}
        for name in ("daily", "approval")]})
    write(home, "broken.yaml", {"version": 1, "workflows": [{"workflow": "absent.yaml"}]})
    workflows(home, is_scheduled=True)


def command(home, config="serve.yaml"):
    return [BINARY, "serve", config, "--state", str(home / "state"), "--workers", "3"]


def start(home):
    log = (home / "scheduler.log").open("a")
    return subprocess.Popen(command(home), cwd=home, env={}, stdout=log, stderr=log)


def running(pattern):
    found = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
    return [int(line) for line in found.stdout.split()]


def matching(home, verb):
    return running(f"{verb}.*{home / 'state'}")


def refused(home, config, expected):
    result = subprocess.run(command(home, config), cwd=home, env={}, capture_output=True,
                            text=True, timeout=60)
    assert json.loads(result.stdout)["code"] == expected, result.stdout + result.stderr


def kill_one_worker(home):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        for pid in matching(home, " work ")[:1]:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                return "kill_worker_already_gone"
            return "kill_worker"
        time.sleep(0.01)
    return "kill_worker_none_running"


def disturb(home, event):
    if event == "kill_worker":
        return kill_one_worker(home)
    if event == "approve":
        (home / "approved").touch()
    if event == "withdraw":
        (home / "approved").unlink(missing_ok=True)
    if event == "bad_configuration":
        refused(home, "broken.yaml", "E_FILE")
    if event == "second_scheduler":
        time.sleep(0.5)
        refused(home, "serve.yaml", "E_BUSY")
    return event


def soak(home, chooser):
    seen = collections.Counter()
    scheduler = start(home)
    for _ in range(ROUNDS):
        time.sleep(0.1 + chooser.random() * 1.5)
        event = chooser.choice(EVENTS)
        seen[disturb(home, event)] += 1
        if event in ("kill_scheduler", "stop"):
            scheduler.send_signal(signal.SIGKILL if event == "kill_scheduler"
                                  else signal.SIGTERM)
            scheduler.wait(timeout=60)
            scheduler = start(home)
    scheduler.send_signal(signal.SIGTERM)
    scheduler.wait(timeout=60)
    return seen


def unfinished(home):
    connection = sqlite3.connect(home / "state" / "state.db", timeout=10)
    count = connection.execute(
        "SELECT count(*) FROM runs WHERE status IN ('running', 'waiting', 'cancelling')"
    ).fetchone()[0]
    connection.close()
    return count


def settle(home):
    (home / "approved").touch()
    workflows(home, is_scheduled=False)
    scheduler = start(home)
    deadline = time.monotonic() + 180
    while unfinished(home) and time.monotonic() < deadline:
        time.sleep(1)
    scheduler.send_signal(signal.SIGTERM)
    scheduler.wait(timeout=60)


def stuck(home, query):
    rows = query("SELECT run_id, status, wake_ms, owner, lease_ms FROM runs "
                 "WHERE status IN ('running', 'waiting', 'cancelling')")
    return [{"run": row, "now_ms": int(time.time() * 1000),
             "steps": query("SELECT step_id, status, attempt, wake_ms, code, worker "
                            f"FROM steps WHERE run_id = '{row[0]}'"),
             "events": query("SELECT at_ms, kind, step_id, code FROM events "
                             f"WHERE run_id = '{row[0]}' ORDER BY sequence DESC LIMIT 6"),
             "log": (home / "scheduler.log").read_text().splitlines()[-8:]}
            for row in rows]


def history_mismatches(query, steps):
    recorded = collections.Counter(f"{run}.{name}" for run, name in query(
        "SELECT run_id, step_id FROM events WHERE kind = 'step_succeeded'"))
    succeeded = collections.Counter(
        key for key, status in steps.items() if status == "succeeded")
    empty = query("SELECT count(*) FROM steps WHERE status = 'succeeded' AND output = ''")[0][0]
    return sum(((recorded - succeeded) + (succeeded - recorded)).values()) + empty


def verify(home):
    connection = sqlite3.connect(home / "state" / "state.db")
    query = lambda sql: connection.execute(sql).fetchall()
    effects = collections.Counter((home / "effects.log").read_text().splitlines())
    steps = {f"{run}.{name}": status for run, name, status
             in query("SELECT run_id, step_id, status FROM steps")}
    result = {
        "runs": dict(query("SELECT status, count(*) FROM runs GROUP BY status")),
        "occurrences": dict(query(
            "SELECT disposition, count(*) FROM occurrences GROUP BY disposition")),
        "hold_codes": dict(query("SELECT code, count(*) FROM steps "
                                 "WHERE status = 'needs_attention' GROUP BY code")),
        "effects": sum(effects.values()),
        "repeated_effects": sum(count - 1 for count in effects.values()),
        "succeeded_steps": sum(1 for status in steps.values() if status == "succeeded"),
        "succeeded_without_effect": sum(1 for key, status in steps.items()
                                        if status == "succeeded" and key not in effects),
        "effects_without_step": sum(1 for key in effects if key not in steps),
        "history_mismatches": history_mismatches(query, steps),
        "started_without_run": query(
            "SELECT count(*) FROM occurrences WHERE disposition = 'started' "
            "AND run_id NOT IN (SELECT run_id FROM runs)")[0][0],
        "processes_left": len(matching(home, "")) + len(running(f"{TARGET} {home}")),
        "unfinished": stuck(home, query),
    }
    connection.close()
    return result


def main():
    with tempfile.TemporaryDirectory() as work:
        home = Path(work).resolve()
        prepare(home)
        random.seed(SEED)
        seen = soak(home, random.Random(SEED))
        settle(home)
        result = verify(home)
        failures = [name for name in ("repeated_effects", "succeeded_without_effect",
                                      "effects_without_step", "started_without_run",
                                      "history_mismatches", "processes_left",
                                      "unfinished") if result[name]]
        print(json.dumps({"kernel": platform.release(), "rounds": ROUNDS, "seed": SEED,
                          "events": dict(sorted(seen.items())), **result,
                          "failed_checks": failures}, indent=2))
        return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
