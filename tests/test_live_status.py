from __future__ import annotations

import json
import time

from codexscope.live_status import (
    LiveSessionStatus,
    consume_envelope,
    format_count_k,
    format_token_counts,
    format_tokens_simple,
    normalize_token_usage,
)
from codexscope.status_cmd import format_status_text


def _env(seq: int, direction: str, message: dict) -> dict:
    return {
        "seq": seq,
        "connection_id": "c1",
        "direction": direction,
        "wall_time": float(seq),
        "wall_time_ns": seq * 1_000_000_000,
        "mono_ns": seq * 1_000_000,
        "message": message,
    }


def test_normalize_token_usage_accepts_protocol_shape():
    usage = normalize_token_usage(
        {
            "total": {
                "totalTokens": 100,
                "inputTokens": 80,
                "cachedInputTokens": 10,
                "outputTokens": 15,
                "reasoningOutputTokens": 5,
            },
            "last": {
                "totalTokens": 40,
                "inputTokens": 30,
                "cachedInputTokens": 4,
                "outputTokens": 8,
                "reasoningOutputTokens": 2,
            },
            "modelContextWindow": 200000,
        }
    )
    assert usage is not None
    assert usage["total"]["input_tokens"] == 80
    assert usage["last"]["output_tokens"] == 8
    assert usage["model_context_window"] == 200000
    assert "in=80" in format_token_counts(usage["total"], last=usage["last"])
    assert format_tokens_simple(usage["total"]) == "tokens: 100  (in 80 / out 15)"
    assert format_count_k(14356) == "14.4k"
    assert format_count_k(12) == "12"
    assert format_count_k(1000) == "1k"
    assert (
        format_tokens_simple(
            {"total_tokens": 14356, "input_tokens": 14344, "output_tokens": 12}
        )
        == "tokens: 14.4k  (in 14.3k / out 12)"
    )


def test_activity_waiting_model_vs_local_tool():
    status = LiveSessionStatus(waiting_model_after_s=2.0, stalled_after_s=60.0)
    now = time.monotonic()
    status.turn_started("turn-1", thread_id="thread-1", mono=now)
    assert status.activity(now_mono=now + 1.0) == "waiting_model"

    status.item_started("item-1", "commandExecution", mono=now + 1.5)
    assert status.activity(now_mono=now + 2.0) == "local_tool"

    status.item_completed("item-1", mono=now + 3.0)
    assert status.activity(now_mono=now + 4.0) == "waiting_model"

    status.set_token_usage(
        {
            "total": {
                "totalTokens": 50,
                "inputTokens": 40,
                "cachedInputTokens": 0,
                "outputTokens": 10,
                "reasoningOutputTokens": 0,
            },
            "last": {
                "totalTokens": 50,
                "inputTokens": 40,
                "cachedInputTokens": 0,
                "outputTokens": 10,
                "reasoningOutputTokens": 0,
            },
        },
        mono=now + 5.0,
    )
    assert status.activity(now_mono=now + 5.1) == "streaming"

    status.turn_completed("turn-1", status="completed", mono=now + 6.0)
    assert status.activity(now_mono=now + 7.0) == "idle"


def test_consume_envelope_updates_tokens_and_status_line():
    status = LiveSessionStatus()
    consume_envelope(
        status,
        _env(
            1,
            "server_to_client",
            {
                "method": "turn/started",
                "params": {
                    "threadId": "thread-1",
                    "turn": {"id": "turn-1", "status": "inProgress"},
                },
            },
        ),
    )
    consume_envelope(
        status,
        _env(
            2,
            "server_to_client",
            {
                "method": "thread/tokenUsage/updated",
                "params": {
                    "threadId": "thread-1",
                    "turnId": "turn-1",
                    "tokenUsage": {
                        "total": {
                            "totalTokens": 100,
                            "inputTokens": 90,
                            "cachedInputTokens": 20,
                            "outputTokens": 10,
                            "reasoningOutputTokens": 0,
                        },
                        "last": {
                            "totalTokens": 100,
                            "inputTokens": 90,
                            "cachedInputTokens": 20,
                            "outputTokens": 10,
                            "reasoningOutputTokens": 0,
                        },
                        "modelContextWindow": 1000,
                    },
                },
            },
        ),
    )
    payload = status.to_dict()
    assert payload["token_usage"]["total"]["total_tokens"] == 100
    assert payload["activity"] in {"streaming", "waiting_model"}
    assert payload["status_line"] == "tokens: 100  (in 90 / out 10)"
    assert format_status_text(payload) == "tokens: 100  (in 90 / out 10)"
    assert "tokens: 100" in format_status_text(payload, verbose=True)
    assert payload["context_used_tokens"] == 100
    assert payload["context_used_pct"] == 10.0
    assert payload["context_usage_quality"] == "official_last_call"


