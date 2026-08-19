from __future__ import annotations

import json
from pathlib import Path

import pytest

from codexscope.hidden_token_estimator import (
    HiddenTokenSample,
    chronological_session_split,
    conformal_upper_adjustment,
    load_rollout_samples,
    point_metrics,
    upper_bound_metrics,
)


def _write_events(path: Path, events: list[object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        event if isinstance(event, str) else json.dumps(event, ensure_ascii=False)
        for event in events
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _sample(session: str, timestamp: float, reasoning: int = 10):
    return HiddenTokenSample(
        session_id=session,
        timestamp=f"2026-01-01T00:00:{int(timestamp):02d}Z",
        timestamp_epoch=timestamp,
        model="model-a",
        effort="high",
        input_tokens=100,
        cached_input_tokens=0,
        output_tokens=reasoning + 5,
        reasoning_tokens=reasoning,
        visible_output_tokens=5,
        context_window=1000,
        session_call_index=0,
        turn_index=0,
        turn_call_index=0,
        has_previous_call_in_turn=0,
        previous_reasoning_tokens=0,
        previous_visible_output_tokens=0,
    )


def test_loader_retains_only_metadata_and_numeric_usage(tmp_path: Path):
    rollout = tmp_path / "2026" / "01" / "rollout-private.jsonl"
    _write_events(
        rollout,
        [
            "not-json",
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "type": "session_meta",
                "payload": {
                    "context_window": 200_000,
                    "base_instructions": "SECRET SYSTEM PROMPT",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:01Z",
                "type": "turn_context",
                "payload": {
                    "turn_id": "turn-1",
                    "model": "gpt-test",
                    "effort": "high",
                    "summary": "SECRET SUMMARY",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:02Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "content": "SECRET USER OR ASSISTANT TEXT",
                },
            },
            {
                "timestamp": "2026-01-01T00:00:03Z",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "model_context_window": 250_000,
                        "last_token_usage": {
                            "input_tokens": 100,
                            "cached_input_tokens": 80,
                            "output_tokens": 35,
                            "reasoning_output_tokens": 21,
                        },
                    },
                },
            },
            {
                "timestamp": "2026-01-01T00:00:04Z",
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "model_context_window": 250_000,
                        "last_token_usage": {
                            "input_tokens": 120,
                            "cached_input_tokens": 96,
                            "output_tokens": 12,
                            "reasoning_output_tokens": 5,
                        },
                    },
                },
            },
        ],
    )

    samples, stats = load_rollout_samples(tmp_path)

    assert stats.samples_loaded == 2
    assert stats.malformed_json_lines == 1
    first, second = samples
    assert first.model == "gpt-test"
    assert first.reasoning_tokens == 21
    assert first.visible_output_tokens == 14
    assert first.context_window == 250_000
    assert second.has_previous_call_in_turn == 1
    assert second.previous_reasoning_tokens == 21
    assert second.previous_visible_output_tokens == 14
    serialized = repr(samples)
    assert "SECRET" not in serialized
    assert "content" not in first.__dataclass_fields__


def test_chronological_split_keeps_sessions_disjoint():
    samples = []
    for session_index in range(10):
        samples.extend(
            _sample(f"session-{session_index}", session_index * 10 + offset)
            for offset in range(3)
        )

    split = chronological_session_split(samples)
    train_sessions = {sample.session_id for sample in split.train}
    calibration_sessions = {sample.session_id for sample in split.calibration}
    test_sessions = {sample.session_id for sample in split.test}

    assert train_sessions.isdisjoint(calibration_sessions)
    assert train_sessions.isdisjoint(test_sessions)
    assert calibration_sessions.isdisjoint(test_sessions)
    assert train_sessions | calibration_sessions | test_sessions == {
        f"session-{index}" for index in range(10)
    }
    assert max(sample.timestamp_epoch for sample in split.train) < min(
        sample.timestamp_epoch for sample in split.calibration
    )
    assert max(sample.timestamp_epoch for sample in split.calibration) < min(
        sample.timestamp_epoch for sample in split.test
    )


def test_point_metrics_define_accuracy_on_positive_targets():
    metrics = point_metrics([0, 10, 20, 30], [0, 11, 16, 41])

    assert metrics["mae_tokens"] == pytest.approx(4.0)
    assert metrics["within_10_percent_positive"] == pytest.approx(1 / 3)
    assert metrics["within_20_percent_positive"] == pytest.approx(2 / 3)
    assert metrics["within_33_percent_positive"] == pytest.approx(2 / 3)
    assert metrics["within_factor_2_positive"] == 1.0


def test_conformal_adjustment_moves_upper_bound_to_calibration_quantile():
    actual = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    raw_upper = [value - 5 for value in actual]

    adjustment = conformal_upper_adjustment(actual, raw_upper, coverage=0.9)
    metrics = upper_bound_metrics(
        actual, [upper + adjustment for upper in raw_upper]
    )

    assert adjustment == 5
    assert metrics["coverage"] == 1.0
