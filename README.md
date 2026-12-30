# blood-automate

Planned self-hosted workflow automation for small servers. The first workflow will coordinate a customer import through the public Blood ETL interface. This repository currently contains contributor rules, checks and design documents. There is no executable yet.

Read [contributor instructions](AGENTS.md), [engineering decisions](docs/engineering.md) and [verification](CONTRIBUTING.md) before implementing a feature.

## Layout

The [shared structure rules](.claude/rules/project-structure.md) define the dependency graph. Create each directory only when it has an implementation.

| Path | BloodAutomate responsibility |
| --- | --- |
| src/core | Workflow types, state transitions, limits and errors |
| src/config | Workflow plan validation and compilation |
| src/formats | Record and event encoding |
| src/transforms | Pure field selection and conditions |
| src/storage | Durable execution state and recovery |
| src/runner | Scheduling, retries, leases and checkpoints |
| src/connectors | External action adapters |
| src/cli | Composition, arguments, stdout and exit codes |
| scripts, tests | Contributor checks and integration tests |
| examples, docs | Runnable examples and contracts |
| benchmarks, experiments | Measurement tools and evidence |

[Apache License 2.0](LICENSE)
