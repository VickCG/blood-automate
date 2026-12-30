"""A synthetic application that owns sources, reviews and its canonical store. Usage: HOME"""

import hashlib
import json
import os
from pathlib import Path
import signal
import sys


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def reply(status, **members):
    return {"protocol": 1, "status": status, **members}


def done(**output):
    return reply("succeeded", output=output)


def crawl(state, request):
    key, operation = request["request_key"], request["operation"]
    if operation == "perform":
        if not state["allowed"]:
            return reply("denied", code="E_PERMISSION")
        state["crawls"].setdefault(key, {"polls": 0, "period": request["input"]["period"]})
        return reply("accepted", handle="crawl-" + sha256(key.encode())[:12])
    job = state["crawls"].get(key)
    if job is None:
        return reply("absent")
    handle = "crawl-" + sha256(key.encode())[:12]
    if operation == "lookup" or job["polls"] < state["crawl_polls"]:
        job["polls"] += operation == "poll"
        return reply("pending", handle=handle)
    if state["crawl_outcome"] != "complete":
        return reply(state["crawl_outcome"], code="E_CRAWL")
    return done(evidence="evidence-" + job["period"])


def prepare(state, request, home):
    key = request["request_key"]
    if key in state["prepared"]:
        return done(job=state["prepared"][key])
    if request["operation"] == "lookup":
        return reply("absent")
    number = len(state["prepared"]) + 1
    handle, directory = f"job-{number}", home / "attempts" / str(number)
    directory.mkdir(parents=True)
    job = json.dumps({"version": 1, "run_id": f"delivery-{number}", "attempt_id": "attempt-01",
                      "directory": "."}).encode()
    (directory / "job.json").write_bytes(job)
    behaviour = {"bundle": [{"quality": state["next_quality"]}]}
    (directory / "behaviour.json").write_text(json.dumps(behaviour))
    registration = {"version": 1, "directory": str(directory), "job_sha256": sha256(job)}
    (home / "jobs" / f"{handle}.json").write_text(json.dumps(registration))
    state["prepared"][key] = handle
    state["deliveries"][handle] = {"directory": str(directory),
                                   "period": request["input"]["evidence"].split("-", 1)[1]}
    state["revision"] += state.pop("competing_publication", 0)
    state["allowed"] = state["allowed"] and not state.pop("expire_permission", False)
    return done(job=handle)


def review(state, request, home):
    key, operation = request["request_key"], request["operation"]
    entry = state["reviews"].get(key)
    if entry is None:
        if operation != "perform":
            return reply("absent")
        number = len(state["reviews"]) + 1
        entry = state["reviews"][key] = {**request["input"], "handle": f"review-{number}",
                                         "authorization": f"authorization-{number}"}
    if operation != "poll":
        return reply("accepted", handle=entry["handle"])
    decision = state["decisions"].get(entry["period"], "pending")
    if decision == "approved":
        return done(authorization=entry["authorization"])
    if decision == "pending":
        return reply("pending", handle=entry["handle"])
    return reply("denied", code=f"E_REVIEW_{decision.upper()}")


def is_authorized(state, inputs):
    return any(entry["authorization"] == inputs["authorization"]
               and entry["digest"] == inputs["digest"]
               and state["decisions"].get(entry["period"]) == "approved"
               for entry in state["reviews"].values())


def publish(state, request, home):
    key, inputs = request["request_key"], request["input"]
    if key in state["receipts"]:
        return done(**state["receipts"][key])
    if request["operation"] == "lookup":
        return reply("absent")
    if not state["allowed"]:
        return reply("denied", code="E_PERMISSION")
    if "authorization" in inputs:
        if state.pop("revoke_approval", False) or not is_authorized(state, inputs):
            return reply("denied", code="E_APPROVAL_REVOKED")
    delivery = state["deliveries"][inputs["delivery"]]
    manifest = Path(delivery["directory"]) / "delivery" / "manifest.json"
    if sha256(manifest.read_bytes()) != inputs["digest"]:
        return reply("failed", code="E_DELIVERY_DIGEST")
    number = len(state["receipts"]) + 1
    disposition = "published" if inputs["expected_revision"] == state["revision"] else "hold"
    if disposition == "published":
        state["revision"] += 1
        state["publications"].append({"period": delivery["period"], "key": key})
    state["receipts"][key] = {"disposition": disposition, "receipt": f"receipt-{number}"}
    return done(**state["receipts"][key])


def notify(state, request, home):
    key = request["request_key"]
    if key in state["notices"]:
        return done(notice=state["notices"][key])
    if request["operation"] == "lookup":
        return reply("absent")
    if state["notice_failures"]:
        state["notice_failures"] -= 1
        return reply("retryable", code="E_UNAVAILABLE")
    state["notices"][key] = f"notice-{len(state['notices']) + 1}"
    return done(notice=state["notices"][key])


def answer(state, request, home):
    name = request["action"].split(".", 1)[1]
    if name == "crawl":
        return crawl(state, request)
    handlers = {"prepare_delivery": prepare, "review": review, "import": publish,
                "import_approved": publish, "notify": notify}
    return handlers[name](state, request, home)


def main():
    home = Path(sys.argv[1])
    request = json.load(sys.stdin)
    path = home / "customer.json"
    state = json.loads(path.read_text())
    state["calls"].append(f"{request['action']} {request['operation']}")
    response = answer(state, request, home)
    path.write_text(json.dumps(state))
    if state["lose_reply_of"] == request["action"] and request["operation"] == "perform":
        state["lose_reply_of"] = ""
        path.write_text(json.dumps(state))
        os.kill(os.getppid(), signal.SIGKILL)
        return
    if request["operation"] == "lookup" and state["unresolved"] == request["action"]:
        response = reply("unknown")
    sys.stdout.write(json.dumps(response))


if __name__ == "__main__":
    main()
