# Decision: embedded SQLite for durable state

Status: accepted 2026-12-30. One writer process per run, one host, one state directory.

## Decision

Keep execution state in one SQLite database written through the pinned `bsqlite` package, in WAL mode with `synchronous=FULL`. Every state transition and its event are one `BEGIN IMMEDIATE` transaction. The schema version is `PRAGMA user_version`; a newer version is refused before any write.

## Alternatives

| Alternative | Why not |
| --- | --- |
| Append-only file journal | Cheaper per commit, but it needs its own framing, torn-tail recovery, indexes for due work and expired leases, compaction, versioned migration and a lock protocol for `inspect` and `cancel` beside a running writer. Each is a recovery path to write and prove |
| System `libsqlite3` through FFI | Adds C bindings and a runtime library to a package that passed the same checks without them |
| Database server | A second service to install, secure and back up before the first workflow needs it |

## Consequences

- The file is readable with ordinary SQLite tools. The format is now part of the state contract.
- The package is young. The lockfile pins it, and [the probe](../experiments/storage_probe/run_probe.py) must pass again before any update.
- `bsqlite` is compiled into the executable and dominates release build time: about 12 minutes on two virtual CPUs from a cold cache, about 3.5 minutes afterwards.
- `synchronous=FULL` costs one `fdatasync` per transition. The runner keeps transitions per step small and never polls with writes.
- Deleting or copying the database requires its `-wal` file as well unless every connection is closed.

## Evidence

[Raw results](../experiments/storage_probe/results.json) from Ubuntu 24.04, kernel 6.8, two virtual CPUs, 3.9 GiB, with another build and test run active on the same machine, so timings are indicative only.

| Check | Observed |
| --- | --- |
| `SIGKILL` injected at each of 4 `fsync` and 5 `fdatasync` calls of five commits | No torn transaction, no lost acknowledged commit, `integrity_check` ok, writable afterwards |
| Second writer without busy timeout | `Busy` |
| Second writer with 10 s busy timeout | Acquired after the first released |
| Reader beside an open write transaction | Read the last committed state |
| Writer killed while holding the write lock | Lock released by the kernel |
| Migration from version 1, repeated, then a file marked version 9 | Migrated once, kept rows, refused the newer version |
| Read by system SQLite 3.45.1 | 20 rows, integrity ok |

| 10,000 commits of one row and one update | `bsqlite` | File journal with `fsync` per record |
| --- | ---: | ---: |
| Seconds | 124.7 | 82.5 |
| Peak resident memory, KiB | 7,952 | 2,820 |
| Bytes on disk | 139,264 | 408,894 |

Reopening the database after 10,000 commits took 61 ms. The probe executable is 5,552,544 bytes. Disk-full, read-only and corrupted states are tested with the product's storage layer, not with the probe.