def test_context_usage_uses_one_model_call_instead_of_cumulative_session_total():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-1", mono=now)
    status.set_token_usage(
        {
            "total": {
                "totalTokens": 336_431,
                "inputTokens": 325_899,
                "cachedInputTokens": 277_760,
                "outputTokens": 10_532,
                "reasoningOutputTokens": 6_951,
            },
            "last": {
                "totalTokens": 30_247,
                "inputTokens": 29_880,
                "cachedInputTokens": 29_440,
                "outputTokens": 367,
                "reasoningOutputTokens": 220,
            },
            "modelContextWindow": 258_400,
        },
        mono=now + 1.0,
    )

    payload = status.to_dict(now_mono=now + 1.1)
    assert payload["token_usage"]["total"]["total_tokens"] == 336_431
    assert payload["context_used_tokens"] == 30_247
    assert payload["context_used_pct"] == 11.71
    assert payload["context_usage_quality"] == "official_last_call"


def test_format_count_k_rounding():
    assert format_count_k(0) == "0"
    assert format_count_k(999) == "999"
    assert format_count_k(1500) == "1.5k"
    assert format_count_k(258400) == "258.4k"


def test_stalled_after_long_silence():
    status = LiveSessionStatus(waiting_model_after_s=1.0, stalled_after_s=5.0)
    now = time.monotonic()
    status.turn_started("turn-1", mono=now)
    assert status.activity(now_mono=now + 6.0) == "stalled"


def test_inflight_delta_is_visible_before_official_usage_and_keeps_text_private():
    status = LiveSessionStatus(model="gpt-5.4")
    secret_prompt = "private prompt: 请实时计算 token"
    secret_delta = "这是尚未完成的流式回答。"

    consume_envelope(
        status,
        _env(
            1,
            "client_to_server",
            {
                "method": "turn/start",
                "params": {
                    "threadId": "thread-1",
                    "input": [{"type": "text", "text": secret_prompt}],
                },
            },
        ),
    )
    consume_envelope(
        status,
        _env(
            2,
            "server_to_client",
            {
                "method": "turn/started",
                "params": {
                    "threadId": "thread-1",
                    "turn": {"id": "turn-1", "status": "inProgress"},
                },
            },
        ),
    )
    consume_envelope(
        status,
        _env(
            3,
            "server_to_client",
            {
                "method": "item/agentMessage/delta",
                "params": {"itemId": "answer-1", "delta": secret_delta},
            },
        ),
    )

    payload = status.to_dict()
    live = payload["inflight_token_estimate"]
    assert live["active"] is True
    assert live["quality"] == "estimated"
    assert live["input_tokens_observed"] > 0
    assert live["output_tokens_observed"] > 0
    assert live["delta_count"] == 1
    assert live["estimate_not_billable"] is True
    assert payload["activity"] == "streaming"
    assert "~" in payload["status_line"]
    assert "live" in payload["status_line"]
    assert "out>=" in payload["status_line"]
    assert format_status_text(payload) == payload["status_line"]
    serialized = json.dumps(payload, ensure_ascii=False)
    assert secret_prompt not in serialized
    assert secret_delta not in serialized


