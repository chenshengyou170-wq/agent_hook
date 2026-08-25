---
version: 1
slug: "web-src-components-investigationview-tsx"
primary_target: "web/src/components/InvestigationView.tsx"
related_targets: ["route:/investigations"]
---

# 调查回放 Surface Brief

## Scope and mode

- Scope: `#/investigations`, implemented by `web/src/components/InvestigationView.tsx`.
- Mode: **Operate**. This is a route-local ordinary extension of the incumbent 灵眸 visual world, not a new or replacement visual system.

## Audience, job, and task

- Audience: a local Agent operator or evaluator investigating a recorded risk anchor, including readers who do not know the internal event model.
- Job: determine what triggered the event, which asset and outlet were involved, what was affected, and how the action ended—without exceeding the available evidence.
- Primary task: choose a risk anchor, read the case summary, test the six-stage minimal sufficient chain, replay its timing, and inspect the evidence behind any node; expand to the full graph only when needed.

## Proof, content, and constraints

- Proof/content: four evidence-bounded answers; the six-stage chain with score, confidence, and explicit missing states; a replay timeline with compressed gaps; node-level relationship evidence, file identity/version, correlation identifiers, redacted raw events, evidence gaps, and the local proof boundary.
- Constraints: never fill a missing stage, turn temporal proximity into causality, or imply access to sensitive content. Confidence and outcome must remain legible without color alone. Preserve the incumbent palette, typography, component language, and plain Chinese hierarchy without promoting their tokens into this route brief.
- Responsive contract: desktop uses risk anchors / case canvas / evidence inspector as three coordinated panes. Mobile becomes a single reading column under the incumbent bottom navigation; selecting evidence opens a dismissible, keyboard-safe drawer.

## Chosen direction and memorable moment

- Direction: an **editorial investigation dossier（编辑式调查案卷）**—dense, evidence-first, and sequential—rather than a generic dashboard assembled from interchangeable cards.
- Memorable moment: selecting or replaying one of the six chain stages moves the reader through time and opens the exact supporting evidence, keeping the conclusion, chronology, and proof in one coordinated reading flow.

## Unresolved decisions

- None are recorded for the shipped surface strategy. Filtering, annotation, export, or collaboration are outside this brief and must not be inferred as commitments.
