# Running and recovering workflows

```sh
blood-automate run workflow.yaml --state state --actions actions.yaml --input input.json --key 2026-12-30
blood-automate inspect RUN --state state [--text] [--values]
blood-automate resume RUN --state state --actions actions.yaml
blood-automate cancel RUN --state state
blood-automate prune --state state --keep-days 30
```

`--input` is a JSON object with one scalar for every `from: run` reference. `--key` names the request: the same key with the same workflow file and input returns the same run and dispatches nothing twice; a different workflow file or input under the same key is refused. Without `--key` every call starts a new run.

A run advances only while `run`, `resume` or [`serve`](scheduling.md) is executing. `run` and `resume` wait up to `--wait-seconds` (default 30) for retries and polls that are due later, then return with the run still `running` or `waiting`. Call `resume` again, or keep `serve` running. `--lease-seconds` (default 30) is how long a silent owner is trusted.

## Output

Every command prints one line of JSON on standard output.

```json
{"contract":1,"run_id":"…","workflow":"sample","revision":1,"status":"succeeded","cancel_requested":false,"created":true,"steps":[{"id":"send","status":"succeeded","attempt":1,"code":"","output":{"result":"done"}}]}
```

`created` appears only for `run`. Refusals print `{"contract":1,"code":"E_…","subject":"…"}`.

| Exit | Meaning |
| --- | --- |
| 0 | The command was carried out. For `run` and `resume`: succeeded, or still running or waiting |
| 1 | The run failed, was stopped or was cancelled, or the command could not complete |
| 2 | The command, a file or the state was refused |
| 3 | A step needs an operator |

`inspect` and `cancel` exit 0 whatever the run's status is.

## Looking at a run

`inspect` adds to the fields above:

| Field | Meaning |
| --- | --- |
| `created_ms`, `updated_ms`, `elapsed_ms` | Wall clock times. `elapsed_ms` stops growing when the run is finished |
| `next_wake_ms` | When the next retry or poll is due, 0 when none is |
| `current_step` | The step that needs attention, or else the first step in progress |
| `hold_reason` | The code of that step, or of the first failed or stopped step |
| `next_actions` | Which of `resume` and `cancel` make sense now. Empty when the run is finished |
| `events` | The recorded history, at most 1000 entries |
| `values_shown` | Whether step outputs are included |

`inspect` replaces every output value with `[redacted]`, so its result can be pasted into a ticket. `--values` includes them. It never prints the run input, external job handles or process identities. `run`, `resume` and `cancel` always report the values. Step ids, field names and codes are never hidden: keep customer data out of them.

`--text` prints the same information as a summary, a step table and a timeline for people. It is the only command whose standard output is not one line of JSON; do not parse it.

| Step status | Meaning |
| --- | --- |
| `pending`, `ready` | Waiting for other steps or for its turn |
| `running` | An attempt was recorded and has no durable result yet |
| `waiting` | The external system accepted the job |
| `retry_wait` | A safe retry is scheduled |
| `reconciling` | Finding out what an interrupted attempt did |
| `succeeded`, `skipped`, `failed`, `stopped`, `cancelled` | Final |
| `needs_attention` | The engine cannot continue without risking a second effect |

## After a crash or a restart

Run `resume`. The engine never starts a run again from the first step. For a step that has no durable result it:

1. waits while the program it started is still alive (`E_WORKER_ALIVE`);
2. asks the system what happened, when the action supports `lookup`;
3. performs again only after the system answers `absent`;
4. otherwise stops at `needs_attention`.

This gives at most one effect only when the external system honours `request_key`. No local database can promise exactly-once effects elsewhere.

## A step that needs attention

| Code | What to do |
| --- | --- |
| `E_OUTCOME_UNKNOWN` | The action has no `lookup`. Check the external system by hand. The engine will not repeat it; finish the remaining work outside this run or start a new one |
| `E_CANCEL_PENDING` | The run was cancelled while the external job was still going. Stop or finish the job in the external system, then `resume` |
| `E_RESULT_INVALID` | The program returned a result outside its registered fields. Fix the program, then `resume` if it supports `lookup` |
| `E_WORKER_ALIVE` | A program started by an earlier owner is still running past the step's deadline. Stop it, then `resume` |
| Any other | Fix the cause, then `resume`. It looks the request up again and never performs it before an `absent` answer |

## Cancel

`cancel` records the request. Running attempts are stopped and looked up, waiting jobs are polled once, and no new step starts. Run `resume` to settle the run when no process is executing it.

## Owners

One process executes a run at a time and holds a lease that it renews every second. A second `run` with the same key reports the run without executing it; `resume` refuses it with `E_BUSY`. After the lease expires, or when the owner process is gone, another process may take over. The former owner can no longer write: it ends with `E_LEASE_LOST`.

## State

The state directory holds `state.db` and its WAL files; see [the storage decision](storage.md). The engine creates it with mode 0700. It stores workflow files, run inputs, step outputs and safe codes, so protect it like the data it describes. Back it up with every process stopped, including the `-wal` file.

| Code | Meaning |
| --- | --- |
| `E_STATE_MISSING` | No state at this path |
| `E_STATE_VERSION` | Written by a newer release. Nothing was changed |
| `E_STATE_UNKNOWN` | A database that this product did not create. Nothing was changed |
| `E_STATE_CORRUPT` | Failed the integrity check. Nothing was changed; restore a backup |
| `E_STATE_BUSY`, `E_STATE_FULL`, `E_STATE_IO`, `E_STATE` | The database is locked, the disk is full, or it cannot be read or written. Fix the cause and `resume` |
| `E_BACKPRESSURE` | 1000 runs are unfinished. Settle or cancel some |

An earlier build cannot open a state directory that this one has upgraded; it answers `E_STATE_VERSION`. Back the directory up before upgrading if you may need to go back.

Never delete or edit the database to clear an error: it is the only record of what was already dispatched.

## Retention

`prune` removes succeeded, failed, stopped and cancelled runs that last changed more than `--keep-days` days ago (default 30). Unfinished runs and runs that need attention are never removed. Old schedule records are removed with them. A removed run forgets its `--key`, so keep runs for at least as long as a request may be repeated. Each run keeps at most 1000 events; the last one then says `events_truncated`.
