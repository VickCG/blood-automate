# Contributing to BloodAutomate

Follow [AGENTS.md](AGENTS.md), the [style rules](.claude/rules/code-style.md), [layout](.claude/rules/project-structure.md) and [engineering guide](docs/engineering.md). CLAUDE.md imports the same instructions. Use English for shared artifacts.

## Before bootstrap

Run from the checkout root with Python 3.11 or later. Python is contributor tooling only.

~~~sh
python3 scripts/check_docs.py
python3 scripts/check_style.py
python3 scripts/check_layers.py
python3 -m unittest discover -s scripts -p 'test_*.py'
git diff --check
~~~

Before Blood sources exist, the style and layer checks have no product code to scan. The unit tests exercise synthetic positive and negative examples.

## After bootstrap

Target Linux x86-64, Blood 0.0.25 and Clang 16 or later. Verify the compiler pin in the manifest and CI. Run the checks above, fetch locked packages, lint, test, build the release and run affected integration suites. Report failures, skips, compatibility and remaining risks.

~~~sh
blood pkg fetch
blood lint
blood test
blood build --release -o blood-automate
~~~

## Rule parity

The shared instruction files came from blood-etl commit f50fe21995012e99ed5b2cf0a3601612e9825677. Keep changes coordinated. From this checkout, compare the current sibling tree with the files here. Set BLOOD_ETL_ROOT if the checkouts are elsewhere.

~~~sh
python3 scripts/check_rule_parity.py "${BLOOD_ETL_ROOT:-../blood-etl}"
~~~

The layer checker and its tests use the automate namespace. Missing manifests are allowed only for packages without source files. Keep application-specific decisions in the engineering guide.


## Change workflow

Follow the [shared Git workflow](.claude/rules/git-workflow.md). Base short-lived branches on origin/main. Use Conventional Commits and open pull requests against main. Keep refactors separate from behavior changes. Use [the pull request template](.github/pull_request_template.md). The documentation check is available before bootstrap. Add the build job with the first Blood package.

## Releases

Release automation has not been implemented. Before the first authorized release, add changelog entries, release notes, reproducible packaging, checksum verification and a clean-machine smoke test. Qualify on release/vVERSION, merge through review and use an annotated tag on main only with explicit authorization.

## Pull request checklist

- [ ] Explain the user-visible outcome and how to reproduce it.
- [ ] List tests run, relevant platform and any checks skipped.
- [ ] Document changes to memory bounds, retry behavior, state compatibility and failure recovery, or mark them unaffected.
- [ ] Include baseline and comparable measurements for performance claims.
- [ ] Explain new dependencies, distribution rights and packaging impact.
- [ ] Confirm examples and logs contain no secrets or real customer data.
