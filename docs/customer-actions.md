# Integrating an application

An application joins a workflow through [registered programs](actions.md). The engine knows none of its names: the same engine runs [an import with review](../examples/customer_import/workflow.yaml) and [a nightly inventory export](../examples/inventory_export/workflow.yaml).

The application keeps what is its own: access control, the job queue, source evidence, review decisions and every write to its database. The engine keeps only the state of each run.

## Import contract, version 1

This is the contract the example is tested with, against [a synthetic application](../tests/fake_customer.py). Confirm the real routes, identities and permissions before connecting one. Identifiers are opaque names; no path or record crosses the boundary.

| Action | Input | Output | Refusals |
| --- | --- | --- | --- |
| `customer.crawl` (async) | `source`, `period` | `evidence` | `denied` without permission, `failed` |
| `customer.prepare_delivery` | `evidence`, `expected_revision` | `job`, a registered [delivery job](blood-etl.md) | |
| `customer.import` | `delivery`, `digest`, `expected_revision` | `disposition` `published` or `hold`, `receipt` | `denied` without permission, `failed` on a wrong digest |
| `customer.review` (async) | `delivery`, `digest`, `period` | `authorization` | `denied` with `E_REVIEW_DENIED` or `E_REVIEW_EXPIRED` |
| `customer.import_approved` | as `import`, plus `authorization` | as `import` | also `denied` with `E_APPROVAL_REVOKED` |
| `customer.notify` | `receipt` | `notice` | `retryable` |

Rules the application must keep:

1. Every action is idempotent by `request_key` and answers `lookup` from what it committed. `absent` means that nothing happened.
2. Never start a crawler outside the application's own queue.
3. Verify the delivery again, including its parts, before writing. Recompute eligibility; a branch in a workflow is not permission.
4. Publish only when the current revision is the expected one. Otherwise answer `hold`, which asks for a review.
5. Bind an authorization to one delivery digest and one period, and check it again at import.
6. A held delivery closes nothing and publishes nothing.

The application decides who may start a run and owns the schedule that starts it. Use one `--key` for each occurrence, for example `<source>:<period>`, so a repeated start returns the same run.

A run waits for a review until the step's `deadline_seconds`, at most seven days, and then stops. Call `resume` from a timer while runs are waiting.

## Evidence before publication

[This example](../examples/evidence_review/workflow.yaml) is tested against [a synthetic application](../tests/fake_evidence.py), including termination of the engine around the evidence step and after a publication. A workflow passes opaque handles only. The application resolves a batch to its tenant, sources and permissions from its own registration.

| Action | Input | Output |
| --- | --- | --- |
| `evidence.prepare` | `source`, `period` | `state` `clear` or `unresolved`, `batch`, `delivery`, `digest` |
| `evidence.crawl` (async) | `batch` | `disposition`, `results`, `recommendations_sha256` and counts |
| `evidence.review` (async) | `results`, `digest` | `authorization` |
| `evidence.reprocess` | `delivery`, `authorization` | `readiness` `pass` or `hold`, `delivery`, `digest` |
| `evidence.import` | `delivery`, `digest` | `disposition` `published` or `hold`, `receipt` |
| `evidence.escalate`, `evidence.notify` | `delivery` or `receipt` | `notice` |

There is one re-evaluation. A delivery that is still held is escalated to a person and is neither imported nor announced as published. External reads are not exactly once: a process that stops before a capture is stored reads that page again. The application keeps the count of reads and of committed writes apart.

The `blood_etl` connector still refuses version 2 jobs. An application that processes them does so behind `evidence.prepare` and `evidence.reprocess`, verifies the manifest and every part itself, and must not also register the same job with the connector.

## Moving one source

Plan this with the application's owner. Nothing here has been run against a production system.

1. Run the workflow for the source against a copy or a test system, and compare its deliveries with those of the current process for several periods.
2. Stop the old scheduler from creating new work for this source. Wait until no job it claimed is outstanding.
3. Record the cutover instant and the current canonical revision.
4. Start the new occurrences from the next period, one at a time. Keep the other sources where they are.

To roll back:

1. Stop starting runs for the source.
2. Settle every unfinished run: `inspect` it, then let it finish or `cancel` and `resume` it. Resolve every `needs_attention` step against the application's receipts.
3. Account for each period accepted since the cutover: published, held, denied or not started.
4. Re-enable the old scheduler from the first period that is not accounted for. Never enable both.
