"""A synthetic application that owns sources, reviews and its canonical store. Usage: HOME"""

import json
import os
from pathlib import Path
import signal
import sys

from customer_delivery import Refused, verified_delivery
from customer_prepare import prepare
from delivery_inputs import sha256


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


def register_delivery(state, request, home):
    key = request["request_key"]
    if key in state["prepared"]:
        return done(job=state["prepared"][key])
    if request["operation"] == "lookup":
        return reply("absent")
    handle = prepare(state, request, home)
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


def input_digest(inputs):
    return sha256(json.dumps(inputs, sort_keys=True).encode())


def recorded_import(state, request):
    receipt = state["receipts"].get(request["request_key"])
    if receipt is None:
        return None
    if receipt["input_digest"] != input_digest(request["input"]):
        return reply("failed", code="E_REQUEST_CONFLICT")
    return done(disposition=receipt["disposition"], receipt=receipt["receipt"])


def refusal_of(state, request):
    inputs = request["input"]
    if not state["allowed"]:
        return reply("denied", code="E_PERMISSION")
    if "authorization" not in inputs:
        return None
    if state.pop("revoke_approval", False) or not is_authorized(state, inputs):
        return reply("denied", code="E_APPROVAL_REVOKED")
    return None


def disposition_of(state, inputs, delivery):
    is_current = inputs["expected_revision"] == state["revision"]
    is_eligible = delivery.quality == "pass" or "authorization" in inputs
    return "published" if is_current and is_eligible else "hold"


def commit(state, request, delivery):
    inputs, key = request["input"], request["request_key"]
    disposition = disposition_of(state, inputs, delivery)
    receipt = f"receipt-{len(state['receipts']) + 1}"
    if disposition == "published":
        state["revision"] += 1
        state["canonical"] = delivery.records
        period = state["deliveries"][inputs["delivery"]]["period"]
        state["publications"].append({"period": period, "key": key})
    state["commits"] += 1
    state["receipts"][key] = {"disposition": disposition, "receipt": receipt,
                              "input_digest": input_digest(inputs)}
    return done(disposition=disposition, receipt=receipt)


def publish(state, request, home):
    known = recorded_import(state, request)
    if known is not None:
        return known
    if request["operation"] == "lookup":
        return reply("absent")
    refused = refusal_of(state, request)
    if refused is not None:
        return refused
    state["revision"] += state.pop("competing_at_import", 0)
    inputs = request["input"]
    directory = Path(state["deliveries"][inputs["delivery"]]["directory"])
    try:
        delivery = verified_delivery(state, directory, inputs["digest"])
    except Refused as refusal:
        return reply("failed", code=refusal.code)
    return commit(state, request, delivery)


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
    handlers = {"prepare_delivery": register_delivery, "review": review, "import": publish,
                "import_approved": publish, "notify": notify}
    return handlers[name](state, request, home)


def save(path, state):
    staged = path.with_name(path.name + ".staged")
    with staged.open("w") as output:
        json.dump(state, output)
        output.flush()
        os.fsync(output.fileno())
    os.replace(staged, path)


def takes_interruption(state, request, member):
    if request["operation"] != "perform" or state.get(member) != request["action"]:
        return False
    state[member] = ""
    return True


def main():
    home = Path(sys.argv[1])
    request = json.load(sys.stdin)
    path = home / "customer.json"
    state = json.loads(path.read_text())
    state["calls"].append(f"{request['action']} {request['operation']}")
    if takes_interruption(state, request, "crash_before_commit"):
        save(path, state)
        os.kill(os.getppid(), signal.SIGKILL)
        return
    response = answer(state, request, home)
    is_interrupted = takes_interruption(state, request, "lose_reply_of")
    save(path, state)
    if is_interrupted:
        os.kill(os.getppid(), signal.SIGKILL)
        return
    if request["operation"] == "lookup" and state["unresolved"] == request["action"]:
        response = reply("unknown")
    sys.stdout.write(json.dumps(response))


if __name__ == "__main__":
    main()
