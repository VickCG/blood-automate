from pathlib import Path
import tempfile
import unittest

from check_rule_parity import find_differences


class RuleParityTest(unittest.TestCase):
    def test_detects_changed_missing_and_extra_files(self):
        with tempfile.TemporaryDirectory() as work:
            left, right = Path(work) / "left", Path(work) / "right"
            for root in (left, right):
                (root / ".claude/rules").mkdir(parents=True)
                (root / "scripts").mkdir()
                (root / ".github/workflows").mkdir(parents=True)
                (root / ".github/ISSUE_TEMPLATE").mkdir()
                for name in find_differences(left, right):
                    (root / name).write_bytes(b"fixture")
            self.assertEqual([], list(find_differences(left, right)))
            (right / "AGENTS.md").write_bytes(b"fixture\n")
            (right / "CLAUDE.md").unlink()
            (right / ".claude/rules/extra.md").touch()
            self.assertEqual([".claude/rules/extra.md", "AGENTS.md", "CLAUDE.md"],
                             list(find_differences(left, right)))


if __name__ == "__main__":
    unittest.main()
