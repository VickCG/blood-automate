# Platform survey and dependency decisions

Surveyed on 2026-12-30 against Blood 0.0.25 (release archive for Linux x86-64) on Ubuntu 24.04, kernel 6.8, Clang 18.1.3. Official packages are pinned by `package.lock` to `anomalyco/blood` commit `c3b7430d145ebedb7248e0b92a86780d14c8c211`, tag `v0.0.28`. The behavior below was observed with 0.0.25.

## Selected

| Capability | Source | Supported behavior | Failures and bounds | Gap and consequence |
| --- | --- | --- | --- | --- |
| YAML | `yaml` 0.1.0 | YAML 1.2.2, several documents, anchors, tags | `yaml.Error`; `max_input_bytes`, `max_depth`, `max_nodes`, `max_decoded_bytes`; duplicate keys accepted unless disabled | The reader disables duplicate keys and refuses aliases, anchors and tags itself before it reads a value |
| Durable state | `bsqlite` 0.1.0 | SQLite 3 file format, transactions, savepoints, WAL with several writers, busy timeout | `bsqlite.Error`, including `Busy`, `Full` and `Corrupt`; values bound, never interpolated | See [storage decision](storage.md) |
| Dynamic JSON | `std.json.Value` | Object members kept in order, duplicates included; numbers keep their exact text | `std.json.Bad` | No size limit of its own: bound the bytes before parsing |
| SHA-256 | `std.crypto.sha256` | One-shot and incremental | None | The toolchain marks its cryptography unaudited. Used only to detect change and corruption, never as a signature |
| Child processes | `std.sys.spawn_io` | argv without a shell, working directory, replaced environment, own process group, timed reads of each pipe, `abort` kills the group | `std.sys.IoError` | No parent-death signal, so a restart must prove the old child is gone. While a timed read waits on one pipe, the library buffers the other, up to 128 MiB. The engine waits at most 5 ms, and only while error output is empty; after that it reads both with a zero timeout |
| Signals to a child | `extern service` over libc `kill` | `SIGTERM` to the process group before `abort` | Returns a status | `std.sys.ProcSys` cannot be provided without declaring C symbols, so the package declares `kill` |
| Watching signals | `std.sys.Signals` | `SIGINT`, `SIGTERM`, `SIGHUP`, `SIGQUIT`, `SIGUSR1`, `SIGUSR2` through `signalfd` | `std.sys.IoError` | `SIGKILL` cannot be watched; recovery must not depend on a handler |
| Clock | `std.sys.Clock` | Monotonic nanoseconds, wall-clock UTC, sleep | None | Wall time can jump; timeouts use the monotonic clock |
| Filesystem | `std.sys.Fs` | Bounded reads, `AtomicFile` with durable commit, `lock_path` and `try_lock_path` over `flock` | `std.sys.IoError` | None found |
| Cron | `schedule` 0.1.0 | Five-field expressions and next occurrence at a fixed UTC offset | `CronError` | No time zone database: only UTC is accepted |

## Rejected for now

| Capability | Candidate | Reason |
| --- | --- | --- |
| HTTP client for customer actions | `http` with `http.tls` | Its README says TLS and cryptography are early pre-alpha, unaudited and not for production. Customer actions are registered executables instead, which keeps credentials, TLS and redirects inside customer code |
| Named time zones | `time` | Not needed for the first slice. A plan with another zone is refused rather than approximated |
| File journal | Custom | [Storage decision](storage.md) |

## Evidence

[The process probe](../experiments/process_probe/results.json) measured a child that writes 314,572,800 bytes. The parent stayed at 8,992 KiB peak resident memory for stderr and 2,296 KiB for stdout while keeping 64 KiB of each. A child that ignored `SIGTERM` was killed one second later, a grandchild died with its group, and a child survived `SIGKILL` of its parent.

Upstream tests were read, not run: `std/sys/process/io_tests.blood` (19 tests, including timeout, group kill of a grandchild and large stderr), `std/sys/signals_tests.blood` (47), `std/sys/fs/lock_tests.blood` (13), `pkg/bsqlite/durability_audit_tests.blood` (13) and `pkg/bsqlite/wal_durability_tests.blood` (8).