def test_model_tool_arguments_count_as_output_but_tool_stdout_does_not():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-tool-output", mono=now)
    status.observe_model_delta(
        "I will run the focused tests.",
        method="item/agentMessage/delta",
        mono=now + 0.1,
    )
    command = "python3 -m pytest -q --api_key=tool-argument-secret"
    tool_item = {
        "id": "command-output-1",
        "type": "commandExecution",
        "status": "inProgress",
        "source": "unifiedExecStartup",
        "command": command,
    }
    status.item_started(
        "command-output-1",
        "commandExecution",
        item=tool_item,
        mono=now + 0.2,
    )

    started = status.inflight_to_dict(now_mono=now + 0.3)
    assert started["paused"] is True
    assert started["output_text_tokens_observed"] > 0
    assert started["output_tool_argument_tokens_observed"] > 0
    assert started["output_tokens_observed"] == (
        started["output_text_tokens_observed"]
        + started["output_tool_argument_tokens_observed"]
    )
    assert started["output_tool_argument_item_count"] == 1
    assert started["tool_argument_delta_count"] == 1
    observed_before_output = started["output_tokens_observed"]

    # Local process output is not model-authored output and must not increase
    # this call's observed-output lower bound.
    consume_envelope(
        status,
        _env(
            20,
            "server_to_client",
            {
                "method": "item/commandExecution/outputDelta",
                "params": {
                    "itemId": "command-output-1",
                    "delta": "private stdout from pytest\n",
                },
            },
        ),
    )
    after_stdout = status.inflight_to_dict(now_mono=now + 0.4)
    assert after_stdout["output_tokens_observed"] == observed_before_output

    # item/completed repeats invocation fields in app-server. It must not
    # count the same arguments a second time; its result becomes next input.
    status.item_completed(
        "command-output-1",
        item={
            **tool_item,
            "status": "completed",
            "aggregatedOutput": "private stdout from pytest\n",
            "exitCode": 0,
        },
        mono=now + 0.5,
    )
    completed = status.inflight_to_dict(now_mono=now + 0.6)
    assert completed["output_tokens_observed"] == observed_before_output
    assert completed["tool_argument_delta_count"] == 1
    assert completed["input_tool_context_tokens"] == 0
    assert status.activity(now_mono=now + 0.6) == "waiting_model"
    serialized = json.dumps(status.to_dict(now_mono=now + 0.6), ensure_ascii=False)
    assert "tool-argument-secret" not in serialized
    assert "private stdout from pytest" not in serialized

    status.set_token_usage(
        {
            "last": {
                "totalTokens": 1_100,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 1_000,
                "reasoningOutputTokens": 100,
            },
            "total": {
                "totalTokens": 1_100,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 1_000,
                "reasoningOutputTokens": 100,
            },
        },
        mono=now + 0.7,
    )
    reconciliation = status.inflight_last_reconciliation
    assert reconciliation is not None
    assert reconciliation["observed_output_text_tokens"] == started[
        "output_text_tokens_observed"
    ]
    assert reconciliation["observed_output_tool_argument_tokens"] == started[
        "output_tool_argument_tokens_observed"
    ]
    assert reconciliation["observed_output_tool_argument_item_count"] == 1

    status.item_started("answer-after-tool", "agentMessage", mono=now + 0.8)
    next_call = status.inflight_to_dict(now_mono=now + 0.9)
    assert next_call["input_tool_context_tokens"] > 0


def test_raw_tool_argument_deltas_take_precedence_over_item_snapshot():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-raw-tool-args", mono=now)
    secret = "raw-tool-argument-secret"

    for seq, delta in enumerate((f'{{"path":"{secret}', '.txt"}'), start=1):
        assert consume_envelope(
            status,
            _env(
                seq,
                "server_to_client",
                {
                    "method": "response.function_call_arguments.delta",
                    "params": {"itemId": "mcp-raw-1", "delta": delta},
                },
            ),
        )

    streamed = status.inflight_to_dict(now_mono=now + 0.2)
    assert streamed["output_text_tokens_observed"] == 0
    assert streamed["output_tool_argument_tokens_observed"] > 0
    assert streamed["output_tokens_observed"] == streamed[
        "output_tool_argument_tokens_observed"
    ]
    assert streamed["output_tool_argument_item_count"] == 1
    assert streamed["tool_argument_delta_count"] == 2
    assert not status.observe_model_tool_argument_delta(
        "duplicate-from-request-tap",
        item_id="mcp-raw-1",
        stream_source="request_tap",
        mono=now + 0.25,
    )

    status.item_started(
        "mcp-raw-1",
        "mcpToolCall",
        item={
            "id": "mcp-raw-1",
            "type": "mcpToolCall",
            "server": "workspace",
            "tool": "read_file",
            "arguments": {"path": f"{secret}.txt"},
        },
        mono=now + 0.3,
    )
    deduplicated = status.inflight_to_dict(now_mono=now + 0.4)
    assert deduplicated["output_tokens_observed"] == streamed[
        "output_tokens_observed"
    ]
    assert deduplicated["tool_argument_delta_count"] == 2
    assert secret not in json.dumps(status.to_dict(now_mono=now + 0.4))


