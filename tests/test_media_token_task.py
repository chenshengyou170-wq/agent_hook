from __future__ import annotations

import time

from codexscope.live_status import LiveSessionStatus
from codexscope.media_token_task import detect_tool_media


def _usage(
    *,
    input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int = 0,
    cumulative_input: int | None = None,
    cumulative_output: int | None = None,
) -> dict:
    total_input = input_tokens if cumulative_input is None else cumulative_input
    total_output = output_tokens if cumulative_output is None else cumulative_output
    return {
        "last": {
            "totalTokens": input_tokens + output_tokens,
            "inputTokens": input_tokens,
            "cachedInputTokens": 0,
            "outputTokens": output_tokens,
            "reasoningOutputTokens": reasoning_tokens,
        },
        "total": {
            "totalTokens": total_input + total_output,
            "inputTokens": total_input,
            "cachedInputTokens": 0,
            "outputTokens": total_output,
            "reasoningOutputTokens": reasoning_tokens,
        },
    }


def test_pdf_task_accumulates_model_calls_and_upgrades_one_request_once() -> None:
    status = LiveSessionStatus(model="gpt-5.4")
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
    first = status.to_dict(now_mono=now + 0.2)["media_token_task"]
    assert first["detected"] is True
    assert first["modalities"] == ["pdf"]
    assert first["direct_media_request_count"] == 1
    assert first["model_call_count"] == 1
    assert first["input_tokens_p50"] == 80
    assert first["media_input_tokens_derived"] == 0
    assert first["media_input_breakdown_quality"] == "local_estimate"

    assert status.observe_preflight_input_estimate(
        1_200,
        source="provider_preflight_exact",
        tokenizer_source="provider",
        request_id="tap-1",
        modality_counts={"pdf": 1},
        text_input_tokens=200,
        multimodal_input_tokens=1_000,
        provider_count_status="exact_with_breakdown",
        context_complete=True,
        mono=now + 0.3,
    )
    upgraded = status.to_dict(now_mono=now + 0.4)["media_token_task"]
    assert upgraded["direct_media_request_count"] == 1
    assert upgraded["model_call_count"] == 1
    assert upgraded["input_tokens_p50"] == 1_200
    assert upgraded["media_input_tokens_derived"] == 1_000
    assert upgraded["media_input_breakdown_quality"] == "provider_exact"

    assert status.set_token_usage(
        _usage(input_tokens=1_200, output_tokens=10, reasoning_tokens=2),
        mono=now + 0.5,
    )
    settled = status.to_dict(now_mono=now + 0.6)["media_token_task"]
    assert settled["quality"] == "official_so_far"
    assert settled["completed_model_call_count"] == 1
    assert settled["official_total_tokens_so_far"] == 1_210

    # A later model call in the same PDF turn is part of the task even when
    # the request body only references already-established context.
    assert status.observe_preflight_input_estimate(
        400,
        source="request_body_tokenized",
        request_id="tap-2",
        modality_counts={},
        context_complete=True,
        mono=now + 0.7,
    )
    running = status.to_dict(now_mono=now + 0.8)["media_token_task"]
    assert running["model_call_count"] == 2
    assert running["input_tokens_p50"] == 1_600
    assert running["total_tokens_p50"] >= 1_610

    assert status.set_token_usage(
        _usage(
            input_tokens=400,
            output_tokens=20,
            reasoning_tokens=5,
            cumulative_input=1_600,
            cumulative_output=30,
        ),
        mono=now + 0.9,
    )
    status.turn_completed("turn-pdf", mono=now + 1.0)
    completed = status.to_dict(now_mono=now + 1.1)["media_token_task"]
    assert completed["quality"] == "official_completed"
    assert completed["model_call_count"] == 2
    assert completed["input_tokens_p50"] == 1_600
    assert completed["output_tokens_p50"] == 30
    assert completed["total_tokens_p50"] == 1_630
    assert completed["media_input_tokens_derived"] == 1_000


def test_image_task_keeps_realtime_estimate_when_provider_count_is_unavailable() -> None:
    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-image", mono=now)
    assert status.observe_preflight_input_estimate(
        90,
        source="request_body_partial",
        request_id="tap-image",
        modality_counts={"image": 1},
        multimodal_input_tokens=1_024,
        multimodal_input_quality="local_estimate",
        provider_count_status="unavailable",
        context_complete=False,
        mono=now + 0.1,
    )

    task = status.to_dict(now_mono=now + 0.2)["media_token_task"]
    assert task["quality"] == "estimated_active"
    assert task["modalities"] == ["image"]
    assert task["input_tokens_p50"] == 90
    assert task["media_input_tokens_derived"] == 1_024
    assert task["media_input_breakdown_quality"] == "local_estimate"
    assert task["provider_count_statuses"] == ["unavailable"]


def test_pdf_command_and_image_view_mark_tool_driven_media_tasks(tmp_path) -> None:
    assert detect_tool_media(
        "commandExecution",
        {"command": "pdftotext report.pdf -"},
    ) == {"pdf": "pdf_command"}
    assert detect_tool_media(
        "commandExecution",
        {"command": "pytest -q"},
    ) == {}

    status = LiveSessionStatus(model="gpt-5.4")
    now = time.monotonic()
    status.turn_started("turn-local-pdf", mono=now)
    status.item_started(
        "tool-pdf",
        "commandExecution",
        item={"command": "pdftotext report.pdf -"},
        mono=now + 0.1,
    )
    pdf_task = status.to_dict(now_mono=now + 0.2)["media_token_task"]
    assert pdf_task["detected"] is True
    assert pdf_task["modalities"] == ["pdf"]
    assert "pdf_command" in pdf_task["detection_sources"]
    assert pdf_task["media_input_tokens_derived"] == 0
    assert pdf_task["media_input_breakdown_quality"] == "local_estimate"

    status.item_completed(
        "tool-pdf",
        item={
            "type": "commandExecution",
            "command": "pdftotext report.pdf -",
            "aggregatedOutput": "Extracted PDF text for the next model call.",
            "exitCode": 0,
        },
        mono=now + 0.3,
    )
    assert status.set_token_usage(
        _usage(input_tokens=100, output_tokens=5),
        mono=now + 0.4,
    )
    assert status.observe_preflight_input_estimate(
        120,
        source="request_body_tokenized",
        request_id="after-pdf",
        modality_counts={},
        context_complete=True,
        mono=now + 0.5,
    )
    pdf_with_text = status.to_dict(now_mono=now + 0.6)["media_token_task"]
    assert pdf_with_text["media_input_tokens_derived"] > 0
    assert pdf_with_text["media_input_tool_context_tokens_estimated"] > 0

    status.turn_started("turn-image-view", mono=now + 1.0)
    image_path = tmp_path / "figure.png"
    image_path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\rIHDR"
        + (1191).to_bytes(4, "big")
        + (1684).to_bytes(4, "big")
    )
    status.item_started(
        "tool-image",
        "imageView",
        item={"path": str(image_path)},
        mono=now + 1.1,
    )
    image_task = status.to_dict(now_mono=now + 1.2)["media_token_task"]
    assert image_task["modalities"] == ["image"]
    assert "image_view" in image_task["detection_sources"]
    assert image_task["tool_evidence_count"] == 1
    assert image_task["media_input_tokens_derived"] == 2_014
    assert image_task["media_input_image_patch_tokens_estimated"] == 2_014
