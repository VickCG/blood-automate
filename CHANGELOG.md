# Changelog

This project follows [Semantic Versioning](https://semver.org/). Nothing has been released.

## Unreleased

### Added

- `blood-automate version` and `blood-automate help`.
- `blood-automate validate`: strict [workflow files](docs/workflows.md) with typed references and a deterministic graph.
- `run`, `inspect`, `resume`, `cancel` and `prune`: [durable runs](docs/running.md) with leases, bounded retries, asynchronous jobs and recovery that looks an interrupted request up before repeating it.
- An operator's [action registry](docs/actions.md) and the tool protocol.
- Examples and an [integration contract](docs/customer-actions.md) for an application with review and for an unrelated export.
- The `blood_etl` connector for [delivery contract 1.x](docs/blood-etl.md): an approved executable, registered jobs and a verified manifest before a step succeeds.
