"""An external system that performs whatever it is asked, every time. Usage: target.py HOME

It never deduplicates, so a second performance of one request key is visible in effects.log.
"""

import json
from pathlib import Path
import random
import sys
import time


def performed(home, request):
    log = home / "effects.log"
    return log.exists() and request["request_key"] in log.read_text().splitlines()


def answer(home, request):
    done = {"status": "succeeded", "output": {"result": "done"}}
    held = {"status": "pending", "handle": request["request_key"]}
    if request["action"] != "soak.review":
        return done
    return done if (home / "approved").exists() else held


def perform(home, request):
    time.sleep(random.random() * 0.2)
    with (home / "effects.log").open("a") as log:
        log.write(request["request_key"] + "\n")
    time.sleep(random.random() * 0.2)
    if request["action"] == "soak.review":
        return {"status": "accepted", "handle": request["request_key"]}
    return answer(home, request)


def main():
    home = Path(sys.argv[1])
    request = json.load(sys.stdin)
    if request["operation"] == "perform":
        reply = perform(home, request)
    elif request["operation"] == "lookup" and not performed(home, request):
        reply = {"status": "absent"}
    else:
        reply = answer(home, request)
    sys.stdout.write(json.dumps({"protocol": 1, **reply}))


if __name__ == "__main__":
    main()
