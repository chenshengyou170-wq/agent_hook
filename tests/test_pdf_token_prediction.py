from __future__ import annotations

import http.client
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from codexscope.live_status import LiveSessionStatus
from codexscope.request_token_tap import (
    RequestTokenTap,
    estimate_openai_request_input,
    summarize_openai_request_modalities,
)


def _pdf_payload() -> dict:
    return {
        "model": "gpt-5.4",
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_file",
                        "filename": "analysis.pdf",
                        "file_data": (
                            "data:application/pdf;base64,private-pdf-data"
                        ),
                    },
                    {"type": "input_text", "text": "Summarize it"},
                ],
            }
        ],
        "stream": True,
        "store": False,
        "max_output_tokens": 64,
        "include": ["reasoning.encrypted_content"],
    }


@contextmanager
def _running_upstream(*, count_supported: bool = True):
    requests: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, _format: str, *_args: object) -> None:
            return

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            payload = json.loads(raw)
            requests.append(
                {
                    "path": self.path,
                    "payload": payload,
                    "authorization": self.headers.get("Authorization"),
                }
            )
            if self.path == "/v1/responses/input_tokens":
                if not count_supported:
                    body = b'{"error":"unsupported"}'
                    status = 404
                elif set(payload) - {
                    "conversation",
                    "input",
                    "instructions",
                    "model",
                    "parallel_tool_calls",
                    "personality",
                    "previous_response_id",
                    "reasoning",
                    "text",
                    "tool_choice",
                    "tools",
                    "truncation",
                }:
                    body = b'{"error":"unknown generation-only field"}'
                    status = 400
                else:
                    serialized = json.dumps(payload)
                    count = 1_200 if "input_file" in serialized else 200
                    body = json.dumps(
                        {
                            "object": "response.input_tokens",
                            "input_tokens": count,
                        }
                    ).encode()
                    status = 200
            else:
                body = b'{"id":"resp-test","status":"completed"}'
                status = 200
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/v1", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _post_pdf(tap: RequestTokenTap) -> int:
    local = tap.local_base_url.removeprefix("http://")
    host_port, base_path = local.split("/", 1)
    host, port = host_port.rsplit(":", 1)
    connection = http.client.HTTPConnection(host, int(port), timeout=3)
    try:
        connection.request(
            "POST",
            f"/{base_path}/responses",
            body=json.dumps(_pdf_payload()).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer fake-test-token",
            },
        )
        response = connection.getresponse()
        response.read()
        return response.status
    finally:
        connection.close()


def test_pdf_payload_is_private_in_local_estimate_and_exact_at_provider() -> None:
    assert summarize_openai_request_modalities(
        {"input": [{"type": "input_file", "file_id": "file-test"}]}
    ) == {"file": 1}
    assert summarize_openai_request_modalities(
        {
            "input": [
                {
                    "type": "input_file",
                    "filename": "report.pdf",
                    "file_id": "file-test",
                }
            ]
        }
    ) == {"pdf": 1}
    locally_counted: list[str] = []
    local = estimate_openai_request_input(
        _pdf_payload(),
        token_counter=lambda text: locally_counted.append(text) or len(text),
        token_counter_source="character-test",
    )
    assert local is not None
    assert local.context_complete is False
    assert local.modality_counts == {"pdf": 1}
    assert "private-pdf-data" not in "\n".join(locally_counted)

    estimates = []
    breakdown_ready = threading.Event()

    def observe(estimate) -> None:
        estimates.append(estimate)
        if estimate.provider_count_status == "exact_with_breakdown":
            breakdown_ready.set()

    with _running_upstream() as (upstream_url, requests):
        tap = RequestTokenTap(
            upstream_url,
            on_input_estimate=observe,
            provider_count_timeout_s=3,
        ).start()
        try:
            assert _post_pdf(tap) == 200
            assert breakdown_ready.wait(3)
            local_estimate = estimates[0]
            exact = estimates[-1]
            assert local_estimate.provider_count_status == "pending"
            assert exact.source == "provider_preflight_exact"
            assert exact.request_id == local_estimate.request_id
            assert exact.input_tokens == 1_200
            assert exact.text_input_tokens == 200
            assert exact.multimodal_input_tokens == 1_000
            assert exact.context_complete is True
            assert exact.provider_count_latency_ms is not None

            counts = [
                row
                for row in requests
                if row["path"] == "/v1/responses/input_tokens"
            ]
            generations = [
                row for row in requests if row["path"] == "/v1/responses"
            ]
            assert len(counts) == 2
            assert len(generations) == 1
            expected_count_payload = {
                "model": _pdf_payload()["model"],
                "input": _pdf_payload()["input"],
            }
            assert counts[0]["payload"] == expected_count_payload
            assert "private-pdf-data" not in json.dumps(counts[1]["payload"])
            assert generations[0]["payload"] == _pdf_payload()
            assert all(
                row["authorization"] == "Bearer fake-test-token"
                for row in requests
            )
            stats = tap.stats_dict()
            assert stats["provider_count_success_count"] == 1
            assert stats["provider_breakdown_success_count"] == 1
            assert "private-pdf-data" not in json.dumps(stats)
        finally:
            tap.stop()


