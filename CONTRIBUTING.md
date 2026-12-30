# Contributing to BloodAutomate

Follow [AGENTS.md](AGENTS.md), the [style rules](.claude/rules/code-style.md), [layout](.claude/rules/project-structure.md) and [engineering guide](docs/engineering.md). CLAUDE.md imports the same instructions. Use English for shared artifacts.

## Checks

Run from the checkout root with Python 3.11 or later. Python is contributor tooling only.

~~~sh
python3 scripts/check_docs.py
python3 scripts/check_style.py
python3 scripts/check_layers.py
python3 -m unittest discover -s scripts -p 'test_*.py'
git diff --check
~~~

## Build and test

Target Linux x86-64, Blood 0.0.25 and Clang 16 or later. Verify the compiler pin in the manifest and CI. Run the checks above, then:

~~~sh
blood pkg fetch
blood lint
blood test
blood build --release -o blood-automate
python3 tests/cli_test.py ./blood-automate
python3 tests/validate_test.py ./blood-automate
python3 tests/run_test.py ./blood-automate
python3 tests/recovery_test.py ./blood-automate
python3 tests/etl_test.py ./blood-automate
python3 tests/customer_test.py ./blood-automate
python3 tests/serve_test.py ./blood-automate
python3 tests/inspect_test.py ./blood-automate
python3 tests/fault_test.py ./blood-automate
python3 tests/delivery_real_test.py ./blood-automate /path/to/blood-etl
python3 tests/customer_real_delivery_test.py ./blood-automate /path/to/blood-etl
~~~

Integration tests start only processes of their own and write under a temporary directory. The fault injection test needs `strace` and permission to trace its own children. The last two tests need a Blood ETL executable built from the commit that CI pins. The customer application in the last one is simulated. Report failures, skips, compatibility and remaining risks.

## Rule parity

The shared instruction files came from blood-etl commit f50fe21995012e99ed5b2cf0a3601612e9825677. Keep changes coordinated. From this checkout, compare the current sibling tree with the files here. Set BLOOD_ETL_ROOT if the checkouts are elsewhere.

~~~sh
python3 scripts/check_rule_parity.py "${BLOOD_ETL_ROOT:-../blood-etl}"
~~~

The layer checker and its tests use the automate namespace. Missing manifests are allowed only for packages without source files. Keep application-specific decisions in the engineering guide.


## Change workflow

Follow the [shared Git workflow](.claude/rules/git-workflow.md). Base short-lived branches on origin/main. Use Conventional Commits and open pull requests against main. Keep refactors separate from behavior changes. Use [the pull request template](.github/pull_request_template.md). The `check` job runs the documentation, style and layer checks and the `build` job compiles and tests the package.

## Releases

Release automation has not been implemented. Before the first authorized release, add changelog entries, release notes, reproducible packaging, checksum verification and a clean-machine smoke test. Qualify on release/vVERSION, merge through review and use an annotated tag on main only with explicit authorization.

## Pull request checklist

- [ ] Explain the user-visible outcome and how to reproduce it.
- [ ] List tests run, relevant platform and any checks skipped.
- [ ] Document changes to memory bounds, retry behavior, state compatibility and failure recovery, or mark them unaffected.
- [ ] Include baseline and comparable measurements for performance claims.
- [ ] Explain new dependencies, distribution rights and packaging impact.
- [ ] Confirm examples and logs contain no secrets or real customer data.
