"""Compare the shared instructions and portable contributor checks byte for byte."""

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED = ("AGENTS.md", "CLAUDE.md", "scripts/check_docs.py",
          "scripts/check_style.py", "scripts/test_style.py",
          ".github/pull_request_template.md", ".github/workflows/docs.yml",
          ".github/ISSUE_TEMPLATE/bug_report.md", ".github/ISSUE_TEMPLATE/feature_request.md")


def find_differences(reference, target):
    names = set(SHARED)
    for root in (reference, target):
        names.update(path.relative_to(root).as_posix()
                     for path in (root / ".claude/rules").rglob("*") if path.is_file())
    names.update((".claude/rules/code-style.md", ".claude/rules/project-structure.md",
                  ".claude/rules/git-workflow.md"))
    for name in sorted(names):
        left, right = reference / name, target / name
        if not left.is_file() or not right.is_file() or left.read_bytes() != right.read_bytes():
            yield name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    if args.reference.resolve() == ROOT:
        parser.error("Use a different checkout as the reference")
    differences = list(find_differences(args.reference, ROOT))
    if differences:
        parser.error("Missing or different files: " + ", ".join(differences))
    print("Shared instructions, rules and portable checks match byte for byte.")