def test_pdf_count_failure_does_not_block_generation() -> None:
    estimates = []
    failure_ready = threading.Event()

    def observe(estimate) -> None:
        estimates.append(estimate)
        if estimate.provider_count_status == "unavailable":
            failure_ready.set()

    with _running_upstream(count_supported=False) as (upstream_url, _requests):
        tap = RequestTokenTap(
            upstream_url,
            on_input_estimate=observe,
            provider_count_timeout_s=3,
        ).start()
        try:
            assert _post_pdf(tap) == 200
            assert failure_ready.wait(3)
            assert estimates[0].provider_count_status == "pending"
            assert estimates[-1].provider_count_status == "unavailable"
            assert all(item.source != "provider_preflight_exact" for item in estimates)
            stats = tap.stats_dict()
            assert stats["provider_count_success_count"] == 0
            assert stats["provider_count_error_count"] == 1
        finally:
            tap.stop()


def test_pdf_exact_count_is_not_calibrated_and_stale_result_is_ignored() -> None:
    status = LiveSessionStatus(model="gpt-5.4")
    status.input_estimate_residual_samples[:] = [500]
    now = time.monotonic()
    status.turn_started("turn-pdf", mono=now)
    assert status.observe_preflight_input_estimate(
        80,
        source="request_body_partial",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        provider_count_status="pending",
        context_complete=False,
        mono=now + 0.1,
    )
    assert status.observe_preflight_input_estimate(
        1_200,
        source="provider_preflight_exact",
        tokenizer_source="provider",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        text_input_tokens=200,
        multimodal_input_tokens=1_000,
        provider_count_latency_ms=37.25,
        provider_count_status="exact_with_breakdown",
        context_complete=True,
        mono=now + 0.2,
    )
    live = status.inflight_to_dict(now_mono=now + 0.3)
    assert live["input_tokens_estimated"] == 1_200
    assert live["input_tokens_estimated_p90"] == 1_200
    assert live["input_quality"] == "provider_exact_preflight"
    assert live["input_multimodal_tokens_derived"] == 1_000
    assert live["live_tokens_lower_bound"] == 1_200
    assert live["input_calibration_sample_count"] == 0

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
        mono=now + 0.4,
    )
    assert status.input_estimate_residual_samples == [500]
    assert not status.observe_preflight_input_estimate(
        1_200,
        source="provider_preflight_exact",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        mono=now + 0.5,
    )
    assert not status.has_active_inflight()

    # It is still stale if a later provider slice has already started.
    assert status.observe_preflight_input_estimate(
        90,
        source="request_body_partial",
        request_id="tap-2",
        modality_counts={"pdf": 1},
        provider_count_status="pending",
        mono=now + 0.6,
    )
    assert status.has_active_inflight()
    assert not status.observe_preflight_input_estimate(
        1_200,
        source="provider_preflight_exact",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        mono=now + 0.7,
    )
    next_slice = status.inflight_to_dict(now_mono=now + 0.8)
    assert next_slice["input_estimate_observation_source"] == "request_body_partial"


def test_pdf_provider_unavailable_state_keeps_the_local_estimate() -> None:
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-pdf-fallback", mono=now)
    assert status.observe_preflight_input_estimate(
        80,
        source="request_body_partial",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        provider_count_status="pending",
        context_complete=False,
        mono=now + 0.1,
    )
    assert status.observe_preflight_input_estimate(
        80,
        source="request_body_partial",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        provider_count_latency_ms=12.5,
        provider_count_status="unavailable",
        context_complete=False,
        mono=now + 0.2,
    )
    live = status.inflight_to_dict(now_mono=now + 0.3)
    assert live["input_quality"] == "estimated"
    assert live["input_request_context_complete"] is False
    assert live["input_provider_count_status"] == "unavailable"
    assert live["input_provider_count_latency_ms"] == 12.5
    assert live["input_modality_counts"] == {"pdf": 1}


def test_live_dashboard_contains_pdf_token_breakdown() -> None:
    template = (
        Path(__file__).parents[1]
        / "src"
        / "codexscope"
        / "templates"
        / "live_status.html"
    ).read_text(encoding="utf-8")
    assert "PDF / 图片分析任务 Token" in template
    assert 'id="multimodal-panel"' in template
    assert "media_token_task" in template
    assert "media_input_tokens_derived" in template
    assert "provider_exact_plus_local_estimate" in template
    assert "预检不可用" not in template
