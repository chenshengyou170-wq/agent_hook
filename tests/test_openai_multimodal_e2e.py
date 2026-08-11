"""Opt-in, privacy-safe acceptance checks against the real OpenAI API.

These tests are skipped unless ``CODEXSCOPE_RUN_OPENAI_E2E=1`` is set. They
exercise PDF, image, and audio requests through :class:`RequestTokenTap`, then
write numeric/status-only evidence. Request bodies, response text, and
credentials are deliberately excluded from that artifact.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import io
import json
import math
import os
import struct
import time
import wave
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from codexscope.request_token_tap import RequestTokenTap


_RUN_ENV = "CODEXSCOPE_RUN_OPENAI_E2E"
_EVIDENCE_ENV = "CODEXSCOPE_OPENAI_E2E_EVIDENCE"
_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_DEFAULT_MODEL = "gpt-5.4"
_DEFAULT_AUDIO_MODEL = "gpt-audio"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_DOCUMENTATION_URL = "https://developers.openai.com/api/docs/guides/token-counting"


def _enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _positive_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        pytest.fail(f"{name} must be numeric")
    if value <= 0:
        pytest.fail(f"{name} must be positive")
    return value


@pytest.fixture(scope="session")
def openai_e2e_config() -> dict[str, Any]:
    if not _enabled(os.environ.get(_RUN_ENV)):
        pytest.skip(f"real provider test requires {_RUN_ENV}=1")
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        pytest.fail(f"{_RUN_ENV}=1 requires a non-empty OPENAI_API_KEY")

    base_url = os.environ.get("CODEXSCOPE_OPENAI_BASE_URL", _DEFAULT_BASE_URL)
    parsed = urlsplit(base_url)
    try:
        port = parsed.port
    except ValueError:
        pytest.fail("CODEXSCOPE_OPENAI_BASE_URL has an invalid port")
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() != "api.openai.com"
        or port not in {None, 443}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path.rstrip("/") != "/v1"
    ):
        pytest.fail(
            "the real OpenAI suite only accepts the official "
            "https://api.openai.com/v1 base URL"
        )
    evidence_path = Path(
        os.environ.get(
            _EVIDENCE_ENV,
            "artifacts/openai_multimodal_e2e.json",
        )
    )
    return {
        "api_key": api_key,
        "base_url": base_url.rstrip("/"),
        "provider_origin": f"{parsed.scheme}://{parsed.netloc}",
        "model": os.environ.get("CODEXSCOPE_OPENAI_E2E_MODEL", _DEFAULT_MODEL),
        "audio_model": os.environ.get(
            "CODEXSCOPE_OPENAI_AUDIO_MODEL", _DEFAULT_AUDIO_MODEL
        ),
        "request_timeout_s": _positive_float_env(
            "CODEXSCOPE_OPENAI_E2E_REQUEST_TIMEOUT_S", 180.0
        ),
        "count_timeout_s": _positive_float_env(
            "CODEXSCOPE_OPENAI_E2E_COUNT_TIMEOUT_S", 45.0
        ),
        "evidence_path": evidence_path,
        "organization": os.environ.get("OPENAI_ORGANIZATION"),
        "project": os.environ.get("OPENAI_PROJECT"),
    }


class _EvidenceWriter:
    def __init__(self, config: dict[str, Any]) -> None:
        self.path = Path(config["evidence_path"])
        self.document: dict[str, Any] = {
            "schema_version": 1,
            "suite": "codexscope-real-openai-multimodal-e2e",
            "started_at": _utc_now(),
            "finished_at": None,
            "real_provider_called": False,
            "provider_origin": config["provider_origin"],
            "credential_source": "OPENAI_API_KEY",
            "credential_persisted": False,
            "request_or_response_content_persisted": False,
            "official_documentation": _DOCUMENTATION_URL,
            "results": [],
            "summary": {},
        }
        self._write()

    def add(self, result: dict[str, Any]) -> None:
        self.document["results"].append(result)
        if result.get("provider_call_attempted") is True:
            self.document["real_provider_called"] = True
        outcomes: dict[str, int] = {}
        for row in self.document["results"]:
            outcome = str(row["outcome"])
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
        self.document["summary"] = {
            "case_count": len(self.document["results"]),
            "outcomes": outcomes,
        }
        self.document["finished_at"] = _utc_now()
        self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            self.document,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        assert "Bearer " not in serialized
        assert "data:application/pdf" not in serialized
        assert "data:image/" not in serialized
        self.path.write_text(f"{serialized}\n", encoding="utf-8")


@pytest.fixture(scope="session")
def evidence_writer(openai_e2e_config: dict[str, Any]) -> _EvidenceWriter:
    return _EvidenceWriter(openai_e2e_config)


def _pdf_bytes() -> bytes:
    """Build a tiny, deterministic, valid one-page PDF without dependencies."""

    page_stream = b"BT /F1 12 Tf 20 100 Td (CodexScope E2E) Tj ET\n"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length "
        + str(len(page_stream)).encode()
        + b" >>\nstream\n"
        + page_stream
        + b"endstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    content = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(content))
        content.extend(f"{index} 0 obj\n".encode())
        content.extend(obj)
        content.extend(b"\nendobj\n")
    xref_offset = len(content)
    content.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    content.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        content.extend(f"{offset:010d} 00000 n \n".encode())
    content.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    return bytes(content)


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(kind)
    checksum = zlib.crc32(data, checksum) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def _png_bytes() -> bytes:
    width = 32
    height = 32
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend((32 + 5 * x, 48 + 4 * y, 160))
    return b"".join(
        (
            b"\x89PNG\r\n\x1a\n",
            _png_chunk(
                b"IHDR",
                struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0),
            ),
            _png_chunk(b"IDAT", zlib.compress(bytes(rows), level=9)),
            _png_chunk(b"IEND", b""),
        )
    )


def _wav_bytes() -> bytes:
    sample_rate = 16_000
    sample_count = sample_rate // 4
    frames = bytearray()
    for index in range(sample_count):
        value = int(2_000 * math.sin(2 * math.pi * 440 * index / sample_rate))
        frames.extend(struct.pack("<h", value))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(bytes(frames))
    return buffer.getvalue()


def _case_payload(modality: str, config: dict[str, Any]) -> tuple[dict, dict]:
    if modality == "pdf":
        media = _pdf_bytes()
        model = config["model"]
        block = {
            "type": "input_file",
            "filename": "codexscope-e2e.pdf",
            "file_data": (
                "data:application/pdf;base64,"
                + base64.b64encode(media).decode("ascii")
            ),
        }
        metadata = {"mime_type": "application/pdf", "page_count": 1}
    elif modality == "image":
        media = _png_bytes()
        model = config["model"]
        block = {
            "type": "input_image",
            "image_url": "data:image/png;base64,"
            + base64.b64encode(media).decode("ascii"),
            "detail": "low",
        }
        metadata = {"mime_type": "image/png", "width": 32, "height": 32}
    elif modality == "audio":
        media = _wav_bytes()
        model = config["audio_model"]
        block = {
            "type": "input_audio",
            "input_audio": {
                "data": base64.b64encode(media).decode("ascii"),
                "format": "wav",
            },
        }
        metadata = {
            "mime_type": "audio/wav",
            "duration_ms": 250,
            "sample_rate_hz": 16_000,
        }
    else:  # pragma: no cover - parametrization is closed
        raise AssertionError(f"unknown modality: {modality}")

    metadata.update(
        {
            "byte_count": len(media),
            "sha256": hashlib.sha256(media).hexdigest(),
        }
    )
    return (
        {
            "model": model,
            "input": [
                {
                    "role": "user",
                    "content": [
                        block,
                        {
                            "type": "input_text",
                            "text": "This is an API acceptance check. Reply only OK.",
                        },
                    ],
                }
            ],
            "max_output_tokens": 32,
            "store": False,
        },
        metadata,
    )


def _safe_error(payload: object) -> dict[str, str] | None:
    if not isinstance(payload, dict) or not isinstance(payload.get("error"), dict):
        return None
    error = payload["error"]
    result: dict[str, str] = {}
    for key in ("type", "code", "param"):
        value = error.get(key)
        if isinstance(value, (str, int, float, bool)):
            result[key] = str(value)[:160]
    return result or {"type": "provider_error_without_safe_fields"}


def _safe_usage(payload: object) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or not isinstance(payload.get("usage"), dict):
        return None
    usage = payload["usage"]
    result: dict[str, Any] = {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        value = usage.get(key)
        if type(value) is int and value >= 0:
            result[key] = value
    for source_key, result_key in (
        ("input_tokens_details", "input_details"),
        ("output_tokens_details", "output_details"),
    ):
        details = usage.get(source_key)
        if not isinstance(details, dict):
            continue
        safe_details = {
            key: value
            for key, value in details.items()
            if isinstance(key, str) and type(value) is int and value >= 0
        }
        if safe_details:
            result[result_key] = safe_details
    return result or None


def _post_through_tap(
    tap: RequestTokenTap,
    payload: dict,
    config: dict[str, Any],
) -> tuple[int | None, object, str | None]:
    parsed = urlsplit(tap.local_base_url)
    target = f"{parsed.path.rstrip('/')}/responses"
    headers = {
        "Authorization": f"Bearer {config['api_key']}",
        "Content-Type": "application/json",
    }
    if config["organization"]:
        headers["OpenAI-Organization"] = config["organization"]
    if config["project"]:
        headers["OpenAI-Project"] = config["project"]
    connection = http.client.HTTPConnection(
        parsed.hostname,
        parsed.port,
        timeout=config["request_timeout_s"],
    )
    try:
        connection.request(
            "POST",
            target,
            body=json.dumps(payload, separators=(",", ":")).encode(),
            headers=headers,
        )
        response = connection.getresponse()
        raw = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_RESPONSE_BYTES:
            return response.status, {}, "response_too_large"
        try:
            decoded: object = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            decoded = {}
        return response.status, decoded, None
    except Exception as exc:  # evidence must not capture exception text
        return None, {}, type(exc).__name__
    finally:
        connection.close()


def _wait_for_preflight(tap: RequestTokenTap, timeout_s: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    stats = tap.stats_dict()
    while time.monotonic() < deadline:
        stats = tap.stats_dict()
        if int(stats.get("provider_count_error_count") or 0) > 0:
            return stats
        if int(stats.get("provider_breakdown_success_count") or 0) > 0:
            return stats
        if int(stats.get("provider_breakdown_error_count") or 0) > 0:
            return stats
        time.sleep(0.05)
    return stats


def _run_case(modality: str, config: dict[str, Any]) -> dict[str, Any]:
    payload, sample = _case_payload(modality, config)
    estimates = []
    tap = RequestTokenTap(
        config["base_url"],
        on_input_estimate=estimates.append,
        timeout_s=config["request_timeout_s"],
        provider_count_timeout_s=config["count_timeout_s"],
    ).start()
    started = time.monotonic()
    try:
        http_status, response_payload, transport_error = _post_through_tap(
            tap, payload, config
        )
        stats = _wait_for_preflight(tap, config["count_timeout_s"] + 2.0)
    finally:
        tap.stop()

    local = estimates[0] if estimates else None
    final = estimates[-1] if estimates else None
    provider_status = (
        final.provider_count_status if final is not None else "not_observed"
    )
    if provider_status == "exact_with_breakdown":
        preflight_outcome = "exact_with_breakdown"
    elif provider_status == "exact":
        preflight_outcome = "exact_total_only"
    elif provider_status == "unavailable":
        preflight_outcome = "unavailable"
    else:
        preflight_outcome = "timeout_or_not_observed"

    usage = _safe_usage(response_payload)
    if transport_error is not None:
        outcome = "transport_error"
    elif http_status is not None and 200 <= http_status < 300:
        outcome = "fail_open" if preflight_outcome == "unavailable" else "supported"
    elif http_status == 401:
        outcome = "authentication_failed"
    elif http_status == 403:
        outcome = "authorization_failed"
    elif http_status == 429:
        outcome = "rate_limited"
    elif http_status in {400, 404, 405, 409, 415, 422}:
        outcome = "explicitly_rejected"
    elif http_status is not None and 400 <= http_status < 500:
        outcome = "client_error"
    else:
        outcome = "provider_error"

    exact_full = (
        final.input_tokens
        if final is not None
        and final.source == "provider_preflight_exact"
        and provider_status in {"exact", "exact_with_breakdown"}
        else None
    )
    official_input = usage.get("input_tokens") if usage is not None else None
    reconciliation = None
    if type(exact_full) is int and type(official_input) is int:
        reconciliation = {
            "preflight_minus_final_input_tokens": exact_full - official_input,
            "input_tokens_match": exact_full == official_input,
        }

    return {
        "observed_at": _utc_now(),
        "provider_call_attempted": int(stats.get("request_count") or 0) > 0,
        "modality": modality,
        "model": payload["model"],
        "sample": sample,
        "elapsed_ms": round(1000.0 * (time.monotonic() - started), 3),
        "outcome": outcome,
        "generation": {
            "http_status": http_status,
            "response_status": (
                response_payload.get("status")
                if isinstance(response_payload, dict)
                and isinstance(response_payload.get("status"), str)
                else None
            ),
            "transport_error_type": transport_error,
            "provider_error": _safe_error(response_payload),
        },
        "preflight": {
            "outcome": preflight_outcome,
            "provider_status": provider_status,
            "local_text_estimate": (
                local.input_tokens if local is not None else None
            ),
            "full_input_tokens": exact_full,
            "text_only_input_tokens": (
                final.text_input_tokens if final is not None else None
            ),
            "multimodal_input_tokens_derived": (
                final.multimodal_input_tokens if final is not None else None
            ),
            "latency_ms": (
                final.provider_count_latency_ms if final is not None else None
            ),
            "modality_counts": (
                dict(local.modality_counts) if local is not None else {}
            ),
        },
        "final_usage": usage,
        "reconciliation": reconciliation,
        "tap_stats": {
            key: stats.get(key)
            for key in (
                "request_count",
                "observed_request_count",
                "multimodal_request_count",
                "provider_count_attempt_count",
                "provider_count_success_count",
                "provider_count_error_count",
                "provider_breakdown_attempt_count",
                "provider_breakdown_success_count",
                "provider_breakdown_error_count",
                "error_count",
            )
        },
    }


@pytest.mark.external
@pytest.mark.parametrize("modality", ["pdf", "image", "audio"])
def test_real_openai_multimodal_e2e_records_honest_outcome(
    modality: str,
    openai_e2e_config: dict[str, Any],
    evidence_writer: _EvidenceWriter,
) -> None:
    result = _run_case(modality, openai_e2e_config)
    evidence_writer.add(result)

    # A schema/model/modality rejection is an empirical compatibility result.
    # Authentication, authorization, quota/rate-limit, network, and 5xx
    # failures must fail the acceptance run instead of looking like support.
    assert result["outcome"] in {
        "supported",
        "fail_open",
        "explicitly_rejected",
    }, result["outcome"]
    assert result["preflight"]["modality_counts"] == {modality: 1}
    assert result["tap_stats"]["provider_count_attempt_count"] == 1
    assert result["preflight"]["outcome"] in {
        "exact_with_breakdown",
        "exact_total_only",
        "unavailable",
    }
    full = result["preflight"]["full_input_tokens"]
    text_only = result["preflight"]["text_only_input_tokens"]
    derived = result["preflight"]["multimodal_input_tokens_derived"]
    if result["preflight"]["outcome"] == "exact_with_breakdown":
        assert type(full) is int and type(text_only) is int and type(derived) is int
        assert full == text_only + derived
        assert derived >= 0
    if result["reconciliation"] is not None:
        assert result["reconciliation"]["input_tokens_match"] is True

    serialized = json.dumps(result, ensure_ascii=False)
    assert "Bearer " not in serialized
    assert "data:application/pdf" not in serialized
    assert "data:image/" not in serialized
    assert "Reply only OK" not in serialized
