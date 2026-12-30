"""What the synthetic application verifies before it writes anything from a delivery."""

from collections import namedtuple
import json
import os

from delivery_inputs import sha256

SUPPORTED_CONTRACT = "1."
MAX_FILE_BYTES = 8 * 1024 * 1024
Delivery = namedtuple("Delivery", "quality records")


class Refused(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def require(condition, code):
    if not condition:
        raise Refused(code)


def read_inside(root, relative):
    """Read a file of the delivery once. Every later check uses these bytes."""
    path = root / relative
    require(not os.path.isabs(relative) and ".." not in relative.split("/"), "E_DELIVERY_PATH")
    require(os.path.realpath(path) == str(path), "E_DELIVERY_PATH")
    require(path.is_file(), "E_DELIVERY_PART")
    require(path.stat().st_size <= MAX_FILE_BYTES, "E_DELIVERY_PART")
    return path.read_bytes()


def read_listed(root, entry):
    data = read_inside(root, entry["path"])
    require(len(data) == entry["bytes"] and sha256(data) == entry["sha256"], "E_DELIVERY_DIGEST")
    return data


def read_part(root, entry):
    lines = read_listed(root, entry).splitlines()
    require(len(lines) == entry["rows"], "E_DELIVERY_ROWS")
    return [(entry["stream"], json.loads(line)) for line in lines]


def candidate_records(root, manifest):
    index = read_listed(root, manifest["files"]["parts"]).splitlines()
    staged = [row for line in index for row in read_part(root, json.loads(line))]
    records = {}
    for stream, row in staged:
        if stream == "candidates":
            records[row["candidate"]["sourceRecordId"]] = row["candidate"]["name"]
    return records


def verified_delivery(state, directory, digest):
    """The delivery as verified bytes. A simulated engine lists no parts to verify."""
    root = directory.resolve() / "delivery"
    content = read_inside(root, "manifest.json")
    require(sha256(content) == digest, "E_DELIVERY_DIGEST")
    manifest = json.loads(content)
    if not state["verifies_parts"]:
        return Delivery("pass", {})
    require(manifest["contract_version"].startswith(SUPPORTED_CONTRACT), "E_DELIVERY_CONTRACT")
    require(manifest["completion"] == "complete", "E_DELIVERY_CONTRACT")
    quality = json.loads(read_listed(root, manifest["files"]["quality"]))
    return Delivery(quality["status"], candidate_records(root, manifest))
