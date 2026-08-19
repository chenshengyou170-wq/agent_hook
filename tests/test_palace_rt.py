from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from codexscope.hidden_token_estimator import HiddenTokenSample, load_rollout_samples
from codexscope.palace_rt import (
    BlackBoxPLPEstimator,
    CheckpointSample,
    TemporalCallTrace,
    TemporalObservation,
    _BBPLPFeatureEncoder,
    _CheckpointFeatureEncoder,
    build_checkpoint_samples,
    evaluate_palace_rt,
    load_temporal_traces,
)


def _write(path: Path, events: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n",
        encoding="utf-8",
    )


def _usage(timestamp: str, reasoning: int) -> dict[str, object]:
    return {
        "timestamp": timestamp,
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {
                "model_context_window": 10_000,
                "last_token_usage": {
                    "input_tokens": 100,
                    "cached_input_tokens": 50,
                    "output_tokens": reasoning + 10,
                    "reasoning_output_tokens": reasoning,
                },
            },
        },
    }


def _timed_rollout(path: Path) -> None:
    _write(
        path,
        [
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "type": "turn_context",
                "payload": {
                    "turn_id": "turn-one",
                    "model": "model-a",
                    "effort": "high",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "type": "event_msg",
                "payload": {"type": "task_started"},
            },
            {
                "timestamp": "2026-01-01T00:00:00.100Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": "VISIBLE BUT NOT RETAINED",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:02Z",
                "type": "event_msg",
                "payload": {
                    "type": "agent_reasoning",
                    "text": "FORBIDDEN REASONING UPDATE",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:04Z",
                "type": "response_item",
                "payload": {
                    "type": "reasoning",
                    "summary": [{"text": "FORBIDDEN SUMMARY"}],
                    "encrypted_content": "FORBIDDEN ENCRYPTED CONTENT",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:08Z",
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "name": "exec",
                    "input": "FORBIDDEN TOOL ARGUMENT",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:10Z",
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call_output",
                    "output": "FORBIDDEN TOOL OUTPUT",
                },
            },
            _usage("2026-01-01T00:00:10.100Z", 80),
            {
                "timestamp": "2026-01-01T00:00:13Z",
                "type": "response_item",
                "payload": {
                    "type": "reasoning",
                    "summary": [{"text": "SECOND FORBIDDEN SUMMARY"}],
                },
            },
            {
                "timestamp": "2026-01-01T00:00:17Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": "FORBIDDEN ANSWER",
                },
            },
            _usage("2026-01-01T00:00:17.100Z", 40),
        ],
    )


def test_temporal_loader_retains_kinds_and_timestamps_but_no_content(tmp_path: Path):
    _timed_rollout(tmp_path / "rollout-one.jsonl")

    traces, stats = load_temporal_traces(tmp_path)

    assert stats.traces_loaded == 2
    assert traces[0].session_call_index == 0
    assert traces[0].model_duration_seconds == pytest.approx(8.0)
    assert [item.kind for item in traces[0].observations] == [
        "reasoning_update",
        "reasoning_item",
        "tool_call",
    ]
    assert traces[1].session_call_index == 1
    assert traces[1].model_duration_seconds == pytest.approx(7.0)
    serialized = repr(traces)
    assert "FORBIDDEN" not in serialized
    assert "summary" not in serialized
    assert "encrypted" not in serialized


def test_checkpoint_features_never_include_future_events(tmp_path: Path):
    rollout = tmp_path / "rollout-one.jsonl"
    _timed_rollout(rollout)
    samples, _ = load_rollout_samples(tmp_path)
    traces, _ = load_temporal_traces(tmp_path)

    at_three = build_checkpoint_samples(samples, traces, checkpoint_seconds=3.0)
    at_five = build_checkpoint_samples(samples, traces, checkpoint_seconds=5.0)
    first_three = next(row for row in at_three if row.sample.session_call_index == 0)
    first_five = next(row for row in at_five if row.sample.session_call_index == 0)

    assert first_three.reasoning_update_count == 1
    assert first_three.reasoning_item_count == 0
    assert first_three.tool_call_count == 0
    assert first_five.reasoning_update_count == 1
    assert first_five.reasoning_item_count == 1
    assert first_five.tool_call_count == 0
    assert build_checkpoint_samples(samples, traces, checkpoint_seconds=9.0) == []


def test_current_reasoning_label_is_not_an_input_feature(tmp_path: Path):
    _timed_rollout(tmp_path / "rollout-one.jsonl")
    samples, _ = load_rollout_samples(tmp_path)
    traces, _ = load_temporal_traces(tmp_path)
    row = build_checkpoint_samples(samples, traces, checkpoint_seconds=5.0)[0]
    changed = replace(
        row,
        sample=replace(
            row.sample,
            reasoning_tokens=9_999,
            output_tokens=10_009,
        ),
    )
    numpy = pytest.importorskip("numpy")
    encoder = _CheckpointFeatureEncoder(include_temporal=True).fit([row])

    assert numpy.array_equal(encoder.transform([row]), encoder.transform([changed]))


