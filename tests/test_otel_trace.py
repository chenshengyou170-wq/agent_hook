from __future__ import annotations

import http.client
import json
from pathlib import Path
from urllib.parse import urlsplit

from codexscope.model import EventSource, EventStatus
from codexscope.normalize import normalize_otel_rows, normalize_run
from codexscope.otel_trace import (
    OtelTraceCollector,
    codex_trace_config_arguments,
)
from codexscope.storage import RunLayout, atomic_json_dump, iter_jsonl


def _attribute(key: str, kind: str, value: object) -> dict[str, object]:
    return {"key": key, "value": {kind: value}}


def _payload() -> dict[str, object]:
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _attribute("service.name", "stringValue", "codex-cli"),
                        _attribute("private.note", "stringValue", "must-not-persist"),
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "codex_otel", "version": "0.147.0"},
                        "spans": [
                            {
                                "traceId": "a" * 32,
                                "spanId": "b" * 16,
                                "name": "codex-turn",
                                "startTimeUnixNano": "1770000000000000000",
                                "endTimeUnixNano": "1770000000100000000",
                                "attributes": [
                                    _attribute("rpc.system", "stringValue", "jsonrpc"),
                                    _attribute(
                                        "untrusted.prompt",
                                        "stringValue",
                                        "raw prompt must-not-persist",
                                    ),
                                ],
                                "status": {
                                    "code": 1,
                                    "message": "provider detail must-not-persist",
                                },
                                "events": [
                                    {
                                        "timeUnixNano": "1770000000050000000",
                                        "name": "trace event",
                                        "attributes": [
                                            _attribute(
                                                "event.name",
                                                "stringValue",
                                                "codex.tool_result",
                                            ),
                                            _attribute(
                                                "conversation.id",
                                                "stringValue",
                                                "thread-1",
                                            ),
                                            _attribute(
                                                "tool_name", "stringValue", "shell"
                                            ),
                                            _attribute(
                                                "call_id", "stringValue", "call-1"
                                            ),
                                            _attribute(
                                                "success", "stringValue", "false"
                                            ),
                                            _attribute(
                                                "duration_ms", "stringValue", "50"
                                            ),
                                            _attribute(
                                                "arguments_length", "intValue", "42"
                                            ),
                                            _attribute(
                                                "arguments",
                                                "stringValue",
                                                "echo must-not-persist",
                                            ),
                                        ],
                                    },
                                    {
                                        "timeUnixNano": "1770000000060000000",
                                        "name": "trace event",
                                        "attributes": [
                                            _attribute(
                                                "event.name",
                                                "stringValue",
                                                "codex.user_prompt",
                                            ),
                                            _attribute(
                                                "prompt_length", "intValue", "123"
                                            ),
                                            _attribute(
                                                "prompt",
                                                "stringValue",
                                                "must-not-persist",
                                            ),
                                        ],
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    }


def _post(endpoint: str, payload: dict[str, object]) -> int:
    parsed = urlsplit(endpoint)
    connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=3)
    body = json.dumps(payload).encode("utf-8")
    connection.request(
        "POST",
        parsed.path,
        body=body,
        headers={"Content-Type": "application/json"},
    )
    response = connection.getresponse()
    response.read()
    connection.close()
    return response.status


def test_trace_safe_collector_minimizes_and_normalizes(tmp_path: Path) -> None:
    output = tmp_path / "raw" / "otel_trace.jsonl"
    collector = OtelTraceCollector(output).start()
    try:
        assert _post(collector.endpoint, _payload()) == 200
    finally:
        stats = collector.stop()

    assert stats["persisted_records"] == 3
    assert stats["spans"] == 1
    assert stats["events"] == 2
    persisted = output.read_text(encoding="utf-8")
    assert "must-not-persist" not in persisted
    assert '"arguments"' not in persisted
    assert '"prompt"' not in persisted
    assert '"message_omitted":true' in persisted

    events, raw = normalize_otel_rows(iter_jsonl(output))
    assert raw["valid_records"] == 3
    assert all(event.source is EventSource.OTEL for event in events)
    tool = next(event for event in events if event.action_type == "tool_result")
    assert tool.status is EventStatus.FAILED
    assert tool.thread_id == "thread-1"
    assert tool.call_id == "call-1"
    assert tool.tool == "shell"
    assert tool.duration_ms == 50
    prompt = next(event for event in events if event.action_type == "user_prompt")
    assert prompt.payload["attributes"] == {
        "event.name": "codex.user_prompt",
        "prompt_length": 123,
    }


def test_trace_collector_enforces_record_limit(tmp_path: Path) -> None:
    collector = OtelTraceCollector(
        tmp_path / "otel.jsonl", max_events=1
    ).start()
    try:
        assert _post(collector.endpoint, _payload()) == 200
    finally:
        stats = collector.stop()
    assert stats["persisted_records"] == 1
    assert stats["dropped_records"] == 2
    assert stats["event_limit_reached"] == 1


def test_normalize_run_includes_harness_telemetry_summary(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    layout = RunLayout.create(tmp_path / "run", repo=repo)
    atomic_json_dump(layout.manifest, {"repo": str(repo)})
    collector = OtelTraceCollector(layout.otel_trace_raw).start()
    try:
        assert _post(collector.endpoint, _payload()) == 200
    finally:
        stats = collector.stop()
    atomic_json_dump(
        layout.otel_trace_summary,
        {"status": "completed", "collector": stats},
    )

    rows = normalize_run(layout.root)
    assert sum(row["source"] == "otel" for row in rows) == 3
    summary = json.loads(
        (layout.root / "normalization_summary.json").read_text(encoding="utf-8")
    )
    assert summary["source_counts"]["otel"] == 3
    assert summary["harness_telemetry"]["raw"]["valid_records"] == 3
    assert summary["harness_telemetry"]["collector"]["status"] == "completed"


def test_codex_trace_overrides_disable_content_bearing_exporters() -> None:
    arguments = codex_trace_config_arguments(
        "http://127.0.0.1:43210/v1/traces"
    )
    assert 'otel.log_user_prompt=false' in arguments
    assert 'otel.exporter="none"' in arguments
    assert 'otel.metrics_exporter="none"' in arguments
    assert (
        'otel.trace_exporter={otlp-http={endpoint="http://127.0.0.1:43210/v1/traces",protocol="json"}}'
        in arguments
    )