def test_user_shell_command_is_not_counted_as_model_output():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-user-shell", mono=now)
    status.item_started(
        "user-shell-1",
        "commandExecution",
        item={
            "id": "user-shell-1",
            "type": "commandExecution",
            "source": "userShell",
            "command": "pwd",
        },
        mono=now + 0.1,
    )

    live = status.inflight_to_dict(now_mono=now + 0.2)
    assert live["output_tokens_observed"] == 0
    assert live["output_tool_argument_tokens_observed"] == 0
    assert live["output_tool_argument_item_count"] == 0
    assert live["tool_argument_delta_count"] == 0


def test_completed_usage_reconciles_estimate_to_exact_without_changing_total():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.observe_turn_input("hello", mono=now)
    status.turn_started("turn-1", thread_id="thread-1", mono=now + 0.1)
    status.observe_model_delta(
        "a streamed answer",
        method="item/agentMessage/delta",
        mono=now + 0.5,
    )
    estimated = status.to_dict(now_mono=now + 0.6)["inflight_token_estimate"]
    observed = estimated["output_tokens_observed"]

    status.set_token_usage(
        {
            "last": {
                "totalTokens": 160,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 60,
                "reasoningOutputTokens": 45,
            },
            "total": {
                "totalTokens": 160,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 60,
                "reasoningOutputTokens": 45,
            },
        },
        mono=now + 1.0,
    )

    payload = status.to_dict(now_mono=now + 1.1)
    live = payload["inflight_token_estimate"]
    assert live["active"] is False
    assert live["quality"] == "exact_completed"
    assert live["reconciliation_count"] == 1
    reconciliation = live["last_reconciliation"]
    assert reconciliation["observed_output_tokens"] == observed
    assert reconciliation["official_output_tokens"] == 60
    assert reconciliation["hidden_or_framing_residual_tokens"] == 60 - observed
    assert payload["token_usage"]["total"]["total_tokens"] == 160
    assert payload["status_line"] == "tokens: 160  (in 100 / out 60)"


def test_post_tool_model_call_starts_a_new_isolated_estimate_slice():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-1", mono=now)
    status.observe_model_delta(
        "first response",
        method="item/agentMessage/delta",
        mono=now + 0.1,
    )
    status.set_token_usage(
        {
            "last": {
                "totalTokens": 100,
                "inputTokens": 80,
                "cachedInputTokens": 10,
                "outputTokens": 20,
                "reasoningOutputTokens": 5,
            },
            "total": {
                "totalTokens": 100,
                "inputTokens": 80,
                "cachedInputTokens": 10,
                "outputTokens": 20,
                "reasoningOutputTokens": 5,
            },
            "modelContextWindow": 1_000,
        },
        mono=now + 0.2,
    )
    assert status.inflight_meter is None

    status.item_started("tool-1", "commandExecution", mono=now + 0.3)
    status.item_completed("tool-1", mono=now + 0.4)
    status.observe_model_delta(
        "second response",
        method="item/agentMessage/delta",
        mono=now + 0.5,
    )
    live = status.inflight_to_dict(now_mono=now + 0.6)
    assert live["active"] is True
    assert live["slice_index"] == 2
    assert live["delta_count"] == 1
    assert live["baseline_exact_total_tokens"] == 100
    assert live["input_source"] == "previous_exact_context+visible_input"
    assert live["session_tokens_lower_bound"] >= 100
    payload = status.to_dict(now_mono=now + 0.6)
    assert payload["context_used_tokens"] == live["live_tokens_likely_p90"]
    assert payload["context_usage_quality"] == "estimated_p90"
    assert payload["context_used_pct"] == round(
        live["live_tokens_likely_p90"] / 10,
        2,
    )


