# Real OpenAI multimodal token-count acceptance

This acceptance suite checks the actual CodexScope relay path for one tiny PDF,
one generated PNG, and one generated WAV. It is separate from the deterministic
mock-provider regression tests.

## Current execution status (2026-08-11)

The direct OpenAI Platform suite was not run because the environment did **not**
have an `OPENAI_API_KEY`. PDF, image, and audio therefore all remain
`not_executed` in that suite.

A separate real image check did run through `codex exec --image` and the
CodexScope Request Tap. The helper did not open the credential store or
extract/export a token. The relay necessarily received and forwarded the
Authorization header in memory, but neither component persisted it or exposed
it to the user. The recorded result was:

- model `gpt-5.6-sol`, Codex CLI `0.147.0`, ephemeral/read-only session;
- real image generation succeeded (`codex exec` return code 0);
- final Codex-reported usage: 18,693 input and 5 output tokens;
- ChatGPT's token-count preflight was unavailable, while generation continued;
  the honest classification is `generation_supported_preflight_fail_open`;
- provider-exact `full`, `text-only`, and multimodal-delta values are therefore
  unavailable and are not fabricated;
- the local text/structure estimate was 18,719, 26 above final input usage. It
  is an estimate, not a guaranteed mathematical lower bound.

See [`2026-08-11-codex-image-tap.json`](2026-08-11-codex-image-tap.json) for the
content-free numeric evidence and
[`2026-08-11-readiness.json`](2026-08-11-readiness.json) for the matrix. The
normal suite additionally verifies the exact-count upgrade, derived
`full - text-only` split, privacy properties, and fail-open behavior against a
deterministic local provider double.

## Official contract and scope

The [official OpenAI token-counting guide](https://developers.openai.com/api/docs/guides/token-counting)
states that `/v1/responses/input_tokens` accepts Responses-style text, messages,
images, files, tools, and conversations. It gives explicit image examples and
describes images/files as provider-counted inputs. Audio is not named in that
guide's supported-input list. The official
[`gpt-audio` model page](https://developers.openai.com/api/docs/models/gpt-audio)
describes that model as being for audio input/output with Chat Completions.
Accordingly, this suite's audio case is a Responses/token-count compatibility
probe that may return a schema/model/modality rejection; it is not a claim that
Responses audio input or audio token counting is documented as supported.

## Run the real suite

```bash
cd /path/to/codexscope
CODEXSCOPE_RUN_OPENAI_E2E=1 \
  OPENAI_API_KEY="$OPENAI_API_KEY" \
  .venv/bin/python -m pytest -q tests/test_openai_multimodal_e2e.py
```

Optional settings:

- `CODEXSCOPE_OPENAI_E2E_MODEL` selects the PDF/image model (default
  `gpt-5.4`).
- `CODEXSCOPE_OPENAI_AUDIO_MODEL` selects the audio probe model (default
  `gpt-audio`).
- `CODEXSCOPE_OPENAI_BASE_URL` may be set only to the official
  `https://api.openai.com/v1` endpoint; other origins, paths, ports, or plain
  HTTP are rejected so a proxy cannot be mislabeled as real OpenAI evidence.
- `CODEXSCOPE_OPENAI_E2E_EVIDENCE` selects the JSON evidence path (default
  `artifacts/openai_multimodal_e2e.json`).
- `OPENAI_ORGANIZATION` and `OPENAI_PROJECT`, when present, are forwarded but
  never written to evidence.

The explicit switch prevents accidental external calls and charges during
ordinary `pytest` runs. Setting the switch without a key is a test failure,
which prevents a credential-free run from being mistaken for real acceptance.

For an image-only check that reuses an already logged-in Codex CLI without
opening its credential store or exporting a token, use the constrained helper.
It hard-codes and validates the official ChatGPT upstream before starting the
authorization-forwarding relay:

The [official Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference)
documents custom-provider `base_url` and `requires_openai_auth` settings; the
helper uses that supported mechanism rather than opening the credential store.
The relay still handles the resulting Authorization header in memory so it can
forward generation and preflight requests.

```bash
.venv/bin/python scripts/run_codex_image_tap_e2e.py \
  --image doc/assets/os_audit_flow_ppt.png
```

The helper invokes an ephemeral `codex exec --image` session in a temporary
read-only workspace, discards prompt/answer-bearing CLI output after extracting
numeric usage, and defaults to `artifacts/codex_image_tap_e2e.json`.

## Evidence and interpretation

Every result contains only the modality/model, generated-sample byte count and
SHA-256 digest, HTTP/status classifications, numeric preflight data, numeric
final usage, reconciliation, latency, and relay counters. It excludes the API
key, authorization header, request body, provider response text, and model
output.

Interpret `outcome` together with `preflight.outcome`:

| Outcome | Meaning |
|---|---|
| `supported` + `exact_with_breakdown` | Generation and both provider counts succeeded; `full = text-only + multimodal` is checked. |
| `supported` + `exact_total_only` | Generation and full count succeeded, but the text-only differential count did not. |
| `fail_open` | Provider preflight was unavailable, while the original generation still succeeded. |
| `explicitly_rejected` | The provider returned a 400/404/405/409/415/422 schema, endpoint, model, or modality rejection; it is negative compatibility evidence, not support. |
| `authentication_failed` / `authorization_failed` / `rate_limited` | The run did not establish compatibility and pytest fails. |
| `client_error` / `transport_error` / `provider_error` | The acceptance run failed and pytest fails. |

When both a provider preflight total and final Responses usage are present, the
test requires their input-token counts to match. A pytest pass only means that
the observed behavior was captured and internally consistent; consult each
case's `outcome` before claiming that a modality is supported.
