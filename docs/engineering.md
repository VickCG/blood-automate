# BloodAutomate engineering guide

## Shared conventions

[AGENTS.md](../AGENTS.md), [CLAUDE.md](../CLAUDE.md) and both files in [.claude/rules](../.claude/rules/code-style.md) are verbatim Blood ETL instructions. Their original project name and examples describe the source repository. Here the executable is blood-automate and the namespace is automate. Apply the [same layer graph](../.claude/rules/project-structure.md) to workflow execution. Do not add ETL processing, a website or an MCP package merely because the shared rules describe them.

## 1. Architecture and ownership

Target one local executable, one scheduler process and a durable local store. Use concrete types and deterministic state transitions. Keep the runner in control of retries, cancellation, scheduling and commit order. Compose connector implementations in the CLI. A connector consumes a typed action and returns a bounded result. It cannot import runner or read arbitrary application state.

Use Blood ETL through its public CLI or a customer-provided adapter. The customer application owns access control, job registration, source evidence, review and all business database writes. The automation process owns its own execution state. An external queue and shared business database would add dependencies before the first workflow needs them.

## 2. Blood code conventions

Use the pinned toolchain, explicit effects and recoverable failures. Follow every limit in the shared code rules. Search the pinned standard library and official packages, including source, tests and limits, before implementing a capability. Pin resolved versions and measure a replacement before removing an existing mechanism.

## 3. Execution contract

Treat a durable step receipt as the workflow equivalent of a committed part. Persist intent before dispatch. Advance only after the matching result or failure record is durable. Store bounded metadata and opaque artifact handles. Keep payloads and credentials out of state, errors and logs.

A crash after dispatch can leave an unknown external outcome. Query the external receipt using the original idempotency key. Refuse unsafe retries when reconciliation is impossible. Never promise exactly-once side effects without a sink contract. Preserve compatibility with persisted state, settings, tool versions and workflow identities. Reject drift explicitly.

## 4. Acceptance tests

For a connector cover empty input, one item, exact and partial batches where applicable, malformed replies, oversized output, timeout, cancellation, cleanup, replay, refusal of unsupported operations and an ambiguous remote completion. For recovery kill before and after each commit boundary and compare durable state and external effect counts with uninterrupted execution. Include stale leases, clock jumps, disk full and competing workers.

Use synthetic data and disposable directories. Preserve stdout JSON and exit codes, version workflow and state contracts and document incompatible changes. Follow [verification instructions](../CONTRIBUTING.md).
