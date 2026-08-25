# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users are people running or evaluating a local Codex coding Agent who need to understand, during the task rather than after it, whether the Agent is behaving safely. The first app surface must also be legible to a non-specialist observer who has not learned CodexScope's internal event model.

The commercial buyer or operator role has not yet been narrowed beyond this local single-user workflow; future work must not invent enterprise roles, customer claims, or deployment scale.

## Product Purpose

灵眸 turns a local Agent run into an understandable, controllable security session. It shows what the Agent is doing, connects actions to process, file, network, and policy evidence, asks for approval when human judgment is needed, and blocks supported high-confidence actions before execution.

Success for the desktop app means a user can open it, choose a workspace, start protection without composing terminal commands, and immediately answer three questions: whether the session is protected, what the Agent is doing now, and what 灵眸 has reviewed or blocked.

## Positioning

灵眸 combines a live Agent workbench with deterministic pre-execution policy decisions and cross-layer local evidence. The security decision, the original Agent action, and the process/file/network observations remain connected rather than appearing as unrelated alerts.

## Operating Context

- The product runs locally around a Codex `app-server` session.
- A CodexScope monitor owns the private Unix-socket gateway, evidence capture, and deterministic policy gate.
- The workbench connects through a loopback-only HTTP and WebSocket service; the renderer does not receive the private gateway socket.
- Users submit or steer an Agent task, review approvals, inspect blocked actions and evidence, and finalize a local report when the session ends.
- The current acceptance scenarios use local fixtures, fake credentials, and reserved `.invalid` domains.

## Capabilities and Constraints

- Supported today: prompts, live Agent messages and plans, command/tool/file events, steer, stop, approval, deterministic hard blocking, ordered replay, local privacy redaction, and thread resume.
- Generic security policies, payment-secret protection, and the local takeaway duplicate-order policy use the same workbench decision and evidence path.
- Enforce mode requires an interactive approval policy and only blocks actions that reach a real pre-execution decision point.
- The current product is local and single-user. It does not claim multi-user, remote-machine, cloud-control-plane, or real consumer-platform integrations.
- The app must preserve the distinction between implemented code, local or simulated tests, real upstream acceptance, and external capability limits.
- Hidden chain-of-thought is not a product capability and must not be implied by interface copy.

## Brand Commitments

- Product name: 灵眸.
- The app should read immediately as an Agent security and protection product, with the direct status legibility of a desktop security center such as 360; it must not copy another product's brand, layout, icons, or claims.
- Product language is plain Chinese first: state the safety outcome, affected action, reason, and recovery before exposing protocol or syscall detail.
- Existing factual names, policy identifiers, evidence sources, and privacy promises remain authoritative.

## Evidence on Hand

- Product and protocol contract: `doc/LINGMOU_WORKBENCH.md`.
- Real upstream acceptance record: `doc/REAL_LINGMOU_WORKBENCH_ACCEPTANCE.md`.
- Current product fact pack and screenshots: `presentation/product_fact_pack_20260811/`.
- Payment-key safety demonstration: `demo/payment-key-leak/`.
- Local takeaway duplicate-order simulation: `demo/takeaway-duplicate-order/`.
- Automated workbench, policy, and business-policy tests: `tests/test_workbench.py`, `tests/test_security_policy.py`, and `tests/test_business_policy.py`.

No customer testimonials, production deployment metrics, paid-platform integrations, or independent benchmark claims are confirmed; future surfaces must not fabricate them.

## Product Principles

1. Lead with the safety state; reveal protocol detail on demand.
2. Keep every warning attached to the Agent action and evidence that caused it.
3. Make protection controls deterministic, visible, and honest about their boundary.
4. Default to local processing, credential redaction, and least renderer privilege.
5. Let a user start and finish a protected session without memorizing terminal commands.

## Accessibility & Inclusion

Critical state must never rely on color alone. The desktop workflow must support keyboard navigation, visible focus, reduced motion, readable Chinese text, and clear labels for safe, review, blocked, disconnected, and unavailable states.
