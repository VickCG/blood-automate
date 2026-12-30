# Operating one host

A walkthrough from an empty Linux host to a scheduled workflow, and what to do when something fails. Details are in [running](running.md), [scheduling](scheduling.md), [actions](actions.md) and [Blood ETL](blood-etl.md).

## Install

1. [Build](../README.md#build) the executable and copy it to `/usr/local/bin/blood-automate`. It needs no other service.
2. Create a user that only runs automation. It needs the programs in the registry and nothing else.
3. Create the directories:

| Path | Holds | Who writes it |
| --- | --- | --- |
| `/etc/automation` | Service file, workflows, registries, inputs | The operator |
| `/var/lib/automation/state` | Run state, mode 0700 | The engine only |
| `/var/lib/automation/jobs` | Registered delivery jobs, when Blood ETL is used | The application |

## Set up a workflow

Start from an [example](../examples). Replace each `program` path and, for `blood_etl`, the executable's SHA-256.

```sh
blood-automate validate workflow.yaml --actions actions.yaml
blood-automate run workflow.yaml --state /var/lib/automation/state \
    --actions actions.yaml --input input.json --key first-trial
blood-automate inspect RUN --state /var/lib/automation/state --text
```

Run it by hand against a test system until every branch you rely on has happened once: success, hold, refusal and a repeated `--key`. Then list it in a [service file](scheduling.md) and start the scheduler under a service manager, for example:

```ini
[Service]
User=automation
ExecStart=/usr/local/bin/blood-automate serve /etc/automation/serve.yaml --state /var/lib/automation/state
Restart=always
TimeoutStopSec=60
```

Keep `TimeoutStopSec` above `--drain-seconds`.

## What is supported

| Connector | Status |
| --- | --- |
| `local.record` | Supported. No external effect |
| `tool`, protocol 1 | Supported. The safety of a retry depends on the program honoring `request_key` and `lookup` |
| `blood_etl`, delivery contract 1.x | Supported with an approved executable. Tested against the build pinned in the CI workflow |
| Anything else, including HTTP, webhooks and delivery contract 2 | Not available |

The engine opens no network port and sends no telemetry. Only the programs in the registry reach other systems.

## When something fails

Look first: `inspect RUN --text` shows the step, the code, what is allowed and the timeline.

| What you see | What to do |
| --- | --- |
| The host restarted or the scheduler was killed | Start `serve` again. Interrupted steps are looked up before anything is repeated |
| `needs_attention` | Follow [the table of codes](running.md#a-step-that-needs-attention). Check the external system before `resume` |
| `waiting` for a review for too long | Ask the reviewer. The step stops at its deadline and nothing is published |
| `skipped_overlap` in `schedule` | The previous run is unfinished. Inspect it |
| `E_ADAPTER_DRIFT` | The registry changed under an unfinished run. Restore the registry it started with, or `cancel` the run and start a new one |
| `E_STATE_FULL`, `E_STATE_IO` | Free space or repair the disk, then start `serve` again. Never delete `state.db` |
| `E_STATE_CORRUPT` | Stop. Restore the latest backup, then compare the external systems' receipts with the restored history before starting |

## Backup, upgrade and rollback

Stop `serve`, make sure no `blood-automate` process is left, and copy the whole state directory, including the `-wal` file. A restored copy is older than the external systems: their receipts decide what already happened.

Back the state up before an upgrade. A newer release may upgrade the state in place; an older release then refuses it with `E_STATE_VERSION`. To roll back, restore the backup together with the old executable, and account for every run that happened in between.

Run `prune` from a timer. Keep runs for at least as long as a request may be repeated.
