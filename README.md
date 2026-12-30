# blood-automate

Self-hosted workflow automation for small servers, in early development. The executable validates [workflow files](docs/workflows.md), [runs them and recovers](docs/running.md) after a crash, and calls external systems only through [registered programs](docs/actions.md). [Blood ETL](docs/blood-etl.md) is used through its public command line. [An application](docs/customer-actions.md) joins through the same programs. A [local scheduler](docs/scheduling.md) starts runs at fixed UTC intervals. [Operating one host](docs/operating.md) covers installation and incidents, and [measured limits](docs/performance.md) what one small host did.

## Build

Linux x86-64, [Blood 0.0.28](https://github.com/anomalyco/blood/releases/tag/v0.0.28) and Clang 16 or later. The executable needs only the C library at run time: no Python, Node, database server or container.

```sh
blood pkg fetch
blood build --release -o blood-automate
./blood-automate version
```

| Platform | State |
| --- | --- |
| Linux x86-64, Ubuntu 24.04 | Built and tested |
| Linux arm64 | Not built or tested |
| macOS, Windows | Not supported. Recovery reads Linux process information |

Read [contributor instructions](AGENTS.md), [engineering decisions](docs/engineering.md), [dependency survey](docs/dependencies.md) and [verification](CONTRIBUTING.md) before implementing a feature.

## Layout

The [shared structure rules](.claude/rules/project-structure.md) define the dependency graph. Create each directory only when it has an implementation.

| Path | BloodAutomate responsibility |
| --- | --- |
| src/core | Workflow types, state transitions, limits and errors |
| src/config | Workflow plan validation and compilation |
| src/transforms | Pure field selection and conditions |
| src/storage | Durable execution state and recovery |
| src/runner | Scheduling, retries, leases and checkpoints |
| src/connectors | External action adapters |
| src/cli | Composition, arguments, stdout and exit codes |
| scripts, tests | Contributor checks and integration tests |
| examples, docs | Runnable examples and contracts |
| benchmarks, experiments | Measurement tools and evidence |

[Apache License 2.0](LICENSE)