def test_completed_tool_output_is_counted_for_the_next_model_call_privately():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-tools", mono=now)
    status.set_token_usage(
        {
            "last": {
                "totalTokens": 110,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 10,
                "reasoningOutputTokens": 4,
            },
            "total": {
                "totalTokens": 110,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 10,
                "reasoningOutputTokens": 4,
            },
        },
        mono=now + 0.1,
    )
    secret_result = "private web result that must never enter live_status.json"
    status.item_started("search-1", "webSearch", mono=now + 0.2)
    status.item_completed(
        "search-1",
        item={
            "id": "search-1",
            "type": "webSearch",
            "results": [{"title": secret_result, "url": "https://example.test"}],
        },
        mono=now + 0.3,
    )

    payload = status.to_dict(now_mono=now + 0.4)
    live = payload["inflight_token_estimate"]
    assert live["active"] is True
    assert live["input_tool_context_tokens"] > 0
    assert live["input_tokens_estimated"] > 110
    assert live["input_source"] == (
        "previous_exact_context+tool_context+visible_input"
    )
    assert secret_result not in json.dumps(payload, ensure_ascii=False)


def test_codex_preflight_estimate_is_visible_then_calibrates_the_next_call():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-preflight", mono=now)
    assert status.observe_preflight_input_estimate(
        90,
        turn_id="turn-preflight",
        model="gpt-5.4",
        mono=now + 0.1,
    )

    first = status.inflight_to_dict(now_mono=now + 0.2)
    assert first["input_tokens_estimated"] == 90
    assert first["input_preflight_tokens_raw"] == 90
    assert first["input_source"] == "codex_preflight_estimate"
    assert first["confidence"] == "low"

    status.set_token_usage(
        {
            "last": {
                "totalTokens": 120,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 20,
                "reasoningOutputTokens": 5,
            },
            "total": {
                "totalTokens": 120,
                "inputTokens": 100,
                "cachedInputTokens": 20,
                "outputTokens": 20,
                "reasoningOutputTokens": 5,
            },
        },
        mono=now + 0.3,
    )
    assert status.inflight_last_reconciliation is not None
    assert (
        status.inflight_last_reconciliation["preflight_input_residual_tokens"]
        == 10
    )

    status.item_started("tool-1", "commandExecution", mono=now + 0.4)
    status.item_completed(
        "tool-1",
        item={
            "id": "tool-1",
            "type": "commandExecution",
            "aggregatedOutput": "ok",
            "exitCode": 0,
        },
        mono=now + 0.5,
    )
    assert status.observe_preflight_input_estimate(
        190,
        turn_id="turn-preflight",
        model="gpt-5.4",
        mono=now + 0.6,
    )

    second = status.inflight_to_dict(now_mono=now + 0.7)
    assert second["input_tokens_estimated"] == 200
    assert second["input_tokens_estimated_p90"] == 200
    assert second["input_source"] == "codex_preflight_calibrated"
    assert second["input_calibration_sample_count"] == 1


