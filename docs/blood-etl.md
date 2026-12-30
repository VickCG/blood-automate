# Blood ETL deliveries

The `blood_etl` connector drives the [file delivery commands](https://github.com/VickCG/blood-etl/blob/main/docs/file-exchange.md) of an installed Blood ETL executable. It uses `bundle-check`, `bundle-status` and `bundle` and nothing else: no source is imported, no private checkpoint is read and the engine works without Blood ETL when no action uses it. Contract 1.x is supported and tested against blood-etl commit 9cb4cbd. Version 2 processing policies are not supported: a version 2 job or delivery ends the step with `E_UNSUPPORTED` before anything is imported.

## Register

The operator approves one executable by its SHA-256 and names a directory of job registrations.

```yaml
version: 1
actions:
  - name: blood_etl.bundle
    connector: blood_etl
    program: /opt/blood-etl/blood-etl
    program_sha256: <sha256 of that file>
    jobs_directory: /var/lib/automation/jobs
```

A registration `jobs/<handle>.json` points to an attempt directory that already holds `job.json` and its `input/` files. The job's `directory` member must be `.` or that same path.

```json
{"version":1,"directory":"/var/lib/automation/attempts/2026-12-30","job_sha256":"<sha256 of job.json>"}
```

A registration is immutable: register a new handle for a new attempt. A workflow passes only the handle. The action has one input, `job`, and these outputs:

| Output | Value |
| --- | --- |
| `quality_status` | `pass` or `hold`, taken from the verified `quality.json` |
| `manifest_handle` | The job handle |
| `manifest_sha256` | Digest of the verified manifest |
| `run_id`, `attempt_id` | Identity from the job, matched against the delivery |
| `rejected_rows` | Rows the engine rejected |

[The example](../examples/delivery_quality/workflow.yaml) branches on `quality_status`. A held delivery is complete but not eligible: route it to a person or to another action, never to an import.

## What is checked

An exit status of 0 or 3 is not a result by itself. The step succeeds only when the report names the registered run and attempt, the manifest has the reported digest and a 1.x contract version, it was produced from the registered job, and `quality.json` matches its listed digest and reports a known status. Anything else fails the step. The connector does not verify the parts: the program that imports a delivery must still verify all of it.

## Failures and recovery

| Condition | Effect |
| --- | --- |
| `E_BINARY_DIGEST`, `E_JOB_HANDLE`, `E_JOB_UNKNOWN`, `E_JOB_CHANGED` | Failed before the engine is started |
| `E_LOCKED`, `E_IO` | Retried within the step's budget, resuming the same attempt |
| `E_SANDBOX` | Failed. It is never retried and the network filter is never disabled |
| Any other refusal code of the engine | Failed with that code |
| Timeout, signal or crash | `bundle-status` is asked first. A published attempt is verified again; an interrupted one is resumed; a running one is waited for |

Set the step's `timeout_seconds` above the longest expected run. The engine is started with an empty environment in the attempt directory, so it receives no credentials.

## Overhead

One delivery of 10,000 rows on Ubuntu 24.04, two virtual CPUs, median of ten runs ([probe](../experiments/delivery_overhead/run_probe.py), [raw result](../experiments/delivery_overhead/results.json), shared machine):

| | Milliseconds | Peak resident memory, KiB |
| --- | ---: | ---: |
| `blood-etl bundle` alone | 247 | 11,392 |
| Workflow that runs the delivery | 327 | 11,264 |
| Workflow with one built-in step | 43 | 8,704 |

The connector starts the engine three times (check, status, bundle) and commits the step. Peak memory is that of the largest single process; the automation process and the engine are resident at the same time.
