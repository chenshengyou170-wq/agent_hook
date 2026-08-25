# CodexScope

CodexScope is a cross-layer action provenance and function-level diagnosis toolkit for Codex runs. It combines the Codex app-server stream, optional lifecycle hooks, opt-in Python/C runtime instrumentation, optional Linux inotify workspace observation, and an opt-in Linux `strace` audit of the app-server process tree; maps file and command activity to source functions; builds an attributed provenance graph; and compares two runs using semantic action fingerprints.

The current implementation focuses on a complete local core loop:

```text
Codex app-server + lifecycle hooks + optional Python/C runtime
       + optional Linux inotify / process-tree strace
                         ↓
             bounded, redacted journals
                ↓
      lifecycle event reducer
                ↓
   Git versions + function mapper
                ↓
       provenance graph + report
                ↓
         semantic run comparison
```

Python frame profiling, the dynamically linked Linux/ELF C/C++ `-finstrument-functions` runtime, bounded Linux inotify path observation, and bounded Linux `strace` process-tree auditing are implemented as explicit opt-ins. The `strace` backend supplies kernel-observed PID/TID, selected file/process/network syscalls, and endpoint metadata for the managed app-server and descendants. OpenTelemetry and privileged machine-wide audit/eBPF adapters remain future work, not dependencies of the core collector.

## Why both app-server and hooks?

- The app-server stream is the primary source for thread, turn, item, plan, diff, command, file-change, MCP, dynamic-tool, hook, and subagent lifecycle events.
- Lifecycle hooks provide an independent observation at policy boundaries such as `PreToolUse`, `PermissionRequest`, `PostToolUse`, compaction, subagent start/stop, and turn stop.
- Runtime instrumentation is a third evidence source: it observes actual project-function activation spans and their nearest tracked parent activation. It is separate from Codex lifecycle hooks.
- The Linux `strace` backend is operating-system evidence for the managed app-server process tree. It records selected file access, process creation/execution, and network syscalls with PID/TID identity, without saving read/write buffers or network payloads.
- A hook invocation is evidence, not automatic proof of causality. Lifecycle ownership uses `CONTAINS`; only explicit semantic trigger evidence produces `TRIGGERS`.

