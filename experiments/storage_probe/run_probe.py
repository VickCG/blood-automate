"""Exercise the storage candidate on synthetic data and write results.json.

Usage: run_probe.py PROBE_BINARY WORK_DIRECTORY
Needs Linux with strace. Every file it writes stays under WORK_DIRECTORY.
"""

import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
import time

PROBE, WORK = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
SYNC_CALLS = "fsync,fdatasync"


def run(*arguments, check=True):
    result = subprocess.run([str(PROBE), *map(str, arguments)], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise SystemExit(f"probe {arguments} failed: {result.returncode} {result.stderr}")
    return result


def fresh(name):
    directory = WORK / name
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    return directory / "state.db"


def state(path):
    words = run("read", path).stdout.split()
    return dict(part.split("=", 1) for part in words if "=" in part)


def acknowledged(output):
    return [int(line.split()[1]) for line in output.splitlines() if line.startswith("ack ")]


def count_syncs(path):
    log = path.with_suffix(".strace")
    subprocess.run(["strace", "-f", "-qq", "-o", str(log), "-e", f"trace={SYNC_CALLS}",
                    str(PROBE), "write", str(path), "5"], check=True, capture_output=True)
    lines = log.read_text().splitlines()
    return {name: sum(1 for line in lines if f" {name}(" in line)
            for name in SYNC_CALLS.split(",")}


def kill_at_sync(name, boundary):
    path = fresh(f"kill-{name}-{boundary}")
    run("init", path)
    killed = subprocess.run(
        ["strace", "-f", "-qq", "-o", "/dev/null", "-e", f"trace={name}",
         "-e", f"inject={name}:signal=KILL:when={boundary}",
         str(PROBE), "write", str(path), "5"], capture_output=True, text=True)
    assert killed.returncode != 0, f"{name} {boundary} did not kill the writer"
    acks = acknowledged(killed.stdout)
    after = state(path)
    events, version = int(after["events"]), int(after["version"])
    assert events == version, f"torn transaction at {name} {boundary}: {after}"
    assert after["integrity"] == "ok", after
    assert events >= len(acks), f"lost acknowledged commit at {name} {boundary}: {after}"
    assert events <= len(acks) + 1, f"more than one unacknowledged commit: {acks} {after}"
    run("write", path, 2)
    assert int(state(path)["events"]) == events + 2, "database not writable after kill"
    return {"call": name, "count": boundary, "acknowledged": len(acks), "durable": events}


def check_kill_matrix():
    path = fresh("count")
    run("init", path)
    totals = count_syncs(path)
    cases = [kill_at_sync(name, boundary) for name, total in totals.items()
             for boundary in range(1, total + 1)]
    return {"syncs_in_5_commits": totals, "cases": cases}


def check_busy():
    path = fresh("busy")
    run("init", path)
    holder = subprocess.Popen([str(PROBE), "hold", str(path), "3000"],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "holding"
    immediate = run("try", path, 0).stdout.strip()
    reader = run("read", path).stdout.split()
    started = time.monotonic()
    waited = run("try", path, 10000).stdout.strip()
    elapsed = time.monotonic() - started
    holder.wait(timeout=30)
    return {"no_timeout": immediate, "reader_sees_events": reader[0], "with_timeout": waited,
            "waited_seconds": round(elapsed, 2), "holder_exit": holder.returncode}


def check_dead_writer():
    path = fresh("dead-writer")
    run("init", path)
    holder = subprocess.Popen([str(PROBE), "hold", str(path), "30000"],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "holding"
    holder.kill()
    holder.wait()
    return {"after_kill": run("try", path, 1000).stdout.strip(), "state": state(path)}


def check_migration():
    path = fresh("migration")
    run("init", path)
    run("write", path, 3)
    first = run("migrate", path).stdout.strip()
    second = run("migrate", path).stdout.strip()
    kept = state(path)["events"]
    with sqlite3.connect(path) as database:
        database.execute("PRAGMA user_version=9")
    newer = run("migrate", path).stdout.strip()
    database.close()
    return {"first": first, "second": second, "events_kept": kept, "newer": newer}


def check_interop():
    path = fresh("interop")
    run("init", path)
    run("write", path, 20)
    database = sqlite3.connect(path)
    rows = database.execute("SELECT count(*), max(seq) FROM events").fetchone()
    integrity = database.execute("PRAGMA integrity_check").fetchone()[0]
    database.close()
    return {"system_sqlite": sqlite3.sqlite_version, "rows": rows, "integrity": integrity}


def timed(arguments):
    started = time.monotonic()
    output = run(*arguments).stdout
    elapsed = round(time.monotonic() - started, 3)
    peak = next(line for line in output.splitlines() if line.startswith("VmHWM:"))
    return elapsed, int(peak.split()[1])


def measure(commits):
    path = fresh("measure")
    run("init", path)
    sqlite_seconds, sqlite_rss = timed(["write", path, commits])
    reopen_seconds, reopen_rss = timed(["read", path])
    journal = fresh("journal").with_name("events.log")
    journal_seconds, journal_rss = timed(["journal", journal, commits])
    return {"commits": commits, "bsqlite_write_seconds": sqlite_seconds,
            "bsqlite_peak_rss_kib": sqlite_rss, "bsqlite_reopen_seconds": reopen_seconds,
            "bsqlite_reopen_peak_rss_kib": reopen_rss, "database_bytes": path.stat().st_size,
            "journal_write_seconds": journal_seconds, "journal_peak_rss_kib": journal_rss,
            "journal_bytes": journal.stat().st_size}


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    configured = fresh("settings")
    run("init", configured)
    results = {
        "host": {"machine": platform.machine(), "kernel": platform.release(),
                 "cpus": os.cpu_count()},
        "binary_bytes": PROBE.stat().st_size,
        "settings": state(configured),
        "kill_matrix": check_kill_matrix(),
        "busy": check_busy(),
        "dead_writer": check_dead_writer(),
        "migration": check_migration(),
        "interop": check_interop(),
        "measure": [measure(1000), measure(10000)],
    }
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
