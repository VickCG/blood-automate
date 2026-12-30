"""Strict compilation of workflow files. Usage: validate_test.py BINARY"""

import os
from pathlib import Path
import sys
import tempfile
import unittest

from engine import ROOT, invoke, report

HEADER = "version: 1\nid: sample\ntrigger:\n  type: manual\nsteps:\n"
LIMIT_BYTES = 65536


def step(name, needs=(), extra=""):
    listed = f"    needs: [{', '.join(needs)}]\n" if needs else ""
    return (f"  - id: {name}\n    action: local.record\n{listed}{extra}"
            f"    input:\n      result: {{from: run, field: value}}\n")


def plan(*steps):
    return HEADER + "".join(steps)


def dense(count, edges):
    names = [f"s{index}" for index in range(count)]
    steps, remaining = [], edges
    for index, name in enumerate(names):
        take = min(index, remaining)
        steps.append(step(name, names[:take]))
        remaining -= take
    assert remaining == 0
    return plan(*steps)


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.home = Path(self.work.name)

    def validate(self, content):
        path = self.home / "workflow.yaml"
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
        result = invoke("validate", path, cwd=self.home)
        self.assertEqual(["workflow.yaml"], os.listdir(self.home), "validation wrote a file")
        return result

    def accept(self, content):
        result = self.validate(content)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        return report(result)

    def refuse(self, content, code):
        result = self.validate(content)
        self.assertEqual(2, result.returncode, result.stdout + result.stderr)
        body = report(result)
        self.assertEqual((1, code), (body["contract"], body["code"]), body)
        self.assertEqual({"contract", "code", "subject"}, set(body))
        self.assertLess(len(result.stderr), 512)
        return body

    def test_compiles_the_example_in_dependency_order(self):
        content = (ROOT / "examples/route_quality/workflow.yaml").read_text()
        body = self.accept(content)
        self.assertEqual(["contract", "valid", "workflow", "digest", "order"], list(body))
        self.assertEqual(["observe", "eligible", "held"], body["order"])
        self.assertRegex(body["digest"], r"^[0-9a-f]{64}$")

    def test_compiles_the_delivery_example_against_its_registry(self):
        example = ROOT / "examples/delivery_quality"
        result = invoke("validate", example / "workflow.yaml", "--actions",
                        example / "actions.yaml")
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertEqual(["process", "eligible", "held"], report(result)["order"])

    def test_orders_ties_by_declaration(self):
        diamond = plan(step("join", ["right", "left"]), step("right", ["start"]),
                       step("left", ["start"]), step("start"), step("alone"))
        self.assertEqual(["start", "right", "left", "join", "alone"],
                         self.accept(diamond)["order"])

    def test_refuses_broken_graphs(self):
        self.refuse(plan(step("a", ["b"]), step("b", ["a"])), "E_PLAN_CYCLE")
        self.refuse(plan(step("a", ["a"])), "E_PLAN_CYCLE")
        self.refuse(plan(step("a", ["ghost"])), "E_PLAN_DEPENDENCY")
        self.refuse(plan(step("a"), step("a")), "E_PLAN_DUPLICATE")
        self.refuse(plan(step("a"), step("b", ["a", "a"])), "E_PLAN_DUPLICATE")
        self.refuse(plan(step("run")), "E_PLAN_NAME")

    def test_holds_the_graph_limits(self):
        self.assertEqual(128, len(self.accept(dense(128, 512))["order"]))
        self.refuse(dense(128, 513), "E_PLAN_LIMIT")
        self.refuse(plan(*[step(f"s{index}") for index in range(129)]), "E_PLAN_LIMIT")
        self.refuse(HEADER.replace("steps:\n", "steps: []\n"), "E_PLAN_LIMIT")

    def test_holds_the_size_limit(self):
        content = plan(step("a"))
        for size in (LIMIT_BYTES - 1, LIMIT_BYTES):
            padding = "#" * (size - len(content) - 1) + "\n"
            self.accept(padding + content)
        padding = "#" * (LIMIT_BYTES - len(content)) + "\n"
        self.refuse(padding + content, "E_PLAN_SIZE")

    def test_refuses_yaml_features_before_reading_values(self):
        base = plan(step("a"))
        self.refuse(base.replace("id: sample", "id: sample\nid: other"), "E_PLAN_SYNTAX")
        self.refuse(base.replace("id: sample", "id: &name sample"), "E_PLAN_FEATURE")
        self.refuse(base.replace("id: sample", "id: !custom sample"), "E_PLAN_FEATURE")
        aliased = plan(step("a"), step("b", ["a"])).replace("needs: [a]", "needs: &n [a]")
        self.refuse(aliased + "  - *n\n", "E_PLAN_FEATURE")
        self.refuse(base + "---\nversion: 1\n", "E_PLAN_SYNTAX")
        self.refuse("steps: [", "E_PLAN_SYNTAX")
        self.refuse(b"version: 1\nid: \xff\n", "E_PLAN_ENCODING")
        self.refuse("", "E_PLAN_SYNTAX")

    def test_refuses_unknown_and_missing_fields(self):
        base = plan(step("a"))
        self.refuse(base + "retries: 2\n", "E_PLAN_UNKNOWN_FIELD")
        self.refuse(plan(step("a", extra="    shell: ls\n")), "E_PLAN_UNKNOWN_FIELD")
        self.refuse(base.replace("version: 1", "version: 2"), "E_PLAN_VERSION")
        self.refuse(base.replace("version: 1", 'version: "1"'), "E_PLAN_TYPE")
        self.refuse(base.replace("type: manual", "type: webhook"), "E_PLAN_TRIGGER")
        self.refuse(base.replace("id: sample\n", ""), "E_PLAN_MISSING")
        self.refuse(base.replace("local.record", "shell.run"), "E_PLAN_ACTION")

    def test_refuses_references_outside_the_contract(self):
        first = step("a")
        reads = "    input:\n      result: {from: a, field: %s}\n"
        later = "  - id: b\n    action: local.record\n    needs: [a]\n" + reads
        self.accept(plan(first, later % "result"))
        self.refuse(plan(first, later % "secret"), "E_PLAN_FIELD")
        unlinked = (later % "result").replace("    needs: [a]\n", "")
        self.refuse(plan(first, unlinked), "E_PLAN_REFERENCE")
        self.refuse(plan(step("a").replace("result:", "other:")), "E_PLAN_INPUT")
        literal = plan(step("a")).replace("{from: run, field: value}", "literal")
        self.refuse(literal, "E_PLAN_TYPE")

    def test_refuses_conditions_it_cannot_evaluate(self):
        when = "    when: {step: a, field: result, equals: %s}\n"
        for value in ("0", "false", '""', "Hà"):
            self.accept(plan(step("a"), step("b", ["a"], when % value)))
        for value in ("null", "~", "1.5", "[1]"):
            self.refuse(plan(step("a"), step("b", ["a"], when % value)), "E_PLAN_TYPE")
        self.refuse(plan(step("a"), step("b", ["a"], (when % "1").replace("result", "x"))),
                    "E_PLAN_FIELD")
        self.refuse(plan(step("a"), step("b", [], when % "1")), "E_PLAN_REFERENCE")

    def test_refuses_budgets_out_of_range(self):
        for field, maximum in (("max_attempts", 10), ("timeout_seconds", 86400),
                               ("deadline_seconds", 604800)):
            self.accept(plan(step("a", extra=f"    {field}: {maximum}\n")))
            self.refuse(plan(step("a", extra=f"    {field}: {maximum + 1}\n")), "E_PLAN_LIMIT")
            self.refuse(plan(step("a", extra=f"    {field}: 0\n")), "E_PLAN_LIMIT")
            self.refuse(plan(step("a", extra=f"    {field}: -1\n")), "E_PLAN_TYPE")

    def test_refuses_a_missing_or_special_file(self):
        for target in (self.home / "absent.yaml", "/dev/zero", self.home):
            result = invoke("validate", target, cwd=self.home)
            self.assertEqual(2, result.returncode, result.stdout)
            self.assertIn(report(result)["code"], ("E_FILE", "E_PLAN_SIZE"))


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
