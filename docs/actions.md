# Actions

A workflow names actions. It never carries a program, an argument or a URL: those come from a registry file that the operator writes and passes with `--actions`. A registry is a YAML document with the same limits as a [workflow file](workflows.md).

```yaml
version: 1
actions:
  - name: catalog.publish
    connector: tool
    program: /usr/bin/python3
    arguments: [/opt/automation/publish.py]
    mode: async
    lookup: true
    poll_seconds: 30
    input:
      release: string
    output:
      result: {type: string, values: [published, rejected]}
```

| Field | Rule |
| --- | --- |
| `name` | A name, unique in the registry. `local.record` is built in and cannot be redefined |
| `connector` | `tool`, or [`blood_etl`](blood-etl.md) with its own fields |
| `program` | An absolute path, run without a shell |
| `arguments` | At most 32 fixed strings |
| `mode` | `sync` (default) or `async`. Only an `async` action may answer `accepted` |
| `lookup` | `true` when the program can tell what became of an earlier request. Default `false` |
| `poll_seconds` | 1 to 3600, default 5, the delay between polls of an accepted job |
| `connection` | A name for the external system, default `default` |
| `input`, `output` | Field name to `string`, `integer`, `boolean` or `any`, or `{type, values}` to limit a string |

Keep the registry writable only by the operator. It decides which programs run.

## Tool protocol

The program runs with an empty environment and `/` as its working directory. It reads one JSON object from standard input and writes one to standard output.

```json
{"protocol":1,"operation":"perform","action":"catalog.publish","request_key":"<run>.<step>","handle":"","attempt":1,"input":{"release":"r7"}}
```

```json
{"protocol":1,"status":"accepted","handle":"job-42","code":"","output":{}}
```

| `operation` | Meaning |
| --- | --- |
| `perform` | Do the work once for `request_key` |
| `poll` | Report on the job named by `handle` |
| `lookup` | Report what became of `request_key`. Change nothing |

| `status` | Meaning | Effect on the step |
| --- | --- | --- |
| `succeeded` | Done; `output` matches the registered fields | succeeded |
| `accepted`, `pending` | Still running; give a `handle` | waiting |
| `retryable` | Failed, and it is certain that nothing happened | retried within its budget |
| `failed` | Failed for good | failed |
| `denied` | A person or policy said no | stopped |
| `absent` | No record of the request | after `lookup`: safe to perform again |
| `unknown` | Cannot tell | looked up, or left to an operator |

`request_key` is the same on every attempt of one step of one run. The receiving system must use it to refuse a second effect: the engine cannot do that for it. Answer `retryable` only when nothing happened.

`code` is optional and has the form `E_NAME`. `E_PERMISSION`, `E_POLICY`, `E_SIGNATURE` and `E_SANDBOX` are never retried. `handle` is a name of at most 64 bytes.

A program that times out, is stopped, exits non-zero, writes more than 64 KiB or writes anything else is treated as `unknown`, not as a failure: it may have done the work. A program that cannot be started is `retryable`. Standard error is drained and never stored.

## Stopping

On timeout or cancellation the engine sends `SIGTERM` to the program's process group, waits two seconds, then kills the program. A program that leaves other processes behind is responsible for them.
