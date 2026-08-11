from __future__ import annotations

import io
from typing import Any

import pytest

from codexscope.proxy_usage import (
    ProxyUsageMeter,
    ResidualCalibrator,
    default_token_counter,
)
from codexscope.usage_stream_demo import (
    build_proxy_demo_events,
    consume_proxy_demo_stream,
    start_demo_server,
    stop_demo_server,
)


def _event(sequence_number: int, event_type: str, **payload: Any) -> dict[str, Any]:
    return {
        "type": event_type,
        "sequence_number": sequence_number,
        **payload,
    }


def _created(sequence_number: int = 0) -> dict[str, Any]:
    return _event(
        sequence_number,
        "response.created",
        response={
            "id": "resp_test",
            "model": "test-model",
            "status": "in_progress",
            "max_output_tokens": 20,
            "usage": None,
        },
    )


def test_logprob_entries_are_an_observed_visible_token_count():
    calibrator = ResidualCalibrator(
        residual_samples=[4, 6, 8],
        typical_first_text_s=2.0,
        queue_grace_s=0.0,
    )
    meter = ProxyUsageMeter(
        model="test-model",
        token_counter=len,
        calibrator=calibrator,
    )
    meter.consume("response.created", _created(), elapsed_s=0.0)
    before_text = meter.estimate_output(1.0)
    assert before_text.observed_tokens == 0
    assert before_text.likely_p50_tokens == 3
    assert before_text.likely_p90_tokens == 6
    assert before_text.confidence == "low"

    meter.consume(
        "response.output_text.delta",
        _event(
            1,
            "response.output_text.delta",
            delta="hello",
            logprobs=[{"token": "hel"}, {"token": "lo"}],
        ),
        elapsed_s=2.0,
    )
    estimate = meter.estimate_output(2.0)
    assert estimate.observed_tokens == 2
    assert estimate.observed_source == "logprobs-observed"
    assert estimate.likely_p50_tokens == 8
    assert estimate.likely_p90_tokens == 10


def test_missing_logprobs_retokenizes_the_complete_prefix():
    counted_prefixes: list[str] = []

    def count_characters(text: str) -> int:
        counted_prefixes.append(text)
        return len(text)

    meter = ProxyUsageMeter(model="test-model", token_counter=count_characters)
    meter.consume("response.created", _created(), elapsed_s=0.0)
    meter.consume(
        "response.output_text.delta",
        _event(1, "response.output_text.delta", delta="ab"),
        elapsed_s=0.1,
    )
    meter.consume(
        "response.output_text.delta",
        _event(
            2,
            "response.output_text.delta",
            delta="cd",
            logprobs=[{"token": "cd"}],
        ),
        elapsed_s=0.2,
    )

    assert counted_prefixes == ["ab", "abcd"]
    assert meter.text_tokens == 4
    assert meter.observed_source == "custom-tokenizer-est"


def test_installed_tiktoken_supports_dotted_gpt5_family_fallback():
    tiktoken = pytest.importorskip("tiktoken")
    text = "CodexScope 正在实时计算 token。"
    counter, source = default_token_counter("gpt-5.4")

    assert source == "tokenizer-family-est"
    encoding = tiktoken.get_encoding("o200k_base")
    assert counter(text) == len(encoding.encode_ordinary(text))
    assert counter("<|endoftext|>") == len(
        encoding.encode_ordinary("<|endoftext|>")
    )


def test_completed_usage_reconciles_and_adds_a_clean_residual_sample():
    calibrator = ResidualCalibrator(residual_samples=[1])
    meter = ProxyUsageMeter(
        model="test-model",
        token_counter=len,
        calibrator=calibrator,
    )
    meter.set_exact_input_tokens(10)
    meter.consume("response.created", _created(), elapsed_s=0.0)
    meter.consume(
        "response.output_text.delta",
        _event(
            1,
            "response.output_text.delta",
            delta="ok",
            logprobs=[{"token": "o"}, {"token": "k"}],
        ),
        elapsed_s=0.2,
    )
    meter.consume(
        "response.completed",
        _event(
            2,
            "response.completed",
            response={
                "id": "resp_test",
                "status": "completed",
                "usage": {
                    "input_tokens": 10,
                    "input_tokens_details": {"cached_tokens": 3},
                    "output_tokens": 8,
                    "output_tokens_details": {"reasoning_tokens": 4},
                    "total_tokens": 18,
                },
            },
        ),
        elapsed_s=0.4,
    )

    assert meter.completed is True
    assert meter.calibration_residual == 6
    assert calibrator.residual_samples[-1] == 6
    assert "official exact/final" in meter.format_line(0.4)


def test_proxy_loopback_counts_input_observes_output_and_reconciles():
    server, thread, url = start_demo_server(
        delay_s=0,
        events=build_proxy_demo_events(),
        input_tokens=148,
        input_count_delay_s=0,
    )
    output = io.StringIO()
    try:
        meter = consume_proxy_demo_stream(
            url,
            mode="plain",
            output=output,
            refresh_s=0.01,
        )
    finally:
        stop_demo_server(server, thread)

    assert meter.preflight_input_tokens == 148
    assert meter.completed is True
    assert meter.observed_output_tokens == 30
    assert meter.calibration_residual == 56
    assert meter.text == (
        "远端 API 只提供可见 delta，代理并行精确计算输入，"
        "实时累计可观察 token，结束后再用官方 usage 校准。"
    )
    rendered = output.getvalue()
    assert "proxy.input_tokens.counted" in rendered
    assert "logprobs-observed" in rendered
    assert "estimated incl hidden" in rendered
    assert "official exact/final" in rendered
