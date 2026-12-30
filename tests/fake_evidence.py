"""A synthetic application that owns evidence, decisions and its canonical store. Usage: HOME"""

import hashlib
import json
import os
from pathlib import Path
import signal
import sys


def digest_of(text):
    return hashlib.sha256(text.encode()).hexdigest()


def reply(status, **members):
    return {"protocol": 1, "status": status, **members}


def done(**output):
    return reply("succeeded", output=output)


def once(state, request, make):
    """One effect for each request key. `lookup` reports it and never creates it."""
    key = request["request_key"]
    known = state["records"].get(key)
    if known is not None:
        if known["input"] != request["input"]:
            return reply("failed", code="E_REQUEST_CONFLICT")
        return done(**known["output"])
    if request["operation"] == "lookup":
        return reply("absent")
    output = make(state, request)
    state["records"][key] = {"input": request["input"], "output": output}
    return done(**output)


def prepared(state, request):
    period = request["input"]["period"]
    return {"state": state["prepare_state"], "batch": f"batch-{period}",
            "delivery": f"delivery-{period}", "digest": digest_of(period)}


def evidence_output(state, request):
    batch = request["input"]["batch"]
    if batch not in state["pages"]:
        state["pages"].append(batch)
        state["navigations"] += 1
    return {"disposition": "needs_decision", "results": f"results-{batch}",
            "recommendations_sha256": digest_of(batch), "cases": 2, "suggest_same": 1,
            "suggest_distinct": 0, "human_review": 1, "navigations": 1, "cache_hits": 0}


def asynchronous(state, request, finish):
    key, operation = request["request_key"], request["operation"]
    handle = "job-" + digest_of(key)[:12]
    job = state["jobs"].get(key)
    if job is None:
        if operation != "perform":
            return reply("absent")
        state["jobs"][key] = {"input": request["input"]}
        return reply("accepted", handle=handle)
    if operation == "perform":
        return reply("accepted", handle=handle)
    if operation == "lookup" and key not in state["records"]:
        return reply("pending", handle=handle)
    return finish(state, {**request, "operation": "poll"}, handle)


def crawl(state, request, handle):
    return once(state, request, evidence_output)


def review(state, request, handle):
    if request["request_key"] not in state["records"] and state["decision"] == "pending":
        return reply("pending", handle=handle)
    if state["decision"] == "denied":
        return reply("denied", code="E_REVIEW_DENIED")
    return once(state, request, lambda _state, _request: {"authorization": "authorization-1"})


def reprocessed(state, request):
    delivery = request["input"]["delivery"] + "-resolved"
    return {"readiness": state["readiness"], "delivery": delivery, "digest": digest_of(delivery)}


def imported(state, request):
    if state["import_disposition"] == "hold":
        return {"disposition": "hold", "receipt": ""}
    state["revision"] += 1
    state["publications"].append(request["input"]["delivery"])
    return {"disposition": "published", "receipt": f"receipt-{state['revision']}"}


def noticed(state, request):
    state["notices"].append(request["action"])
    return {"notice": f"notice-{len(state['notices'])}"}


def answer(state, request):
    name = request["action"].split(".", 1)[1]
    if name in ("crawl", "review"):
        return asynchronous(state, request, {"crawl": crawl, "review": review}[name])
    makers = {"prepare": prepared, "reprocess": reprocessed, "import": imported,
              "escalate": noticed, "notify": noticed}
    return once(state, request, makers[name])


def save(path, state):
    staged = path.with_name(path.name + ".staged")
    with staged.open("w") as output:
        json.dump(state, output)
        output.flush()
        os.fsync(output.fileno())
    os.replace(staged, path)


def takes_interruption(state, request, member):
    wanted = f"{request['action']} {request['operation']}"
    if state.get(member) != wanted:
        return False
    state[member] = ""
    return True


def main():
    home = Path(sys.argv[1])
    request = json.load(sys.stdin)
    path = home / "application.json"
    state = json.loads(path.read_text())
    state["calls"].append(f"{request['action']} {request['operation']}")
    if takes_interruption(state, request, "kill_before"):
        save(path, state)
        os.kill(os.getppid(), signal.SIGKILL)
        return
    response = answer(state, request)
    is_interrupted = takes_interruption(state, request, "kill_after")
    save(path, state)
    if is_interrupted:
        os.kill(os.getppid(), signal.SIGKILL)
        return
    sys.stdout.write(json.dumps(response))


if __name__ == "__main__":
    main()