def test_bb_plp_encoder_excludes_token_and_remaining_duration_labels(tmp_path: Path):
    _timed_rollout(tmp_path / "rollout-one.jsonl")
    samples, _ = load_rollout_samples(tmp_path)
    traces, _ = load_temporal_traces(tmp_path)
    row = build_checkpoint_samples(samples, traces, checkpoint_seconds=5.0)[0]
    changed = replace(
        row,
        sample=replace(
            row.sample,
            reasoning_tokens=9_999,
            output_tokens=10_009,
        ),
        remaining_duration_seconds=9_999.0,
    )
    numpy = pytest.importorskip("numpy")
    encoder = _BBPLPFeatureEncoder().fit([row])

    assert numpy.array_equal(encoder.transform([row]), encoder.transform([changed]))
    assert len(row.prefix_dynamics) == 85


def _sample(session_index: int, call_index: int) -> HiddenTokenSample:
    reasoning = 0 if call_index % 5 == 0 else 20 + 5 * call_index + session_index
    timestamp = session_index * 100 + call_index
    return HiddenTokenSample(
        session_id=f"session-{session_index}",
        timestamp=f"2026-01-{session_index + 1:02d}T00:00:{call_index:02d}Z",
        timestamp_epoch=float(timestamp),
        model="model-a",
        effort="high" if session_index % 2 else "max",
        input_tokens=100 + 10 * call_index,
        cached_input_tokens=50,
        output_tokens=reasoning + 10,
        reasoning_tokens=reasoning,
        visible_output_tokens=10,
        context_window=10_000,
        session_call_index=call_index,
        turn_index=call_index // 2,
        turn_call_index=call_index % 2,
        has_previous_call_in_turn=int(call_index % 2 == 1),
        previous_reasoning_tokens=max(0, reasoning - 5),
        previous_visible_output_tokens=10,
    )


def test_end_to_end_evaluation_keeps_selection_calibration_and_test_separate():
    pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    samples = [
        _sample(session_index, call_index)
        for session_index in range(12)
        for call_index in range(8)
    ]
    traces = []
    for sample in samples:
        marker_count = 0 if sample.reasoning_tokens == 0 else 1 + sample.reasoning_tokens // 50
        observations = tuple(
            TemporalObservation(1.0 + index, "reasoning_item")
            for index in range(marker_count)
        ) + (TemporalObservation(7.0, "assistant_item"),)
        traces.append(
            TemporalCallTrace(
                session_id=sample.session_id,
                session_call_index=sample.session_call_index,
                usage_timestamp_epoch=sample.timestamp_epoch,
                model_duration_seconds=7.0,
                usage_delay_seconds=0.1,
                observations=observations,
            )
        )

    report = evaluate_palace_rt(
        samples,
        traces,
        checkpoints=(5.0,),
        max_iter=5,
        minimum_rows=2,
    )

    checkpoint = report["checkpoints"][0]
    assert checkpoint["status"] == "evaluated"
    assert checkpoint["model_selection"]["selected"] in {
        "metadata_direct",
        "temporal_direct",
        "temporal_hurdle",
        "blackbox_plp",
    }
    assert "blackbox_plp" in checkpoint["held_out_test"]
    assert "remaining_duration" in checkpoint["held_out_test"]["blackbox_plp"]
    split = report["split"]
    assert split["development_train"]["sessions"] > 0
    assert split["model_selection"]["sessions"] > 0
    assert split["conformal_calibration"]["sessions"] > 0
    assert split["held_out_test"]["sessions"] > 0


def test_bb_plp_forecast_orders_quantiles_and_bounds_progress():
    pytest.importorskip("numpy")
    pytest.importorskip("sklearn")
    samples = [
        _sample(session_index, call_index)
        for session_index in range(8)
        for call_index in range(8)
    ]
    traces = []
    for sample in samples:
        observations = (
            TemporalObservation(1.0, "reasoning_update"),
            TemporalObservation(3.0, "reasoning_item"),
            TemporalObservation(7.0, "assistant_item"),
        )
        traces.append(
            TemporalCallTrace(
                session_id=sample.session_id,
                session_call_index=sample.session_call_index,
                usage_timestamp_epoch=sample.timestamp_epoch,
                model_duration_seconds=7.0 + sample.session_call_index,
                usage_delay_seconds=0.1,
                observations=observations,
            )
        )
    rows = build_checkpoint_samples(samples, traces, checkpoint_seconds=5.0)
    model = BlackBoxPLPEstimator(max_iter=5, min_samples_leaf=5).fit(rows[:-8])

    forecasts = model.forecast(rows[-8:])

    assert len(forecasts) == 8
    assert all(item.final_reasoning_p90 >= item.final_reasoning_p50 for item in forecasts)
    assert all(
        item.remaining_duration_p90_seconds >= item.remaining_duration_p50_seconds
        for item in forecasts
    )
    assert all(0.0 <= item.progress_p50 <= 1.0 for item in forecasts)