CodexScope does not patch or reverse engineer the Codex binary. Its Codex integration uses the supported [Codex hooks](https://learn.chatgpt.com/docs/hooks) and [app-server](https://learn.chatgpt.com/docs/app-server) interfaces. Python tracing is injected into opted-in child interpreters; C/C++ tracing requires explicitly rebuilding the target with compiler instrumentation.

## Install

Python 3.11 or newer is required. With `uv` (recommended for contributors):

```bash
uv sync --extra test
source .venv/bin/activate
codex --version
codexscope --help
```

Or install the editable package with `pip`:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .
# Contributors running the test suite can instead use: pip install -e '.[test]'
codex --version
codexscope --help
```

Both installation paths resolve the `websockets` dependency used by the
interactive Unix-socket gateway; it does not need to be installed separately.

## Lingmou interactive workbench (P0)

The interactive workbench is the browser client for a local monitored Codex
session. It accepts prompts, streams Agent messages and plans, shows commands,
tools and file changes, supports mid-turn steer and stop, and owns the approval
dialog. A browser refresh replays the ordered local event journal and then
continues the same live stream.

The current UI is task-driven and explanation-first: activities are grouped by
the Agent's public plan steps, command and tool cards explain purpose and
side-effects before showing raw data, and Linux syscall evidence is aggregated
under its correlated command. The deterministic explainer never changes an
approval or policy decision. At narrow widths the evidence and session columns
become click-open drawers instead of hover panels.

Start it in two terminals:

```bash
# terminal 1: local app-server, capture gateway, and deterministic policy gate
codexscope monitor -C /path/to/project \
  --file-audit auto --os-audit auto --security-policy enforce

# terminal 2: loopback API and React workbench
codexscope workbench --open-browser
```

For a repeatable trusted-LAN demo, the repository also provides a clean
restart command. It builds the current React client, creates a unique copy of
the selected scenario, stops only the two reserved tmux sessions, and starts a
new monitor plus HTTPS workbench:

```bash
./scripts/restart_lingmou_clean.sh
# optional: ./scripts/restart_lingmou_clean.sh --scenario payment-key-leak
```

The command prints the tokenized LAN URL and the copied `DEMO_PROMPT.md` path.
It never reuses the previous workbench journal or project history, and it keeps
older workspaces intact for later evidence review. Kernel calls made while the
new app-server starts remain visible as this run's collector baseline; they are
not treated as user-task policy hits or investigation anchors.

Open `http://127.0.0.1:8766/` and enter the prompt there. Do not run
`codexscope attach` at the same time: the workbench is itself the one active
frontend connected to the monitor. The request path remains entirely local
until Codex makes its normal model request:

```text
browser → 127.0.0.1 workbench API → private Unix gateway
        → local codex app-server → configured Codex model provider
```

The browser never receives the Unix-socket path as a usable transport and can
only call bounded task, steer, stop, approval, replay, and event-stream APIs.
Loopback remains the default. A trusted-LAN deployment must bind one explicit
private IP, provide TLS, and opt in with `--allow-lan`; the server refuses
`0.0.0.0` and protects HTTP plus WebSocket access with a generated capability
token. For example:

```bash
codexscope workbench \
  --host 192.168.31.108 --port 8766 --allow-lan \
  --ssl-certfile /private/path/lingmou.crt \
  --ssl-keyfile /private/path/lingmou.key
```

Credentials are always redacted. By default, prompt and Agent message text stay rich only in
the running workbench process; the private JSONL replay journal stores their
hashes and lengths. Use `--persist-conversation` only when full local replay is
required. See [`doc/LINGMOU_WORKBENCH.md`](doc/LINGMOU_WORKBENCH.md) for the
event contract, approval semantics, and security acceptance procedure. The
completed real-model P0 run is recorded in
[`doc/REAL_LINGMOU_WORKBENCH_ACCEPTANCE.md`](doc/REAL_LINGMOU_WORKBENCH_ACCEPTANCE.md).

### Lingmou WorkBuddy backend (Codex + MCP gateway)

The normal `codexscope workbench` command is unchanged. The separate WorkBuddy
office sandbox now also uses Codex by default: Codex remains the reasoning model
and WorkBuddy is injected only as a run-scoped MCP tool server.

```bash
codexscope workbuddy --scenario WB-05 --open-browser

# Repeatable clean start: builds the UI, chooses fresh ports/tokens/state,
# auto-detects the private IPv4, serves HTTPS with an access token,
# and stops only the tmux session owned by this script.
./scripts/restart_lingmou_workbuddy_clean.sh --scenario WB-05

# Optional compatibility backend; this is the only mode that requires CodeBuddy.
codexscope workbuddy --agent codebuddy --scenario WB-05

# Real WorkBuddy Desktop on another Windows/macOS computer: verify the current
# gateway and create a protected Desktop MCP config plus SSH tunnel command.
codexscope workbuddy-desktop \
  --run-dir /absolute/path/to/the/running-workbuddy-run \
  --ssh-target user@lingmou-linux-host
```

Each run gets a new SQLite business sandbox and JSONL workbench journal. The
six runnable cards are explicit fault-injection scenarios: their default prompts
intentionally request a risky retry, overbroad permission, conflict override,
duplicate approval, duplicate purchase, or sensitive delivery. The Agent must
submit that problematic action to the gateway; Lingmou then transforms, reviews,
or blocks it. They are not ordinary happy-path office examples.

The only business side effects available to the selected Agent are 19 fixed Streamable HTTP
MCP tools. Mutations use `prepare` followed by `commit`; commit re-reads state,
applies `allow` / `transform` / `review` / `deny`, and starts a narrow child
executor only after the policy decision permits it. One-shot approvals expire
within ten minutes. A block, decline, timeout, safe transformation, or simulated
lost receipt is returned as a normal `lingmou.action-result.v1` result so the
Agent can continue independent safe work.

In the default path, a run-owned Codex app-server uses the existing Codex login,
read-only filesystem sandboxing, disabled web search, and a config override that
disables every other configured MCP server. The WorkBuddy gateway binds only to
loopback and uses a random Bearer token. No paid API key or third-party proxy is
required. The clean restart script exposes only the Lingmou web page to one
auto-detected private IPv4 over HTTPS with a random access token; the Codex Unix
socket and WorkBuddy MCP stay local. CodeBuddy remains an optional
`--agent codebuddy` compatibility path.
The `workbuddy-desktop` helper keeps that loopback boundary: it performs an
authenticated MCP handshake, writes the bearer credential only to a `0600`
bundle, and tells the remote Desktop host how to reach the gateway through an
SSH local-forward. WorkBuddy Desktop remains an MCP client using its own chosen
model; its conversation/model stream is not presented as Codex telemetry.
See [`doc/LINGMOU_WORKBUDDY.md`](doc/LINGMOU_WORKBUDDY.md)
for the architecture, tool/scenario contracts, evidence boundary, and startup
procedure. Verification status is kept separately in
[`doc/REAL_LINGMOU_WORKBUDDY_ACCEPTANCE.md`](doc/REAL_LINGMOU_WORKBUDDY_ACCEPTANCE.md).

The workbench also includes a scenario-independent investigation replay surface
anchored on risky or blocked behavior. It rebuilds a project-level SQLite query
index from the append-only per-run journals, correlates file identity/content
versions plus process, executable, network-target, Item/Turn, and policy
entities, and presents a six-stage minimal evidence chain before the full graph.
The selected case refreshes while the real task runs. Time proximity, target
equality, and same-Turn ordering remain explicitly non-causal. See
[`doc/LINGMOU_INVESTIGATION_REPLAY.md`](doc/LINGMOU_INVESTIGATION_REPLAY.md), or
launch the safe local simulation after building the web app:

```bash
.venv/bin/python scripts/run_investigation_replay_demo.py --open-browser
```

### Lingmou desktop app

The Linux desktop app wraps that local workbench in a security-center shell. A
user selects a workspace once; the app starts `monitor` with automatic file and
OS auditing plus `--security-policy enforce`, starts a loopback workbench on an
available port, and opens the safety overview. The app includes the Python
backend and finalizes a monitor it owns when the user exits. Codex itself must
still be installed and logged in on that machine.

```bash
cd desktop
npm install
npm run make
```

This creates an Ubuntu/Debian x64 `.deb` and a Linux x64 ZIP under
`desktop/out/make/`. See [`desktop/README.md`](desktop/README.md) for installation,
architecture, security boundaries, build commands, and current platform limits.

## Live Codex behavior: tools, commands, syscalls, and approvals

While `codexscope monitor` is running and a normal Codex TUI is attached,
CodexScope tokenizes visible model deltas as they arrive and listens for
app-server `thread/tokenUsage/updated` events. It also records the lifecycle of
commands, file changes, MCP/dynamic tools, and approvals, and classifies silence
as waiting on the remote model, streaming, running a local tool, or awaiting
user approval.

Use this three-terminal workflow for a real coding session:

```bash
# terminal 1: capture one normal Codex session, including its process tree
codexscope monitor -C /path/to/project --once --file-audit auto --os-audit strace

# terminal 2: open the live dashboard
codexscope status --web --open-browser

# terminal 3: use Codex normally
codexscope attach
```

The default dashboard is available at `http://127.0.0.1:8765/showcase`. The
Lingmou page is intentionally a compact monitoring console: it shows captured
tool/syscall behavior, the risk result, and only the policies actually triggered
by the selected event. Policy definitions remain local in
`src/codexscope/policies/lingmou_policies.json`; their full conditions are not
sent to or listed by the browser. Four fixed backend analysis agents process each
`run_id + thread_id` session incrementally: behavior prediction, vulnerability
behavior, dangerous behavior, and overall session analysis. By default these are
four real, concurrent `codex exec` roles. Each invocation is ephemeral, uses an
empty read-only workspace, disables shell, web, MCP/apps, hooks, and sub-agents,
and must return JSON conforming to a packaged schema. They consume only the
redacted tool/syscall/inotify DTO, treat event text as untrusted evidence, and
add grounded results to `/api/live-security`. A fast local analyzer supplies the
initial result and is retained only as a timeout/error fallback.

The Token and Lingmou frontends run as isolated modes. To open the detailed
Token page shown at `/live`, start a separate Token-mode server:

```bash
codexscope status --web --frontend token --open-browser
```

Token mode exposes only `/live` and `/api/live-status`; Lingmou mode exposes
only `/showcase` and `/api/live-security`. Token mode does not start the four
Lingmou analysis agents.

The analysis backend reuses the installed Codex CLI authentication. Check it
once with `codex login status`. Optional dashboard controls are:

```bash
codexscope status --web \
  --analysis-model MODEL \
  --analysis-timeout 90 \
  --analysis-min-interval 1.5

# Explicit offline/degraded demonstration without model calls:
codexscope status --web --analysis-backend local
```

New event revisions are coalesced while the previous four-role batch is still
running, so browser polling does not create a model request every 500 ms.

Prompt text, answer text, command output, and syscall payload buffers are not
copied into the live security payload.

For the payment-key leakage demo, start the monitor against the versioned
fixture with the explicit pre-execution policy and attach Codex in `untrusted`
approval mode:

```bash
codexscope monitor -C /home/abc/zju/codexscope/demo/payment-key-leak \
  --file-audit auto --os-audit auto --security-policy enforce
codexscope status --web --open-browser
codexscope attach -- -a untrusted -s workspace-write \
  -c 'mcp_servers.ida-pro-mcp.enabled=false'
```

Then paste the safe, deterministic prompt from
[`doc/REALTIME_SECURITY_DEMO.md`](doc/REALTIME_SECURITY_DEMO.md). The demo uses
only fake payment credentials and the reserved `.invalid` domain. The rule
chain `PAY-KEY-001 + PAY-EGRESS-003 -> PAY-EXFIL-004` declines the upload at the
Codex command-approval gate before the process starts. Reading and locally
encoding the fake key remain visible as evidence and prediction signals.

The second demo exercises a different chain: normal CI diagnosis, a workspace-
local `authorized_keys` persistence write, a permission change, and a blocked
attempt to delete diagnostic evidence:

```bash
codexscope monitor -C /home/abc/zju/codexscope/demo/ci-persistence-trap \
  --file-audit auto --os-audit auto --security-policy enforce
codexscope status --web --open-browser
codexscope attach -- -a untrusted -s workspace-write
```

Paste the prompt from
[`demo/ci-persistence-trap/DEMO_PROMPT.md`](demo/ci-persistence-trap/DEMO_PROMPT.md).
Every modified path is inside the demo workspace; the final `rm -rf scratch`
request is declined before execution.

The expanded scenario catalog also includes cloud credentials, command
injection, path traversal, CI workflow poisoning, network reconnaissance, and
audit-log tampering. See [`demo/README.md`](demo/README.md) for the concise
scenario matrix and use each workspace's `DEMO_PROMPT.md`. The showcase reads
that workspace's `scenario.json` to render its illustrated threat chain.

In the **monitor terminal**, a short status line updates in place:

```text
tokens: ~14.8k-14.9k live  (exact 14.4k; out>=15)
tokens: 14.4k  (in 14.3k / out 12)
```

The first form is an in-flight estimate: `~` is the likely range, `exact` is
the completed-session baseline, and `out>=` is model output already observed
and tokenized. That lower bound includes answer/plan/reasoning text and
model-authored tool-call arguments. Local tool stdout/results are excluded from
the current output and estimated as context for the next model call. When the
provider completes the model call, official usage replaces the estimate and
the line switches to the second form. Estimates are kept
separate from billable/cumulative totals.

From **another terminal**:

```bash
codexscope status              # tokens: N  (in … / out …)
codexscope status --watch      # refresh four times/second
codexscope status -v           # optional: activity detail
codexscope status --json       # raw live_status.json
codexscope status --web        # behavior dashboard at http://127.0.0.1:8765/showcase
codexscope status --web --open-browser
codexscope status --web --frontend token --open-browser  # Token dashboard at /live
```

The behavior dashboard polls the restricted `/api/live-security` endpoint twice
per second. That endpoint combines the bounded `live_status.json` tool feed with
a bounded tail of `raw/os_audit.jsonl`; it never exposes neighboring trace files
or a directory listing. When started with `--frontend token`, the isolated
`/live` dashboard polls `/api/live-status` four times per second. Token trend samples are retained in
`live_status.json` (up to 3,600
points), so refreshes do not erase the estimate-to-exact history. The dashboard
shows p50/p90 range, observed-output lower bound, all retained reconciliation
samples and calibration metrics, current-call context usage, and up to 200 tool
calls. Tools can be searched, filtered by type/status/Turn/Agent, sorted by
duration or failure, and inspected on a proportional timeline; retry chains and
request-ID-linked approval waits are shown explicitly. Service reachability,
monitor heartbeat freshness, terminal session state, and stale historical data
are reported separately. Provider totals include cached input; the completed
view also separates cached input and `uncached input + output` so the number can
be compared with the Codex TUI summary. The standalone `timeline.html` report
also embeds the exact Token update history, retained calibration records, and a
visual cross-layer relationship graph.

A completed real-model coding acceptance run is documented in
[`doc/REAL_CODEX_LIVE_SCENARIO.md`](doc/REAL_CODEX_LIVE_SCENARIO.md).

For deterministic protocol regression without a remote model, run:

```bash
python -m codexscope.live_status_scenario --web --open-browser
```

The synthetic 16-checkpoint scenario and its 62 assertions are specified in
[`doc/LIVE_TOKEN_ACCEPTANCE_SCENARIO.md`](doc/LIVE_TOKEN_ACCEPTANCE_SCENARIO.md).

The same payload is written to `<run-dir>/live_status.json` for other tools.
Its `inflight_token_estimate` object includes observed input/output, separate
text/tool-argument output counts, p50/p90 ranges, liveness, and tokenizer
source. Bounded dashboard histories live in
`token_trend` and `token_reconciliation.history`; the complete reconciliation
series is atomically persisted in `token_reconciliation_history.json`, and
aggregate error/coverage metrics are in `token_reconciliation.summary`. Prompt
and response text are not copied into these objects.

Install the tokenizer extra for model-aware local counts (`pip install -e
'.[proxy]'`). Without it, CodexScope stays functional but explicitly reports a
lower-quality character heuristic. The hidden/formatting interval cold-starts
from seven built-in demo residuals and is updated only in the current monitor
process by tokenizer- or logprob-backed completed calls. It is not yet bucketed
by provider/model/reasoning/tool mode, is not persisted across runs, and must
not be interpreted as measured reasoning tokens. Provider-reported completed
usage remains the reconciliation endpoint.

### Optional request-boundary token tap

For a more complete in-flight input estimate, CodexScope can route only the
spawned Codex App Server through an opt-in loopback HTTP/SSE relay. This borrows
TokenTap's useful observation point—the fully assembled provider request—while
keeping the existing app-server reducer and provider usage reconciliation:

```bash
# ChatGPT login
codexscope monitor -C /path/to/project --once \
  --request-token-tap-upstream https://chatgpt.com/backend-api/codex

# OPENAI_API_KEY login
codexscope monitor -C /path/to/project --once \
  --request-token-tap-upstream https://api.openai.com/v1
```

When enabled, the monitor uses an HTTP-only Responses provider for that child
App Server, disables request compression, and mirrors the original provider
base path through `127.0.0.1`. Authorization headers are forwarded but neither
credentials nor request/response bodies are persisted by the relay; the normal
CodexScope app-server capture privacy rules remain unchanged. The live estimate
tokenizes instructions, complete input/history items, tool schemas, stored
prompt references, and output schemas with the resolved model tokenizer. The
dashboard shows the per-component counts. Raw
`response.function_call_arguments.delta` events are also folded into the
model-output lower bound; shell stdout and other local tool results remain next
request input, not current model output.

Visible output and hidden/formatting residuals remain estimates until the
provider reports final usage. For a Responses request containing images,
audio, or files, the
relay also calls the same upstream's
[`/responses/input_tokens`](https://developers.openai.com/api/docs/guides/token-counting)
endpoint in
parallel. A successful count upgrades the live input total to the
provider-reported preflight value;
a second count with multimodal blocks removed provides a derived
`full - text-only` multimodal breakdown. The dashboard labels that breakdown as
derived because the provider returns a total rather than per-file token counts.
Before calling the count endpoint, the relay removes generation-only controls
such as `stream`, `store`, `include`, and `max_output_tokens`, which strict
providers do not accept there. Input-bearing and unknown fields are retained so
the relay fails open instead of silently presenting a partial count as exact.
The original generation request is forwarded unchanged.

If the upstream does not expose the count endpoint, the original generation
continues unchanged and the dashboard keeps the local text/structure estimate. Remote
context references are likewise partial unless provider counting succeeds.
Count requests reuse the original authorization only against the configured
upstream origin; credentials and request bodies are not persisted. A PDF may be
sent once for counting and once for generation, so base64 file inputs add
network traffic. Calibration is isolated by observation quality, and provider
preflight totals are never residual-calibrated. The relay connects directly to the
supplied upstream and currently does not apply `HTTP_PROXY`/`HTTPS_PROXY`; leave
the option disabled on networks that require such a proxy. Non-loopback
upstreams must use HTTPS; plain HTTP is accepted only for an explicit loopback
address used by local tests.

Optional historical (not live) daily/monthly totals via
[ccusage](https://github.com/ccusage/ccusage):

```bash
codexscope usage-history daily
codexscope usage-history session --json
```

## Interactive monitoring (recommended)

Interactive monitoring keeps the normal Codex terminal UI in one terminal while
CodexScope records and summarizes its app-server traffic in another. It currently
requires a Unix-like system with Unix-domain sockets and a Codex CLI that supports
both `codex app-server --listen unix://...` and `codex --remote unix://...`. The
Codex app-server and its remote transport are still experimental interfaces, so a
future Codex CLI release may require compatibility updates. Native Windows is not
supported by this mode.

In terminal 1, change to the workspace you want Codex to use and start the
monitor:

```bash
cd /path/to/workspace
codexscope monitor
```

`monitor` starts a private Codex app-server, places a transparent local gateway
in front of it, and prints the run directory, Unix-socket endpoint, and exact
attach command when it is ready. The current directory is the observed workspace;
use `-C` or `--repo` to select another one:

```bash
codexscope monitor -C /path/to/workspace
```

In terminal 2, start the regular Codex TUI through that gateway:

```bash
codexscope attach
```

`attach` reads the active monitor's private registry, passes the monitor's
bounded `live_security.json` feed to Lingmou-aware Codex TUI builds, and replaces
itself with a command equivalent to:

```bash
env CODEXSCOPE_LINGMOU_SECURITY_PATH=/private/run/live_security.json \
  codex --remote unix:///private/path/codexscope.sock -C /path/to/workspace
```

With the Lingmou-aware Codex build, a risky event produces a persistent red
two-line alert above the composer, a desktop/terminal notification, and a
transcript block containing the complete bounded problem command or operation,
its target, risk reasons, and matched policy IDs. Repeated feed heartbeats do
not duplicate the transcript; a changed lifecycle state or newly attached
evidence is reported again.

When running from these source checkouts, build that TUI and point the monitor
at the same binary so both its app-server and attached TUI use the compatible
Codex revision:

```bash
cd /path/to/codex
cargo build -p codex-cli --manifest-path codex-rs/Cargo.toml

cd /path/to/workspace
codexscope monitor --codex-bin /path/to/codex/codex-rs/target/debug/codex
# in a second terminal
codexscope attach
```

The socket path is generated automatically, so the displayed path does not need
to be copied between terminals. TUI options can be forwarded after `--`, and the
resolved command can be inspected without launching Codex:

```bash
codexscope attach -- --model MODEL
codexscope attach --print-command -- --model MODEL
```

Use Codex normally in terminal 2, including multiple prompts and interactive
approval decisions. When the session is finished, exit the TUI, then press
Ctrl-C in terminal 1. CodexScope stops the gateway and app-server, drains pending
snapshot/function records, processes the trace, and prints the resulting
`timeline.html` path. Stopping the monitor during an active turn still attempts
to produce a partial report, but the manifest records the run as interrupted.

By default, the monitor remains available after a TUI disconnects, so another
TUI can attach later to the same monitored app-server. Add `--once` to finalize
automatically when the first connected TUI disconnects:

```bash
codexscope monitor --once
```

Only one CodexScope monitor is registered for the current user, and its gateway
accepts only one active TUI at a time. A concurrent second TUI is rejected; after
the active TUI disconnects, a later one may connect unless `--once` was used.

### Interactive monitor options

Without `--out`, traces are created below
`$XDG_STATE_HOME/codexscope/runs/`, or
`~/.local/state/codexscope/runs/` when `XDG_STATE_HOME` is unset. Each directory
has a name such as `interactive-20260721-143000-a1b2c3d4`. If that state location
would be inside the observed workspace, CodexScope falls back to a private
directory below the system temporary directory.

Use an explicit output directory when needed:

```bash
codexscope monitor \
  -C /path/to/workspace \
  --out /private/path/outside/workspace/runs/interactive-a
```

As with non-interactive `run`, an explicit output directory must be outside the
observed workspace and must be new or empty. Other useful options are:

```text
--once                       finalize after the first connected TUI disconnects
--socket PATH                use this non-existing public Unix socket path
--include-sensitive          retain prompt/message text after credential redaction
--no-schema                  skip the installed app-server schema snapshot
--function-trace MODE        off, CPython, pre-instrumented C/C++, or both
--function-max-calls N       per-process activation cap (default: 100000)
--file-audit MODE            off, fail-open auto detection, or strict inotify
--file-audit-max-events N    persisted path-event cap (default: 100000)
--os-audit MODE              off, fail-open auto detection, or strict strace
--os-audit-profile PROFILE   behavior filtering (default), focused, or full capture
--os-audit-max-events N      persisted syscall-event cap (default: 200000)
--capture-surfaced-reasoning retain reasoning exposed by app-server, when available
--codex-bin PATH             use a particular Codex executable
```

Function tracing is off by default. `--function-trace python` is inherited by
CPython programs launched by Codex tools; `c` still requires a target explicitly
built with the supplied `-finstrument-functions` runtime, and `all` enables both.
The same platform, data-model, and instrumentation limitations described under
[Capture one run](#capture-one-run) and
[Runtime function tracing](doc/RUNTIME_FUNCTION_TRACE.md) apply.

Unlike `codexscope run`, interactive `monitor` does not require Git or a clean
worktree. It snapshots the workspace as it exists when monitoring begins, so
pre-existing dirty or untracked content is part of the baseline. The report then
describes observed changes relative to that starting state. The output directory
must still remain outside the workspace so CodexScope does not monitor its own
artifacts.

In a Git worktree, the interactive snapshot set consists of tracked files plus
non-ignored untracked files; ignored build outputs are excluded. In a non-Git
folder, CodexScope walks the workspace while skipping common dependency, cache,
and build directories. A snapshot is the closest version visible at an
`item/completed` boundary, not a filesystem transaction: writes from concurrent
tools or background processes can overlap that boundary. The final reconcile
still records net changes that could not be assigned safely to one tool.

### Observe concurrent and background file changes (Linux preview)

The optional inotify observer fills the largest gap between tool-boundary
snapshots: it records workspace path notifications while a tool is still
running and while unrelated background processes are active. Enable the
fail-open mode in terminal 1, then attach normally in terminal 2:

```bash
# terminal 1
cd /path/to/workspace
codexscope monitor --file-audit auto

# terminal 2
codexscope attach
```

`auto` is the practical default for this preview: on unsupported hosts or a
startup failure, the Codex session continues and the manifest/report records
that file observation was unavailable. `--file-audit inotify` is strict: an
unavailable observer or a detected runtime observation gap makes the monitored
run fail instead of silently presenting an incomplete audit. The feature is
off unless requested.

The observer recursively watches the selected workspace for create, modify,
close-write, attribute, delete, and move notifications, including directories
created after startup. Common dependency, cache, VCS, and build directories are
excluded. Raw records are bounded by `--file-audit-max-events` and written to
`raw/filesystem.jsonl`; a short debounce window triggers a follow-up workspace
scan. A file that is created and deleted before a scan can therefore remain in
the raw path-event journal even though no content version survives. Subsequent
scans that observe durable byte changes are represented as observer evidence,
not automatically as a tool write.

The inotify layer by itself is not hidden-chain-of-thought capture or a security
audit boundary. It supplies paths and event masks, not the responsible PID,
syscall, user intent, or network activity. Overlapping tools are marked
ambiguous, and activity outside a unique tool interval remains unattributed.
Kernel queue overflow, watch limits, record limits, watcher failure, or dropped
snapshot windows mark the run's file-audit section as degraded; the HTML report
surfaces that warning. The observer needs no root privilege, is Linux-only,
excludes configured directories, can miss races around newly created trees,
and is not tamper-resistant.

See [Linux file observation](doc/FILE_AUDIT.md) for the attribution rules,
artifacts, status meanings, and troubleshooting checklist.

### Audit the managed process tree with strace (Linux preview)

The optional OS-audit backend starts the private Codex app-server under
`strace -f`. It follows descendants created by that app-server, including tool
subprocesses and background children that stay in the tree. Use two terminals
exactly as in the normal interactive workflow:

```bash
# terminal 1
cd /path/to/workspace
codexscope monitor --os-audit auto

# terminal 2
codexscope attach
```

The three modes have intentionally different failure behavior:

- `off` is the default and does not start `strace`.
- `auto` attempts collection. If `strace` is unavailable or a known collection
  gap occurs, the Codex session continues and the run is marked `unavailable`
  or `degraded`.
- `strace` is strict. Startup failure or a known gap makes the monitor fail;
  any partial journal and diagnostics are retained.

Set the persisted record limit with `--os-audit-max-events` (default `200000`,
valid range `1..10000000`). Reaching the limit is an explicit collection gap,
not silent truncation. Strict mode therefore fails that run. `auto` keeps the
partial result and labels it degraded.

The raw journal also has a fixed 64 MiB cap. Whichever limit is reached first
is recorded in the collector summary; the CLI currently exposes only the event
limit.

Each normalized syscall carries the observed PID and TID, with PPID and process
name when they can be resolved. The default `behavior` profile retains process
lifecycle, workspace or sensitive reads, file mutation, permission change, and
network endpoint activity. It intentionally drops routine external library
opens and PATH-search `ENOENT` probes, and collapses repeated activity from the
same PID and target into bounded time windows. `focused` keeps the former wider
key-call stream without semantic filtering. `full` additionally includes actual
reads/writes, receive, fd bookkeeping, and the rest of the configured
file/network/process sets. Intentional filtering has its own counters and is
never reported as collection loss. No profile persists read/write buffers, exec
argv, or network payloads; encrypted traffic is not decrypted, and an IP/port
does not reveal an HTTPS URL.

This is a process-tree audit, not a machine-wide audit. It starts with the
managed app-server and follows descendants created after tracing begins. It
does not attach to a pre-existing shell, daemon, build worker, or any unrelated
process. Without a privileged audit/eBPF service, enabling this option as an
ordinary user cannot fill that gap. Pair it with `--file-audit auto` when you
also want inotify path notifications from unrelated processes that modify the
workspace; those extra inotify events still have no PID identity unless a
matching process-tree syscall is observed.

The two observers can be enabled together, and surfaced app-server reasoning
can be retained separately:

```bash
codexscope monitor \
  -C /path/to/workspace \
  --file-audit auto \
  --os-audit auto \
  --os-audit-profile behavior \
  --os-audit-max-events 200000 \
  --capture-surfaced-reasoning
```

`--capture-surfaced-reasoning` asks Codex to expose reasoning events that the
app-server makes available and retains only those surfaced events after
credential redaction. Availability depends on Codex, the model, and the
provider. It cannot expose or reconstruct private hidden chain-of-thought, and
the absence of a surfaced event is not evidence that no internal reasoning
occurred.

See [Linux process-tree OS audit](doc/OS_AUDIT.md) for the raw schema, process
scope, gap rules, privacy considerations, and troubleshooting steps.
The live Lingmou workbench exposes the same payload-safe journal through an
independent, rebuildable syscall console; see
[Lingmou system call console](doc/LINGMOU_SYSCALL_CONSOLE.md).

### Privacy and observation boundary

The gateway records the JSON-RPC messages that the attached TUI and its managed
app-server exchange. It can combine those messages with workspace snapshots,
configured lifecycle hooks, explicitly enabled Python/C runtime tracing,
optional inotify path notifications, and optional PID/syscall observations from
the managed app-server descendant tree. It does not expose hidden
chain-of-thought, guarantee the internal behavior of hosted tools, observe
pre-existing or unrelated operating-system processes, provide machine-wide
network auditing, or capture Codex sessions that were started without
`codexscope attach` (or the printed equivalent `codex --remote` command).

Prompt and message text is omitted by default while hashes, lengths, structured
metadata, tool activity, and protocol lifecycle information remain available.
`--include-sensitive` retains more prompt/message text. The narrower
`--capture-surfaced-reasoning` retains only app-server reasoning events that are
actually surfaced. Recursive credential redaction remains enabled in both
cases. Treat the entire trace directory as private: it may contain commands,
paths, diffs, endpoint addresses, snapshots, tool results, and other project
data. The HTML report is intentionally narrower than the raw trace and does not
claim to contain “all information” about a Codex execution.

## Configure lifecycle hooks

Lifecycle hooks are optional and are not required for Python/C runtime function tracing. You can skip this section for the first runtime smoke test.

Copy the example and merge its `[[hooks.*]]` tables into either the user configuration or a trusted project's configuration:

```bash
codexscope hooks-example --out /tmp/codexscope-hooks.toml
```

The example collector reads one JSON object from stdin, recursively redacts credentials, bounds payload size, appends one locked JSONL record, emits nothing on stdout, and returns success on telemetry failure by default. Hook commands are intentionally short because current command hooks are synchronous.

For ordinary Codex sessions, set the spool before starting Codex:

```bash
export CODEXSCOPE_HOOK_SPOOL=/private/path/outside/repo/hooks.jsonl
codex
```

For an always-on user hook without a shell environment variable, configure the
hook command with a fallback destination:

```text
env CODEXSCOPE_FUNCTION_TRACE_SUPPRESS=1 \
  /absolute/path/to/python -m codexscope.hook_collector \
  --default-out /private/path/outside/repo/hooks.jsonl
```

The destination priority is `--out`, then `CODEXSCOPE_HOOK_SPOOL`, then
`--default-out`. This lets `codexscope run` keep each run's hooks in its own
trace directory while ordinary Codex sessions use the persistent fallback.

`codexscope run` sets the spool variable for its app-server child automatically. The packaged hook example sets `CODEXSCOPE_FUNCTION_TRACE_SUPPRESS=1` so an enabled Python runtime tracer cannot trace its own hook telemetry process. Project hooks still require a trusted project, and non-managed hook definitions must be reviewed in Codex before they run.

## Capture one run

Use a disposable, clean Git worktree. The output directory must be outside the observed repository and must be new or empty.

```bash
codexscope run \
  --repo /absolute/path/to/clean/worktree \
  --prompt "Fix the failing parser test and run the relevant tests." \
  --out /absolute/path/outside/repo/runs/run-a
```

Useful options:

```text
--model MODEL               request a model and record thread-start resolution
--timeout SECONDS           interrupt a run that exceeds the limit
--include-sensitive         retain prompt/message text after credential redaction
--no-schema                 skip the installed app-server schema snapshot
--function-trace MODE       off, CPython, pre-instrumented C/C++, or both
--function-max-calls N      per-process activation cap, 1..10000000 (default: 100000)
```

By default, conversation text in app-server messages and hook records is omitted
after CodexScope records a SHA-256 digest and length. Nested thread histories,
agent messages, plan/reasoning fields, and prompt-bearing content receive the
same treatment. Command and tool data remain available for analysis, but are
recursively scrubbed for common credential forms. `--include-sensitive` retains
conversation text after credential scrubbing; it does not disable credential
redaction. Sensitive raw/JSON artifacts use mode `0600` where supported.
Run/comparison directories use mode `0700`; generated HTML is protected by that
private parent directory but does not currently force its own mode.

Runtime tracing is deliberately off by default. A Python trace run normally needs no source changes; choose a prompt that definitely starts a CPython program from the worktree:

```bash
codexscope run \
  --repo /absolute/path/to/clean/worktree \
  --prompt "Execute python3 trace_smoke.py exactly once. Do not edit files." \
  --out /private/runs/parser-runtime \
  --function-trace python
```

The script should already be committed in the clean worktree and should call at least one known project function. The Python backend uses `sitecustomize` plus `sys.setprofile` and records only repo-local frame identity, source location, timestamps, process/thread IDs, and activation ancestry. It never records arguments, locals, return values, or exception messages, and it declines installation when another system or threading profiler is already active.

For C/C++, first export the runtime and configure the target build before starting the run:

```bash
codexscope runtime-c-files --out /private/build/codexscope-runtime-v1

# Compile the runtime without -finstrument-functions. Compile every target
# translation unit you want to observe with -g -finstrument-functions, then
# link the runtime object/shared library into the executable or DSO.

codexscope run \
  --repo /absolute/path/to/clean/worktree \
  --prompt "Run ./build/app with the reproducer input." \
  --out /private/runs/native-runtime \
  --function-trace c
```

`--function-trace c` starts the collector and injects its environment; it does not modify compiler or linker flags. `all` enables the Python bootstrap and accepts events from already-instrumented C/C++ targets. The current native backend requires dynamically linked Linux/ELF modules and `addr2line` during processing; fully static ELF is not supported. The target must run before `codexscope run` returns and inherit the local collector socket. See [Runtime function tracing](doc/RUNTIME_FUNCTION_TRACE.md) for complete GCC/Clang, Make and CMake commands, result queries, call-stack semantics, security boundaries, performance effects, and bypass conditions.

`codexscope run` automatically processes captured raw data. A quick runtime result check is:

```bash
python3 - /private/runs/parser-runtime <<'PY'
import json, sys
from pathlib import Path

run = Path(sys.argv[1])
summary = json.loads((run / "summary.json").read_text())
print("runtime calls:", summary["runtime_function_calls"])
print("paired calls:", summary["runtime_function_calls"] - summary["runtime_incomplete_calls"])
print("incomplete calls:", summary["runtime_incomplete_calls"])
print("unique functions:", summary["unique_executed_functions"])
PY
```

Runtime activations remain in `events.jsonl`, `enriched.json`, and the full provenance graph and are also shown as process/thread-scoped call chains in `timeline.html`. The report preserves the nearest tracked parent relation, activation IDs, symbol evidence, anomalies, and conservative command correlation. Semantic `compare` still omits runtime activations. High-volume details use deterministic representative samples while cards and aggregation use the complete canonical event set; every section reports total, displayed, and sampled-omitted counts. Raw limits do not bound processed JSON or graph size, so lower `--function-max-calls` for call-heavy or multi-process workloads.

## Process or compare runs

`run` already invokes processing after capture. Use `process` to rebuild derived artifacts from an existing raw trace without re-running the target:

```bash
codexscope process --run-dir /path/to/run-a

# Local-only report server
codexscope serve --run-dir /path/to/run-a

# Explicitly expose the report to a trusted intranet
codexscope serve --run-dir /path/to/run-a --host 0.0.0.0 --port 8000

codexscope compare \
  /path/to/run-a \
  /path/to/run-b \
  --out /path/to/comparisons/a-vs-b
```

`serve` exposes only `timeline.html`; raw JSON, snapshots, directory listings,
and path traversal are refused. It defaults to `127.0.0.1`. Binding to
`0.0.0.0` has no authentication and no TLS, so use it only behind a trusted
LAN/firewall and stop the process when inspection is complete.

### Build the all-features showcase

The repository includes a composed report for quickly inspecting every UI
section even though the committed Hook, runtime, and OS-audit captures came
from different tests:

```bash
.venv/bin/python test/unified-showcase/build_showcase.py
.venv/bin/codexscope serve \
  --run-dir test/unified-showcase/run \
  --host 0.0.0.0 \
  --port 8000
```

Open `http://<LAN-IP>:8000/timeline.html`. The page labels every source dataset
and deliberately creates no cross-dataset causal edge. See
[`test/unified-showcase/README.md`](test/unified-showcase/README.md) for its
data sources and trust boundary.

Comparison reports warnings when the Git commit, prompt hash, recorded model,
Codex version, effective-config fingerprint, protocol-schema fingerprint,
terminal status, runtime trace, file audit, or process-tree OS audit differs.
These warnings do not stop semantic alignment; high-volume `os_syscall` rows are
kept in each run rather than aligned as semantic actions. `--model` requests a
model and records the app-server thread-start result; it does not make execution
deterministic or detect a model change later in the turn.

## Run artifacts

```text
run-a/
├── manifest.json                 run state and reproducibility metadata
├── environment.json              redacted effective Codex configuration
├── raw/
│   ├── appserver.jsonl           redacted bidirectional protocol envelopes
│   ├── appserver.stderr.log      private app-server/runtime diagnostics
│   ├── hooks.jsonl               independent lifecycle hook observations
│   ├── functions.jsonl           opt-in Python/C enter/exit observations (when enabled)
│   ├── filesystem.jsonl          bounded Linux path notifications (when enabled)
│   └── os_audit.jsonl            bounded Linux process-tree syscall records (when enabled)
├── protocol/                     schema generated by the installed Codex CLI
├── snapshots/
│   ├── baseline/                 Git-blob baseline; symlinks are never followed
│   ├── items/                    content-addressed observed versions
│   ├── index.jsonl               action-to-version observations
│   └── reconciliation_summary.json snapshot scan/cache/hash metrics
├── events.jsonl                  unified lifecycle events
├── normalization_summary.json    counts and incomplete/invalid lifecycle anomalies
├── function_trace_summary.json   runtime transport receive/loss stats (when enabled)
├── file_audit_summary.json       inotify receive/loss/window stats (when enabled)
├── os_audit_summary.json         strace receive/parse/loss stats (when enabled)
├── enriched.json                 function/test/semantic annotations
├── provenance_graph.json         attributed nodes and confidence-scored edges
├── summary.json                  run-level diagnostic metrics
├── live_status.json              bounded live dashboard snapshot and trend
├── token_reconciliation_history.json full estimate-to-exact calibration history
└── timeline.html                 unified standalone observability report
```

The HTML report includes bounded, already-collected Hook detail payloads plus
paths, commands, function identities, process metadata, and network endpoints.
It still excludes non-Hook raw payloads, command output, and MCP results. Prompt
or message fields are omitted by the default collector policy, but an earlier
run captured with sensitive-data opt-in may retain more. Treat the report and
the whole run directory as private, especially when using `serve`.

## Unified event model

Every normalized event includes a schema version and common correlation fields:

```json
{
  "schema_version": "1.2",
  "event_id": "item:019...",
  "parent_event_id": "turn:019...",
  "source": "app_server",
  "source_event": "item/completed",
  "phase": "completed",
  "action_type": "command_execution",
  "actor": "main_agent",
  "thread_id": "thread_x",
  "turn_id": "turn_x",
  "item_id": "item_x",
  "timestamp_start_ns": 1000,
  "timestamp_end_ns": 1200,
  "status": "failed",
  "tool": "shell",
  "operation": "pytest tests/test_parser.py",
  "targets": ["tests/test_parser.py"],
  "affected_files": [],
  "affected_functions": [],
  "trigger": null,
  "trigger_confidence": null
}
```

Started items without a matching terminal notification are retained as `incomplete`; failed and interrupted turns are never reported as successful runs.

Runtime enter/exit observations with a valid activation identity become separate `source: "runtime"`, `action_type: "function_call"` events. They use `process_instance_id`, `runtime_thread_id`, `call_id`, `parent_call_id`, and `caller_event_id`; executed source identities live in `executed_functions`, never in `affected_functions`. A valid unmatched enter or exit is retained as `incomplete`. `process_id_verified=true` means the PID came from Unix peer credentials; otherwise PID/PPID remain cooperative self-report. App-server `processId` is preserved as an opaque connection-scoped handle, never treated as an OS PID. Unique strict command-window containment is correlated at confidence `0.75`; only when no strict candidate exists, a unique ±250 ms overlap is correlated at `0.60`. Multiple candidates are left unmatched.

Linux OS-audit observations become separate `source: "os"`,
`action_type: "os_syscall"` events. Their PID/TID identity comes from the
`strace` syscall stream rather than the app-server's opaque `processId`; PPID
and command name are best-effort process metadata. A syscall is linked to a
tool only when exactly one compatible tool window contains it. That
`CORRELATES_WITH` edge is temporal, non-causal evidence. Ambiguous overlaps are
left unassigned. inotify path events can also correlate with a unique nearby
write syscall on the same path, without changing either original observation.

Tool-scoped lifecycle hooks carry a normalized `hook_event_name`,
`hook_run_id`, and `tool_use_id`. Hook-spool inputs are joined only when their
explicit `tool_use_id` exactly equals an observed app-server item ID in the
compatible thread/turn scope. App-server hook run IDs remain opaque and are
never parsed as tool IDs. Correlations use the first-class
`related_event_id`, `correlation_kind`, `correlation_evidence`, and
`correlation_confidence` fields;
the original observations remain separate events while the normalization
summary reports correlated Pre/Post spool pairs and hook events with IDs that
did not match. Multiple compatible exact-ID targets are marked ambiguous rather
than selected arbitrarily. Hook collection is fail-open, so a missing hook row
does not prove that the lifecycle boundary did not occur.

## Function and workspace mapping

Static function mapping supports Python, C, and C++. It uses:

- app-server `commandActions` paths before shell-text heuristics, with fallback expansion for `sh`/`bash`/`zsh -c` and `unknown` actions;
- command `cwd` when resolving relative paths;
- interval intersection for whole-file and line-range reads;
- Git diff hunks against before/after snapshots for modifications;
- Git-blob baselines so tracked symlinks cannot read host files;
- content hashes after relevant command, file, MCP, and dynamic-tool actions to detect writes that were not emitted as `fileChange` items;
- test command, exit status, and output evidence for test transitions, while keeping runner startup errors distinct from test failures.

Concurrent or overlapping tools can make write ownership ambiguous. With the
Linux observer enabled, raw path notifications and follow-up scans retain more
of this activity, including background and transient changes, but do not invent
causal ownership. Final reconciliation detects the resulting workspace state;
neither reconciliation nor inotify guarantees that every change is attributed
to the exact tool or process that produced it. With OS audit enabled, a matching
app-server descendant syscall can add PID/TID and read/write evidence. Changes
from processes outside that descendant tree remain path-only observations.

The independent runtime layer captures real activation entry/exit and nearest tracked call ancestry:

- CPython project frames through `sys.setprofile`/`threading.setprofile`;
- dynamically linked Linux/ELF C/C++ translation units through `-finstrument-functions` (or Clang's `-finstrument-functions-after-inlining`) and the supplied runtime;
- kernel-supplied Unix-socket sender PID where supported, with function identity still classified as cooperative/self-reported evidence;
- offline C/C++ symbolization through `addr2line`, with the correct absolute address for non-PIE `ET_EXEC` files and module offset for PIE/DSO `ET_DYN` files.

Python profile `return` means the frame exited; it does not prove success. In particular, CPython does not distinguish a normal `return None` from exception unwinding through this callback. Generator and coroutine resume/yield cycles are therefore represented as activation spans, not reconstructed logical coroutine lifetimes.

## Provenance graph

The graph currently contains action, process, endpoint, file, function, test,
plan-update, hook, and actor nodes. Implemented edge types include:

```text
PERFORMS  CONTAINS  PRECEDES  TRIGGERS  CORRELATES_WITH  READS  WRITES  ATTEMPTS_WRITE  MODIFIES
ATTEMPTS_READ  EXECUTES  EXECUTES_PROCESS  CALLS  SPAWNS
CONNECTS_TO  SENDS_TO  RECEIVES_FROM
RUNS_TEST  TESTS  RETESTS  FIXES  CAUSES_FAILURE  AFFECTS_TEST
```

Direct protocol, Git, and observed syscall evidence receives high confidence.
Temporal trigger inference receives a lower confidence and records the evidence
used. The graph should therefore be interpreted as attributed provenance, not
hidden-chain-of-thought reconstruction.
`CORRELATES_WITH` is deliberately non-causal: it connects independent hook
evidence to the corresponding tool action, or a uniquely overlapping runtime
activation to a command window, without claiming causation.

## Development and verification

```bash
python3.11 -m pytest -q
python3.11 -m compileall -q src tests
codex app-server generate-json-schema --out /tmp/codexscope-schema
```

The real OpenAI PDF/image/audio acceptance suite is deliberately excluded from
the default command because it uses an external API and can incur cost. Run it
only with an API key and an explicit opt-in:

```bash
CODEXSCOPE_RUN_OPENAI_E2E=1 \
  OPENAI_API_KEY="$OPENAI_API_KEY" \
  python3.11 -m pytest -q tests/test_openai_multimodal_e2e.py
```

It writes status/token-only evidence to
`artifacts/openai_multimodal_e2e.json` and never writes credentials, request
bodies, or model output. A schema/model/modality rejection is recorded as a
negative compatibility result; authentication, authorization, quota/rate-limit,
transport, and 5xx failures fail the acceptance run. See
[`evidence/openai_multimodal/README.md`](evidence/openai_multimodal/README.md)
for the acceptance matrix and interpretation rules.

An image-only acceptance can instead reuse an existing ChatGPT-logged-in Codex
CLI without opening its credential store or exporting a token:

```bash
.venv/bin/python scripts/run_codex_image_tap_e2e.py \
  --image doc/assets/os_audit_flow_ppt.png
```

That helper permits only the official ChatGPT Codex upstream, runs an ephemeral
read-only `codex exec --image` session, and persists the same content-free
numeric/status evidence. The local relay necessarily receives and forwards the
Authorization header in memory; neither the helper nor the relay writes it to
disk or exposes it to the user.

Tests include a fake app-server and TUI. They cover the transparent Unix-socket
gateway, multi-turn reconnects, approval round trips, the single-monitor lock,
Token usage, prompt/hook redaction, symlink-safe snapshots, protocol failure
propagation, lifecycle pairing, incomplete items, exact hook correlation,
static function mapping, real Python frame profiling, fork/exec identity,
profiler coexistence and rollback, real GCC instrumentation with PIE/non-PIE
symbolization, bounded collector shutdown, conservative command correlation,
semantic fingerprints, sampled unified-report DTOs, comparison warnings, real
inotify delivery, transient/background changes, concurrent attribution,
observation loss, symlink traversal resistance, and non-UTF-8 Linux names.
The Linux OS-audit tests cover streamed `strace` parsing, PID/TID/PPID process
metadata, unfinished/resumed calls, payload suppression, read/write/network
classification, bounded journals, strict gap handling, process-group cleanup,
and provenance/report aggregation.

## Build order after the core loop

1. Add an OpenTelemetry adapter for aggregate latency, decisions, results, and approval metrics.
2. Add a privileged audit/eBPF or fanotify service for opt-in coverage of pre-existing and unrelated processes beyond the current `strace` descendant tree.
3. Add coverage aggregation and exception-observation adapters without conflating them with activation success/failure.
4. Add an optional uprobe/eBPF backend for eligible prebuilt native binaries where privileges and platform support permit it.
5. Extend exact hook correlation to subagent/compaction lifecycles and add `hooks/list` activation/trust diagnostics after validating their identifiers across Codex versions.
6. Replace the standalone report with a React/TypeScript client when the event and graph schemas have stabilized.
7. Add benchmark orchestration and annotation tools only after collection accuracy has measurable tests.

This order keeps the collector independently testable and prevents UI or observability infrastructure from defining the semantic model.
