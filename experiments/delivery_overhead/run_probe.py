"""Time and memory the engine adds around one delivery. Usage: run_probe.py BINARY ENGINE

Peak memory comes from GNU time: ru_maxrss read by a large parent reports the parent instead.
"""

import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time

BINARY, ENGINE = (str(Path(path).resolve()) for path in sys.argv[1:3])
REPEATS = 10
ROWS = 10_000
HEADER = "store_code,country,store_name,address,lat,lng\n"
PLAN = {"version": 1, "rules_version": "example-1", "format": "csv",
        "columns": {"sourceRecordId": "store_code", "countryCode": "country",
                    "name": "store_name", "address": "address", "latitude": "lat",
                    "longitude": "lng"}}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def add_input(attempt, name, text):
    (attempt / "input" / name).write_bytes(text.encode())
    return {"path": f"input/{name}", "sha256": sha256(text.encode())}


def make_attempt(attempt):
    (attempt / "input").mkdir(parents=True)
    source = HEADER + "".join(
        f"E{index:06d},VN,Example Shop {index},{index} Example Road,,\n" for index in range(ROWS))
    job = {"version": 1, "mode": "ingestion", "run_id": "probe", "attempt_id": "attempt-01",
           "sequence": 1, "workspace_id": "probe", "source_id": "probe", "snapshot_id": "probe",
           "directory": ".", "plan": add_input(attempt, "plan.json", json.dumps(PLAN)),
           "input": add_input(attempt, "stores.csv", source), "evidence_prefix": "probe",
           "coverage": "complete", "allow_empty": False, "baseline": None, "decisions": None,
           "thresholds": {"max_decline_percent": 20, "max_reject_percent": 100,
                          "min_gps_percent": None}}
    data = json.dumps(job).encode()
    (attempt / "job.json").write_bytes(data)
    return sha256(data)


def measure(command, cwd):
    with tempfile.NamedTemporaryFile() as report:
        timed = ["/usr/bin/time", "-f", "%M", "-o", report.name, *command]
        started = time.perf_counter()
        subprocess.run(timed, cwd=cwd, env={}, stdout=subprocess.DEVNULL, check=True)
        elapsed = (time.perf_counter() - started) * 1000
        return elapsed, int(Path(report.name).read_text().split()[-1])


def registry(home):
    digest = sha256(Path(ENGINE).read_bytes())
    (home / "actions.yaml").write_text(json.dumps({"version": 1, "actions": [
        {"name": "blood_etl.bundle", "connector": "blood_etl", "program": ENGINE,
         "program_sha256": digest, "jobs_directory": str(home / "jobs")}]}))


def plan(home, name, action, field):
    (home / name).write_text(json.dumps({
        "version": 1, "id": name, "trigger": {"type": "manual"},
        "steps": [{"id": "only", "action": action,
                   "input": {field: {"from": "run", "field": "value"}}}]}))


def delivered_files(attempt):
    root = attempt / "delivery"
    return {str(path.relative_to(root)): sha256(path.read_bytes())
            for path in sorted(root.rglob("*")) if path.is_file()}


def state_bytes(home):
    state = home / "state"
    return sum(path.stat().st_size for path in state.iterdir()) if state.exists() else 0


def one_round(home, number):
    attempt = home / "attempts" / str(number)
    digest = make_attempt(attempt)
    direct = measure([ENGINE, "bundle", "job.json"], attempt)
    expected = delivered_files(attempt)
    for path in sorted((attempt / "delivery").rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    for path in sorted((attempt / "producer-state").rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    handle = f"job-{number}"
    (home / "jobs" / f"{handle}.json").write_text(json.dumps(
        {"version": 1, "directory": str(attempt), "job_sha256": digest}))
    (home / "input.json").write_text(json.dumps({"value": handle}))
    common = ["--state", "state", "--input", "input.json"]
    before = state_bytes(home)
    delivered = measure([BINARY, "run", "delivery.yaml", "--actions", "actions.yaml", *common,
                         "--key", handle], home)
    added = state_bytes(home) - before
    if not expected or delivered_files(attempt) != expected:
        raise RuntimeError("the workflow did not deliver the files the engine delivers alone")
    local = measure([BINARY, "run", "local.yaml", *common, "--key", handle], home)
    return {"engine_alone": direct, "workflow_with_engine": delivered, "workflow_local": local,
            "state_bytes": added, "delivered_files": len(expected)}


def summary(rounds, name):
    return {"median_ms": round(statistics.median(entry[name][0] for entry in rounds), 1),
            "max_rss_kib": max(entry[name][1] for entry in rounds)}


def main():
    with tempfile.TemporaryDirectory() as work:
        home = Path(work)
        (home / "jobs").mkdir()
        registry(home)
        plan(home, "delivery.yaml", "blood_etl.bundle", "job")
        plan(home, "local.yaml", "local.record", "result")
        rounds = [one_round(home, number) for number in range(REPEATS)]
        print(json.dumps({
            "kernel": platform.release(), "cpus": os.cpu_count(), "rows": ROWS,
            "repeats": REPEATS, "binary_bytes": Path(BINARY).stat().st_size,
            "load_before_report": os.getloadavg()[0],
            **{name: summary(rounds, name) for name in
               ("engine_alone", "workflow_with_engine", "workflow_local")},
            "identical_delivered_files": rounds[0]["delivered_files"],
            "state_bytes_per_delivery_run": sum(r["state_bytes"] for r in rounds) // REPEATS},
            indent=2))


if __name__ == "__main__":
    main()
