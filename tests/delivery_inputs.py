"""Synthetic inputs and job files for attempts that an installed engine processes."""

import hashlib
import json
import sys

HEADER = "store_code,country,store_name,address,lat,lng\n"
COLUMNS = {"sourceRecordId": "store_code", "countryCode": "country", "name": "store_name",
           "address": "address", "latitude": "lat", "longitude": "lng"}
PLAN = {"version": 1, "rules_version": "example-1", "format": "csv", "columns": COLUMNS}
POLICY = """policy_version: 1
rules_version: example-2
format: csv
columns:
""" + "".join(f"  {field}: {column}\n" for field, column in COLUMNS.items()) + """derive:
  - {from: name, into: name_key, steps: [trim, lower]}
"""
THRESHOLDS = {"max_decline_percent": 20, "max_reject_percent": 100, "min_gps_percent": None}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def rows(count, start=1, country="VN"):
    return "".join(f"E{index:06d},{country},Example Shop {index},{index} Example Road,,\n"
                   for index in range(start, start + count))


def baseline(count):
    entries = ({"ref": f"previous-{index}", "candidate": {
        "sourceRecordId": f"E{index:06d}", "countryCode": "VN", "name": f"Example Shop {index}",
        "address": f"{index} Example Road"}} for index in range(1, count + 1))
    return "".join(json.dumps(entry) + "\n" for entry in entries)


def add_input(attempt, name, text):
    (attempt / "input").mkdir(exist_ok=True)
    data = text.encode()
    (attempt / "input" / name).write_bytes(data)
    return {"path": f"input/{name}", "sha256": sha256(data)}


def bound_input(attempt, name, text):
    return {**add_input(attempt, name, text), "bytes": len(text.encode())}


def job_identity(run_id):
    return {"run_id": run_id, "attempt_id": "attempt-01", "sequence": 1,
            "workspace_id": "example", "source_id": "example-source",
            "snapshot_id": "example-snapshot", "directory": ".", "evidence_prefix": "example",
            "coverage": "complete", "allow_empty": False}


def delivery_job(attempt, source, previous=None, run_id="example-run"):
    job = {"version": 1, "mode": "ingestion", **job_identity(run_id),
           "plan": add_input(attempt, "plan.json", json.dumps(PLAN)),
           "input": add_input(attempt, "stores.csv", HEADER + source),
           "baseline": None, "decisions": None, "thresholds": THRESHOLDS}
    if previous is not None:
        job["mode"] = "comparison"
        job["baseline"] = {"id": "previous",
                           **add_input(attempt, "previous.jsonl", previous)}
    return job


def policy_job(attempt, source, run_id="example-run"):
    return {"version": 2, "contract": "2.0", "mode": "ingestion", **job_identity(run_id),
            "policy": bound_input(attempt, "policy.yaml", POLICY),
            "input": bound_input(attempt, "stores.csv", HEADER + source),
            "baseline": None, "decisions": None, "references": []}


WRAPPER = """import os, pathlib, signal, subprocess, sys, time
engine, flag = {engine!r}, pathlib.Path({flag!r})
mode = flag.read_text() if flag.exists() and sys.argv[1] == "bundle" else ""
if mode:
    flag.unlink()
process = subprocess.Popen([engine, *sys.argv[1:]])
if mode == "midway":
    part = pathlib.Path("delivery/candidates/part-000001.jsonl")
    while process.poll() is None and not part.exists():
        time.sleep(0.001)
    process.kill()
status = process.wait()
if mode:
    os.kill(os.getppid(), signal.SIGKILL)
    sys.exit(1)
sys.exit(status)
"""


def interruptible_engine(engine, flag):
    """A program that runs the engine and, once, stops it together with its caller."""
    return f"#!{sys.executable}\n" + WRAPPER.format(engine=str(engine), flag=str(flag))