def test_request_body_tokenization_overrides_byte_estimate_and_calibrates_separately():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-request-tap-1", mono=now)
    assert status.observe_preflight_input_estimate(
        90,
        source="codex_preflight",
        mono=now + 0.1,
    )
    assert status.observe_preflight_input_estimate(
        110,
        model="gpt-5.4",
        source="request_body_tokenized",
        tokenizer_source="tokenizer-family-est",
        component_tokens={"instructions": 20, "input": 50, "tools": 35},
        context_complete=True,
        mono=now + 0.2,
    )
    # A later lower-quality trace cannot replace the full request observation.
    assert not status.observe_preflight_input_estimate(
        95,
        source="codex_preflight",
        mono=now + 0.3,
    )

    live = status.inflight_to_dict(now_mono=now + 0.4)
    assert live["input_tokens_estimated"] == 110
    assert live["input_source"] == "request_body_tokenized"
    assert live["input_estimate_observation_source"] == "request_body_tokenized"
    assert live["input_request_tokenizer_source"] == "tokenizer-family-est"
    assert live["input_request_component_tokens"] == {
        "instructions": 20,
        "input": 50,
        "tools": 35,
    }
    assert live["input_request_context_complete"] is True

    status.set_token_usage(
        {
            "last": {
                "totalTokens": 140,
                "inputTokens": 120,
                "cachedInputTokens": 20,
                "outputTokens": 20,
                "reasoningOutputTokens": 5,
            },
            "total": {
                "totalTokens": 140,
                "inputTokens": 120,
                "cachedInputTokens": 20,
                "outputTokens": 20,
                "reasoningOutputTokens": 5,
            },
        },
        mono=now + 0.5,
    )
    reconciliation = status.inflight_last_reconciliation
    assert reconciliation is not None
    assert reconciliation["input_estimate_source"] == "request_body_tokenized"
    assert reconciliation["preflight_input_residual_tokens"] == 10
    assert status.request_input_estimate_residual_samples == {
        "request_body_tokenized": [10]
    }
    assert status.input_estimate_residual_samples == []

    status.turn_completed("turn-request-tap-1", mono=now + 0.6)
    status.turn_started("turn-request-tap-2", mono=now + 0.7)
    assert status.observe_preflight_input_estimate(
        200,
        source="request_body_tokenized",
        tokenizer_source="tokenizer-family-est",
        context_complete=True,
        mono=now + 0.8,
    )
    calibrated = status.inflight_to_dict(now_mono=now + 0.9)
    assert calibrated["input_tokens_estimated"] == 210
    assert calibrated["input_source"] == "request_body_tokenized_calibrated"
    assert calibrated["input_calibration_sample_count"] == 1


def test_partial_request_body_does_not_displace_complete_codex_preflight():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-partial-request", mono=now)
    assert status.observe_preflight_input_estimate(
        500,
        source="codex_preflight",
        mono=now + 0.1,
    )
    assert not status.observe_preflight_input_estimate(
        80,
        source="request_body_partial",
        tokenizer_source="tokenizer-family-est",
        component_tokens={"input": 80},
        context_complete=False,
        mono=now + 0.2,
    )
    live = status.inflight_to_dict(now_mono=now + 0.3)
    assert live["input_tokens_estimated"] == 500
    assert live["input_source"] == "codex_preflight_estimate"


def test_partial_request_calibration_cannot_skew_complete_tokenized_body():
    status = LiveSessionStatus(model="gpt-5.4")
    status.request_input_estimate_residual_samples["request_body_partial"] = [
        10_000
    ]
    now = time.monotonic()
    status.turn_started("turn-complete-after-partial", mono=now)
    assert status.observe_preflight_input_estimate(
        240,
        source="request_body_tokenized",
        tokenizer_source="tokenizer-family-est",
        context_complete=True,
        mono=now + 0.1,
    )

    live = status.inflight_to_dict(now_mono=now + 0.2)
    assert live["input_tokens_estimated"] == 240
    assert live["input_calibration_sample_count"] == 0


