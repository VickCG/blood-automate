"""Stands in for the delivery commands of the engine, inside one attempt directory."""

import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import time


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def write(path, value):
    data = json.dumps(value).encode()
    path.write_bytes(data)
    return data


def publish(job, behaviour):
    delivery = Path("delivery")
    delivery.mkdir(exist_ok=True)
    quality = write(delivery / "quality.json", {"status": behaviour.get("quality", "pass")})
    manifest = {"contract_version": behaviour.get("contract", "1.0"), "run_id": job["run_id"],
                "attempt_id": job["attempt_id"], "completion": "complete",
                "job_sha256": sha256(Path("job.json").read_bytes()),
                "files": {"quality": {"path": "quality.json", "sha256": sha256(quality)}}}
    write(delivery / "manifest.json", manifest)


def report(job, behaviour):
    manifest = Path("delivery/manifest.json").read_bytes()
    body = {"run_id": behaviour.get("run_id", job["run_id"]), "attempt_id": job["attempt_id"],
            "state": "published", "quality_status": behaviour.get("quality", "pass"),
            "counts": {"rejected": behaviour.get("rejected", 0)},
            "manifest": "delivery/manifest.json", "manifest_sha256": sha256(manifest)}
    if behaviour.get("stale_digest"):
        body["manifest_sha256"] = sha256(b"earlier")
    if behaviour.get("missing_manifest"):
        Path("delivery/manifest.json").unlink()
    return behaviour.get("stdout", json.dumps(body))


def bundle(job, behaviour):
    if behaviour.get("sleep"):
        Path("interrupted").touch()
        time.sleep(behaviour["sleep"])
    if not Path("delivery/manifest.json").exists():
        publish(job, behaviour)
        with Path("publications.log").open("a") as log:
            log.write("published\n")
    if behaviour.get("kill_engine"):
        os.kill(os.getppid(), signal.SIGKILL)
    sys.stdout.write(report(job, behaviour))
    sys.exit(3 if behaviour.get("rejected") else 0)


def status():
    state = "absent"
    if Path("interrupted").exists():
        state = "interrupted"
    if Path("delivery/manifest.json").exists():
        state = "published"
    print(json.dumps({"state": state}))


def refusal_for(command):
    script = json.loads(Path("behaviour.json").read_text())
    listed = script.get(command, [{}])
    counter = Path(f"{command}.count")
    used = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(used + 1))
    return listed[min(used, len(listed) - 1)]


def main():
    command = sys.argv[1]
    with Path("calls.log").open("a") as log:
        log.write(command + "\n")
    behaviour = refusal_for(command)
    if behaviour.get("flood"):
        for _ in range(behaviour["flood"] // 65536):
            os.write(2, b"x" * 65536)
    if "refuse" in behaviour:
        sys.stderr.write(f"\n{behaviour['refuse']}: delivery refused\nhint: see the contract\n")
        sys.exit(behaviour.get("exit", 1))
    job = json.loads(Path("job.json").read_text())
    if command == "bundle":
        bundle(job, behaviour)
    elif command == "bundle-status":
        status()
    else:
        print(json.dumps({"run_id": job["run_id"]}))


if __name__ == "__main__":
    main()
