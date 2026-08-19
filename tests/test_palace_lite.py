from __future__ import annotations

import json
from pathlib import Path

import pytest

from codexscope.hidden_token_estimator import HiddenTokenSample
from codexscope.palace_lite import (
    VisibleSemanticSnapshot,
    align_semantic_snapshots,
    causal_history_features,
    load_visible_semantic_snapshots,
    normalize_visible_text,
    snapshot_documents,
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
                "last_token_usage": {
                    "input_tokens": 100,
                    "output_tokens": reasoning + 10,
                    "reasoning_output_tokens": reasoning,
                }
            },
        },
    }


def test_loader_uses_visible_text_but_skips_reasoning_payload(tmp_path: Path):
    rollout = tmp_path / "rollout-one.jsonl"
    _write(
        rollout,
        [
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "VISIBLE PROMPT"}],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "reasoning",
                    "summary": [{"text": "FORBIDDEN SUMMARY"}],
                    "encrypted_content": "FORBIDDEN ENCRYPTED CONTENT",
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call",
                    "name": "exec",
                    "input": "VISIBLE TOOL ARGUMENT",
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "custom_tool_call_output",
                    "output": "VISIBLE TOOL RESULT",
                },
            },
            _usage("2026-01-01T00:00:01Z", 25),
            {
                "type": "response_item",
                "payload": {
                    "type": "reasoning",
                    "summary": [{"text": "SECOND FORBIDDEN SUMMARY"}],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "VISIBLE ANSWER"}],
                },
            },
            _usage("2026-01-01T00:00:02Z", 12),
        ],
    )

    snapshots, stats = load_visible_semantic_snapshots(tmp_path, max_chars=512)

    assert stats.snapshots_loaded == 2
    assert stats.ignored_reasoning_items == 2
    first, second = snapshots
    assert "VISIBLE PROMPT" in first.request_text
    assert "VISIBLE TOOL ARGUMENT" in first.response_text
    assert "VISIBLE TOOL RESULT" not in first.response_text
    assert "VISIBLE TOOL RESULT" in second.request_text
    assert "VISIBLE ANSWER" in second.response_text
    assert "FORBIDDEN" not in repr(snapshots)


def test_alignment_uses_session_and_call_index(tmp_path: Path):
    rollout = tmp_path / "rollout-one.jsonl"
    _write(
        rollout,
        [
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": "prompt",
                },
            },
            _usage("2026-01-01T00:00:01Z", 10),
        ],
    )
    snapshots, _ = load_visible_semantic_snapshots(tmp_path)
    sample = HiddenTokenSample(
        session_id="rollout-one.jsonl",
        timestamp="2026-01-01T00:00:01Z",
        timestamp_epoch=1.0,
        model="model",
        effort="high",
        input_tokens=100,
        cached_input_tokens=0,
        output_tokens=20,
        reasoning_tokens=10,
        visible_output_tokens=10,
        context_window=1_000,
        session_call_index=0,
        turn_index=0,
        turn_call_index=0,
        has_previous_call_in_turn=0,
        previous_reasoning_tokens=0,
        previous_visible_output_tokens=0,
    )

    assert align_semantic_snapshots([sample], snapshots) == snapshots
    with pytest.raises(ValueError, match="missing"):
        align_semantic_snapshots(
            [
                HiddenTokenSample(
                    **{
                        **sample.__dict__,
                        "session_call_index": 1,
                    }
                )
            ],
            snapshots,
        )


def test_normalization_bounds_and_masks_volatile_identifiers():
    normalized = normalize_visible_text(
        "prefix 12345678 0123456789abcdef0123456789abcdef " + "x" * 300,
        max_chars=128,
    )

    assert len(normalized) <= 128
    assert "12345678" not in normalized
    assert "0123456789abcdef0123456789abcdef" not in normalized


def test_documents_include_response_only_at_completion():
    snapshot = VisibleSemanticSnapshot(
        session_id="session",
        session_call_index=0,
        request_text="VISIBLE REQUEST",
        response_text="VISIBLE RESPONSE",
        response_part_count=1,
        tool_call_count=0,
    )

    request_document = snapshot_documents([snapshot], include_response=False)[0]
    completion_document = snapshot_documents([snapshot], include_response=True)[0]

    assert "VISIBLE REQUEST" in request_document
    assert "VISIBLE RESPONSE" not in request_document
    assert "VISIBLE RESPONSE" in completion_document


def test_causal_history_never_uses_current_or_future_label():
    def sample(index: int, reasoning: int) -> HiddenTokenSample:
        return HiddenTokenSample(
            session_id="session",
            timestamp=f"2026-01-01T00:00:0{index}Z",
            timestamp_epoch=float(index),
            model="model",
            effort="high",
            input_tokens=100 + index,
            cached_input_tokens=50,
            output_tokens=reasoning + 10,
            reasoning_tokens=reasoning,
            visible_output_tokens=10,
            context_window=1_000,
            session_call_index=index,
            turn_index=0,
            turn_call_index=index,
            has_previous_call_in_turn=int(index > 0),
            previous_reasoning_tokens=0,
            previous_visible_output_tokens=0,
        )

    original = [sample(0, 10), sample(1, 20), sample(2, 30)]
    changed_current = [sample(0, 10), sample(1, 20), sample(2, 9_999)]

    features = causal_history_features(original)
    changed = causal_history_features(changed_current)

    assert features[0].prior_call_count == 0
    assert features[1].last_reasoning_tokens == 10
    assert features[2].last_reasoning_tokens == 20
    assert features[2] == changed[2]
