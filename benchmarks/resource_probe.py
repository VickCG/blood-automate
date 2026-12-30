"""Startup, idle use, state growth, latency, restart and memory limits of the engine.

Usage: resource_probe.py BINARY               measurements without a limit
       resource_probe.py BINARY --limit MIB   a ready workload under a cgroup limit, one CPU

The limit run needs passwordless sudo and systemd.
"""

import json
import os
from pathlib import Path
import platform
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

BINARY = str(Path(sys.argv[1]).resolve())
LIMIT = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 0
DEFINITIONS = (10, 100, 1000)
TICKS = os.sysconf("SC_CLK_TCK")


def quantiles(values):
    ordered = sorted(values)
    return {"p50": round(statistics.median(ordered), 1),
            "p95": round(ordered[int(0.95 * (len(ordered) - 1))], 1), "samples": len(ordered)}


def write(home, name, value):
    (home / name).write_text(json.dumps(value))


def disk_sync_ms(samples=100):
    with tempfile.NamedTemporaryFile() as file:
        costs = []
        for _ in range(samples):
            os.write(file.fileno(), b"x" * 4096)
            started = time.perf_counter()
            os.fdatasync(file.fileno())
            costs.append((time.perf_counter() - started) * 1000)
    return quantiles(costs)


def workflow(home, name, steps, trigger=None):
    chain = [{"id": f"s{index}", "action": "local.record",
              **({"needs": [f"s{index - 1}"]} if index else {}),
              "input": {"result": {"from": "run", "field": "value"}}}
             for index in range(steps)]
    write(home, f"{name}.json", {"version": 1, "id": name, "steps": chain,
                                 "trigger": trigger or {"type": "manual"}})
    write(home, "input.json", {"value": "x"})


def call(home, *arguments):
    started = time.perf_counter()
    subprocess.run([BINARY, *arguments], cwd=home, env={}, capture_output=True, check=True)
    return (time.perf_counter() - started) * 1000


def run_once(home, name):
    return call(home, "run", f"{name}.json", "--state", "state", "--input", "input.json")


def state_bytes(home):
    return sum(path.stat().st_size for path in (home / "state").iterdir())


