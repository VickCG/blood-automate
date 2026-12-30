# Changelog

This project follows [Semantic Versioning](https://semver.org/). Nothing has been released.

## Unreleased

### Added

- An [example](docs/customer-actions.md#evidence-before-publication) that collects evidence for unresolved records, waits for one authorized decision, evaluates once more and publishes at most once.
- `blood-automate version` and `blood-automate help`.
- `blood-automate validate`: strict [workflow files](docs/workflows.md) with typed references and a deterministic graph.
- `run`, `inspect`, `resume`, `cancel` and `prune`: [durable runs](docs/running.md) with leases, bounded retries, asynchronous jobs and recovery that looks an interrupted request up before repeating it.
- `inspect` shows the current step, the hold reason, the next wake, the permitted actions and the timeline, as JSON or with `--text`. Output values are hidden unless `--values` is given.
- `serve` and `schedule`: a [local scheduler](docs/scheduling.md) with fixed UTC intervals, one record per instant, overlap skipping, bounded catch-up and per-connection limits.
- State version 2, which adds the schedule records to a version 1 directory on first open. An earlier build refuses the upgraded directory.
- An operator's [action registry](docs/actions.md) and the tool protocol.
- Examples and an [integration contract](docs/customer-actions.md) for an application with review and for an unrelated export.
- The `blood_etl` connector for [delivery contract 1.x](docs/blood-etl.md): an approved executable, registered jobs and a verified manifest before a step succeeds.
