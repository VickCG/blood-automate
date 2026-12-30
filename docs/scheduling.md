# Scheduling

`serve` is a single local process that starts runs on a timer and continues the runs that are due. It opens no network port. Every other command keeps working without it.

```sh
blood-automate serve serve.yaml --state state
blood-automate schedule --state state
```

## Service file

```yaml
version: 1
workflows:
  - workflow: deliveries/workflow.yaml
    actions: deliveries/actions.yaml
    input: deliveries/input.json
connections:
  warehouse: 2
```

| Field | Rule |
| --- | --- |
| `version` | The integer `1` |
| `workflows` | 1 to 1000 entries with unique workflow ids, in a file of at most 64 KiB |
| `workflow` | A [workflow file](workflows.md). `actions` and `input` are optional. Relative paths are resolved against the directory of the service file |
| `connections` | How many runs may use a connection at once, 1 to 8. A connection that is not listed allows 1 |

The files are read and checked when `serve` starts. A workflow, registry or input that `run` would refuse stops the start before the state directory is touched. Restart `serve` after changing one of them. A run keeps the workflow revision it started with; later instants use the new one.

`serve` drives only the runs of the workflows it lists, including those started by hand with `run`.

Every run that a timer starts gets the same input file. The instant is not passed to any step, so a job that needs its period in the input has to be started with `run` by whoever knows the period.

## Triggers

```yaml
trigger:
  type: interval
  every_seconds: 3600
  offset_seconds: 900
  max_lateness_seconds: 600
```

| Field | Rule |
| --- | --- |
| `every_seconds` | 1 to 31622400 |
| `offset_seconds` | 0 to `every_seconds - 1`, default 0 |
| `max_lateness_seconds` | 1 to 31622400, default `every_seconds` |
| `timezone` | Only `UTC` is accepted. Anything else is refused with `E_PLAN_TIMEZONE` |

Instants are `offset_seconds` plus whole multiples of `every_seconds`, counted from 1970-01-01T00:00:00Z. The host timezone is never used, so daylight saving time changes nothing. There is no calendar or cron syntax.

Each instant is recorded at most once, together with its run, in one transaction:

| Disposition | Meaning |
| --- | --- |
| `started` | A run was created. Its request key is `schedule:` followed by the instant in milliseconds |
| `skipped_overlap` | The workflow still had an unfinished run, including one that needs attention |
| `missed` | No run was started. `missed` counts the instants this record stands for |
| `refused` | 1000 runs are already unfinished |

After downtime, or when the host clock jumps forward, at most one run starts: for the latest instant, if it is no more than `max_lateness_seconds` old. The earlier instants become one `missed` record. When the clock moves backwards nothing is due until it passes the next stored instant again. Changing any trigger field starts from the next instant after the restart; nothing is replayed.

`schedule` prints the next instant of each workflow and the 50 latest records.

## Concurrency

`serve` executes runs in child processes of the same executable, at most `--workers` of them (1 to 8, default 1). A child executes only the steps that use one connection and then exits, so a connection limit holds for every step. The connection is the `connection` field of the [action](actions.md), `default` when it has none.

A long synchronous step occupies a worker until it ends. An asynchronous action does not: its child exits between polls. Raise `--workers` only after checking the memory of the workers and of the programs they start. Runs are offered to workers in the order in which they last made progress.

A run whose last result was saved just before a crash is given to a child that only records the run's status; it repeats nothing. A run that another process is executing is left alone. A child that fails, for example with `E_ADAPTER_DRIFT` after a registry change, leaves its message on standard error and the run is offered again after 30 seconds.

A run that needs attention is never retried by `serve`. Use [`resume`](running.md).

## Stopping

`SIGTERM` or `SIGINT` stops new instants and new work. Running children get `--drain-seconds` (default 30) to finish; a second signal ends the wait. Children that are still running are killed and their steps are recovered like any [interrupted attempt](running.md#after-a-crash-or-a-restart). `serve` then prints one line:

```json
{"contract":1,"status":"stopped","dispatched":12,"occurrences":12,"aborted":0}
```

Only one `serve` can use a state directory. A second one is refused with `E_BUSY`. If the host or the process dies, start it again; nothing else is needed. Use a system service manager to keep it running.