def test_provider_pdf_preflight_is_exact_and_late_callbacks_are_ignored():
    status = LiveSessionStatus(model="gpt-5.4")
    status.input_estimate_residual_samples[:] = [500]
    now = time.monotonic()
    status.turn_started("turn-pdf", mono=now)
    assert status.observe_preflight_input_estimate(
        500,
        source="codex_preflight",
        mono=now + 0.1,
    )
    # The lower-quality local observation contributes privacy-safe modality
    # metadata without displacing the better Codex count.
    assert status.observe_preflight_input_estimate(
        80,
        source="request_body_partial",
        request_id="tap-1",
        modality_counts={"pdf": 1, "image": 2},
        provider_count_status="pending",
        context_complete=False,
        mono=now + 0.2,
    )
    partial = status.inflight_to_dict(now_mono=now + 0.3)
    assert partial["input_tokens_estimated"] == 1_000
    assert partial["input_modality_counts"] == {"pdf": 1, "image": 2}

    assert status.observe_preflight_input_estimate(
        1_200,
        source="provider_preflight_exact",
        tokenizer_source="provider",
        request_id="tap-1",
        modality_counts={"pdf": 1, "image": 2},
        text_input_tokens=200,
        multimodal_input_tokens=1_000,
        provider_count_latency_ms=37.25,
        provider_count_status="exact_with_breakdown",
        context_complete=True,
        mono=now + 0.4,
    )
    exact = status.inflight_to_dict(now_mono=now + 0.5)
    assert exact["input_tokens_estimated"] == 1_200
    assert exact["input_tokens_estimated_p90"] == 1_200
    assert exact["input_source"] == "provider_preflight_exact"
    assert exact["input_quality"] == "provider_exact_preflight"
    assert exact["input_text_tokens_exact"] == 200
    assert exact["input_multimodal_tokens_derived"] == 1_000
    assert exact["input_provider_count_latency_ms"] == 37.25
    assert exact["input_provider_count_status"] == "exact_with_breakdown"
    assert exact["live_tokens_lower_bound"] == 1_200
    assert exact["confidence"] == "low"
    assert exact["input_calibration_sample_count"] == 0

    status.set_token_usage(
        {
            "last": {
                "totalTokens": 1_210,
                "inputTokens": 1_200,
                "cachedInputTokens": 0,
                "outputTokens": 10,
                "reasoningOutputTokens": 2,
            },
            "total": {
                "totalTokens": 1_210,
                "inputTokens": 1_200,
                "cachedInputTokens": 0,
                "outputTokens": 10,
                "reasoningOutputTokens": 2,
            },
        },
        mono=now + 0.6,
    )
    reconciliation = status.inflight_last_reconciliation
    assert reconciliation is not None
    assert reconciliation["input_estimate_source"] == "provider_preflight_exact"
    assert reconciliation["preflight_input_residual_tokens"] == 0
    assert reconciliation["input_modality_counts"] == {"pdf": 1, "image": 2}
    assert status.input_estimate_residual_samples == [500]

    # The parallel count result must not resurrect a completed provider slice.
    assert not status.observe_preflight_input_estimate(
        1_200,
        source="provider_preflight_exact",
        request_id="tap-1",
        modality_counts={"pdf": 1, "image": 2},
        mono=now + 0.7,
    )
    assert not status.has_active_inflight()


def test_local_tool_pauses_time_based_hidden_estimate():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-1", mono=now)
    status.item_started("tool-1", "commandExecution", mono=now + 1.0)

    paused = status.inflight_to_dict(now_mono=now + 100.0)
    assert paused["paused"] is True
    assert paused["active_elapsed_seconds"] == 1.0
    assert status.activity(now_mono=now + 100.0) == "local_tool"

    status.item_completed("tool-1", mono=now + 101.0)
    resumed = status.inflight_to_dict(now_mono=now + 102.0)
    assert resumed["paused"] is False
    assert resumed["active_elapsed_seconds"] == 2.0


def test_live_status_exposes_redacted_command_lifecycle_and_tool_counts():
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-tools", thread_id="thread-tools", mono=now)

    consume_envelope(
        status,
        _env(
            10,
            "server_to_client",
            {
                "method": "item/started",
                "params": {
                    "threadId": "thread-tools",
                    "turnId": "turn-tools",
                    "item": {
                        "id": "command-1",
                        "type": "commandExecution",
                        "status": "inProgress",
                        "command": "pytest -q --api_key=super-secret-value",
                    },
                },
            },
        ),
    )

    running = status.to_dict(now_mono=now + 1.0)["tool_usage"]
    assert running["total_calls"] == 1
    assert running["command_calls"] == 1
    assert running["active_calls"] == 1
    assert running["recent"][0]["status"] == "inProgress"
    assert "super-secret-value" not in running["recent"][0]["command"]
    assert "[REDACTED]" in running["recent"][0]["command"]

    consume_envelope(
        status,
        _env(
            11,
            "server_to_client",
            {
                "method": "item/completed",
                "params": {
                    "threadId": "thread-tools",
                    "turnId": "turn-tools",
                    "item": {
                        "id": "command-1",
                        "type": "commandExecution",
                        "status": "completed",
                        "command": "pytest -q --api_key=super-secret-value",
                        "exitCode": 0,
                    },
                },
            },
        ),
    )

    completed = status.to_dict(now_mono=now + 2.0)["tool_usage"]
    assert completed["total_calls"] == 1
    assert completed["completed_calls"] == 1
    assert completed["failed_calls"] == 0
    assert completed["active_calls"] == 0
    assert completed["recent"][0]["status"] == "completed"
    assert completed["recent"][0]["exit_code"] == 0
    assert "_started_at_mono" not in completed["recent"][0]
