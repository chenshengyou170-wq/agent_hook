---
version: 1
slug: "web-src-components-harnessmonitor-tsx"
primary_target: "web/src/components/HarnessMonitor.tsx"
related_targets: ["route:/harness"]
---

# Harness 监控 Surface Brief

## Scope and mode

- Scope: `#/harness`, implemented by `web/src/components/HarnessMonitor.tsx` inside the incumbent product shell.
- Mode: **Operate**. This is a route-local ordinary extension of the incumbent 灵眸 visual world, not a new or replacement visual system.

## Audience, job, and task

- Audience: a local operator or evaluator who needs to inspect Harness telemetry without reading raw evidence files or learning the internal event schema first.
- Job: verify that Codex Harness telemetry is arriving, understand which internal operations are active, and compare Harness self-report with independent current-Run evidence.
- Primary task: confirm collection health, compare the four evidence-layer aggregates, inspect operation distribution and collection boundaries, then scan the newest trace-safe records.

## Proof, content, and constraints

- Proof/content: current-Run collection state and summary metrics; protocol JSONL, sanitized OTEL JSONL, OS-audit, and filesystem-observer aggregates; internal-operation counts and durations; collector scope, content-capture and known-loss state; recent sanitized Trace rows; and an explicit proof-boundary note.
- Constraints: the four layers are parallel aggregates for the same current Run, not row-level correlation or a causal chain. Never imply tamper resistance, or expose prompts, tool arguments, tool output, credentials, or hidden reasoning. Failed, disabled, unavailable, unknown, missing, and degraded states remain explicit in words. Preserve the incumbent palette, typography, geometry, navigation, and interaction language without promoting route-local values into the global design system.
- Responsive contract: desktop uses a wide collection-health signal, a four-column evidence comparison, an operation/boundary split, and a trace ledger. Narrow layouts progressively stack those regions; mobile becomes one reading column under the incumbent bottom navigation, turns Trace rows into compact record blocks, retains 44px controls, and introduces no horizontal page overflow.

## Chosen direction and memorable moment

- Direction: a **current-Run evidence comparator（当前运行证据对照台）**—calm, operational, and explicit about evidence coverage—rather than a generic telemetry dashboard or raw log viewer.
- Memorable moment: the collection-health signal resolves into four parallel evidence layers, placing Harness self-report beside independent OS and workspace coverage while stating plainly that the rows are not exactly linked.

## Unresolved decisions

- None are recorded for the shipped surface strategy. Exact internal-Trace-to-Agent-item correlation requires stronger stable identifiers and is outside this route's current claims.