def command_costs(home):
    workflow(home, "one", 1)
    workflow(home, "eleven", 11)
    startup = [call(home, "version") for _ in range(30)]
    single = [run_once(home, "one") for _ in range(50)]
    before = state_bytes(home)
    chained = [run_once(home, "eleven") for _ in range(20)]
    after = state_bytes(home)
    extra = (statistics.median(chained) - statistics.median(single)) / 10
    return {"startup_ms": quantiles(startup), "run_one_step_ms": quantiles(single),
            "run_eleven_steps_ms": quantiles(chained),
            "added_ms_per_step_median": round(extra, 2),
            "state_bytes_per_eleven_step_run": (after - before) // 20}


def service(home, count, trigger):
    entries = []
    for index in range(count):
        workflow(home, f"w{index:04d}", 1, trigger)
        entries.append({"workflow": f"w{index:04d}.json", "input": "input.json"})
    write(home, "serve.json", {"version": 1, "workflows": entries})


def limited(home):
    if not LIMIT:
        return []
    return ["sudo", "-n", "systemd-run", "--scope", "--quiet", f"--unit={unit(home)}",
            f"--uid={os.getuid()}", "-p", f"MemoryMax={LIMIT}M", "-p", "MemorySwapMax=0",
            "taskset", "-c", "0"]


def unit(home):
    return f"automate-probe-{home.name}"


def serve(home):
    command = [*limited(home), BINARY, "serve", "serve.json", "--state", str(home / "state")]
    return subprocess.Popen(command, cwd=home, env={"PATH": os.defpath},
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def scheduler_pid(home):
    pattern = f"^{BINARY} serve serve.json --state {home / 'state'}$"
    for _ in range(200):
        found = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
        if found.stdout.split():
            return int(found.stdout.split()[0])
        time.sleep(0.05)
    raise RuntimeError("the scheduler did not start")


def status_kib(pid, field):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith(field):
            return int(line.split()[1])
    return 0


def cpu_seconds(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / TICKS


def query(home, sql):
    path = home / "state" / "state.db"
    if not path.exists():
        return []
    connection = sqlite3.connect(path, timeout=10)
    try:
        return connection.execute(sql).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def stop(home, process):
    os.kill(scheduler_pid(home), signal.SIGTERM)
    output, _ = process.communicate(timeout=120)
    return json.loads(output.splitlines()[-1])


def idle(count):
    with tempfile.TemporaryDirectory() as work:
        home = Path(work).resolve()
        service(home, count, {"type": "interval", "every_seconds": 86400})
        started = time.perf_counter()
        process = serve(home)
        while not query(home, "SELECT 1 FROM triggers LIMIT 1 OFFSET %d" % (count - 1)):
            time.sleep(0.02)
        loaded = (time.perf_counter() - started) * 1000
        pid = scheduler_pid(home)
        time.sleep(2)
        before = cpu_seconds(pid)
        time.sleep(30)
        used = (cpu_seconds(pid) - before) / 30 * 100
        resident = status_kib(pid, "VmRSS:")
        stop(home, process)
        return {"definitions": count, "first_tick_ms": round(loaded), "rss_kib": resident,
                "cpu_percent": round(used, 2)}


def latency():
    with tempfile.TemporaryDirectory() as work:
        home = Path(work).resolve()
        service(home, 1, {"type": "interval", "every_seconds": 2})
        process = serve(home)
        time.sleep(61)
        stop(home, process)
        sql = ("SELECT e.at_ms - o.scheduled_ms FROM occurrences o JOIN events e "
               "ON e.run_id = o.run_id WHERE o.disposition = 'started' AND e.kind = '%s'")
        return {"due_to_run_created_ms": quantiles([r[0] for r in query(home, sql % "run_created")]),
                "due_to_step_running_ms": quantiles([r[0] for r in query(home, sql % "step_running")])}


def restart():
    with tempfile.TemporaryDirectory() as work:
        home = Path(work).resolve()
        service(home, 100, {"type": "interval", "every_seconds": 86400})
        process = serve(home)
        time.sleep(3)
        times = []
        for _ in range(5):
            os.kill(scheduler_pid(home), signal.SIGKILL)
            process.communicate(timeout=30)
            subprocess.run([BINARY, "run", "w0000.json", "--state", "state", "--input",
                            "input.json"], cwd=home, env={}, capture_output=True, check=True)
            connection = sqlite3.connect(home / "state" / "state.db", timeout=10)
            connection.execute("UPDATE triggers SET next_ms = 0")
            connection.commit()
            connection.close()
            started = time.perf_counter()
            process = serve(home)
            while query(home, "SELECT count(*) FROM triggers WHERE next_ms = 0") != [(0,)]:
                time.sleep(0.01)
            times.append((time.perf_counter() - started) * 1000)
        stop(home, process)
        return {"definitions": 100, "restart_to_first_tick_ms": quantiles(times)}


def scope_memory(home):
    group = Path("/sys/fs/cgroup/system.slice") / f"{unit(home)}.scope"
    events = dict(line.split() for line in (group / "memory.events").read_text().splitlines())
    return {"scope_peak_mib": round(int((group / "memory.peak").read_text()) / 1048576, 1),
            "oom_kills": int(events["oom_kill"])}


def ready_load(count):
    with tempfile.TemporaryDirectory() as work:
        home = Path(work).resolve()
        service(home, count, {"type": "interval", "every_seconds": 60})
        process = serve(home)
        pid = scheduler_pid(home)
        time.sleep(150 - time.time() % 60)
        measured = {"definitions": count, "scheduler_peak_kib": status_kib(pid, "VmHWM:"),
                    **scope_memory(home), "disk_sync_ms": disk_sync_ms()}
        first = query(home, "SELECT min(scheduled_ms) FROM occurrences")[0][0]
        done = query(home, "SELECT count(*) FROM runs WHERE status='succeeded'")[0][0]
        measured["completed_per_second"] = round(done / (time.time() - first / 1000), 1)
        summary = stop(home, process)
        dispositions = dict(query(home, "SELECT disposition, count(*) FROM occurrences "
                                        "GROUP BY disposition"))
        runs = dict(query(home, "SELECT status, count(*) FROM runs GROUP BY status"))
        duplicates = query(home, "SELECT count(*) - count(DISTINCT workflow_id || "
                                 "request_key) FROM runs")[0][0]
        left = subprocess.run(["pgrep", "-fc", str(home)], capture_output=True, text=True)
        return {**measured, "occurrences": dispositions, "runs": runs,
                "duplicate_runs": duplicates, "aborted": summary["aborted"],
                "processes_left": int(left.stdout or 0)}


def facts():
    memory = Path("/proc/meminfo").read_text().split()[1]
    return {"kernel": platform.release(), "cpus": os.cpu_count(),
            "memory_mib": int(memory) // 1024, "binary_bytes": Path(BINARY).stat().st_size,
            "load_before": round(os.getloadavg()[0], 2), "disk_sync_ms": disk_sync_ms()}


def main():
    result = facts()
    if LIMIT:
        result["limit_mib"] = LIMIT
        result["ready_load"] = [ready_load(count) for count in DEFINITIONS]
    else:
        with tempfile.TemporaryDirectory() as work:
            result.update(command_costs(Path(work).resolve()))
        result["idle"] = [idle(count) for count in DEFINITIONS]
        result["latency"] = latency()
        result["restart"] = restart()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
