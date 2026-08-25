---
version: 1
slug: "web-src-components-syscallexplorer-tsx"
primary_target: "web/src/components/SyscallExplorer.tsx"
related_targets: ["route:/syscalls"]
---

# 系统调用证据台 Surface Brief

## Scope and mode

- Scope: `#/syscalls`, implemented by `web/src/components/SyscallExplorer.tsx` with supporting route, shell, evidence-link, type, and style changes.
- Mode: **Operate**. This is a route-local ordinary extension of the incumbent 灵眸 visual world, not a new or replacement visual system.

## Audience, job, and task

- Audience: a local Agent operator, security reviewer, or evaluator who needs kernel-observed evidence without knowing strace or the internal event schema.
- Job: determine what the current Run's app-server process tree actually called, whether collection is healthy, which process made the call, what object/result was observed, and whether an Agent Item can be linked reliably.
- Primary task: start from capture health and time density, narrow by process or filters, scan the virtualized call list, then inspect one call's safe arguments, result, target, process identity, and association basis.

## Proof, content, and constraints

- Proof/content: explicit current-Run/process-tree scope; behavior/focused/full profile; intentional-filter counts kept separate from loss; collection health, rate, bytes and index lag; clickable density; parent-child process ordering; behavior-first and all-raw views; query controls; virtualized paging; safe detail fields; fact/strong/unassociated Agent evidence; bidirectional links; rebuildable-index boundary.
- Constraints: “all captured” means every event captured by the selected profile, never machine-wide coverage. Never expose read/write buffers, network payloads, or exec argv. Never use time proximity alone as attribution or causality. Loss, unavailable collection, partial lines, and index lag remain visible. Preserve incumbent palette, typography, geometry, Chinese copy, navigation, and interaction language without promoting route-local values into a replacement system.
- Responsive contract: desktop coordinates density plus process/list/detail panes in one evidence console. Narrow layouts move detail and process panes below the call list; mobile keeps capture health and the list readable under the incumbent five-item bottom navigation, removes secondary table columns, retains filters, and never introduces horizontal page overflow.

## Chosen direction and memorable moment

- Direction: a **local observability trace console（本地可观测追踪台）**—compact, evidence-first, and operational—rather than a generic metric dashboard or raw log dump.
- Memorable moment: the page opens on a compact behavior trajectory that states how many raw calls were filtered or rolled up; “全部原始” remains one explicit step away, and selecting a node resolves it into a safe target/result detail and Agent association tier.

## Unresolved decisions

- None are recorded for the shipped surface strategy. Machine-wide capture, multi-user tenancy, payload inspection, arbitrary SQL, or causal inference from time proximity are outside this brief and must not be inferred as commitments.
