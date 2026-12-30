"""How the synthetic application registers a delivery job for one crawl."""

import json
import subprocess

from delivery_inputs import baseline, delivery_job, policy_job, rows, sha256


def simulated_job(state, directory, run_id):
    job = {"version": 1, "run_id": run_id, "attempt_id": "attempt-01", "directory": "."}
    behaviour = {"bundle": [{"quality": state["next_quality"]}]}
    (directory / "behaviour.json").write_text(json.dumps(behaviour))
    return job


def engine_job(source, directory, run_id):
    """A job whose input an installed engine reads, described by one source entry."""
    text = rows(source["rows"]) + rows(source.get("rejected", 0), start=source["rows"] + 1,
                                        country="vn")
    if source.get("version") == 2:
        return policy_job(directory, text, run_id)
    previous = source.get("previous")
    job = delivery_job(directory, text, None if previous is None else baseline(previous), run_id)
    job["thresholds"] = {**job["thresholds"], **source.get("thresholds", {})}
    return job


def publish_development(state, directory):
    subprocess.run([state["engine"], "bundle", "job.json", "--development"], cwd=directory,
                   env={}, check=True, stdout=subprocess.DEVNULL, timeout=120)


def prepare(state, request, home):
    number = len(state["prepared"]) + 1
    handle, directory = f"job-{number}", home / "attempts" / str(number)
    directory.mkdir(parents=True)
    period = request["input"]["evidence"].split("-", 1)[1]
    source = state["sources"].get(period)
    run_id = f"delivery-{number}"
    job = (simulated_job(state, directory, run_id) if source is None
           else engine_job(source, directory, run_id))
    content = json.dumps(job).encode()
    (directory / "job.json").write_bytes(content)
    if source is not None and source.get("development"):
        publish_development(state, directory)
    registration = {"version": 1, "directory": str(directory), "job_sha256": sha256(content)}
    (home / "jobs" / f"{handle}.json").write_text(json.dumps(registration))
    state["prepared"][request["request_key"]] = handle
    state["deliveries"][handle] = {"directory": str(directory), "period": period}
    return handle
