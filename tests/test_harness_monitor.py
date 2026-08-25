from __future__ import annotations

import json
from pathlib import Path

from codexscope.harness_monitor import HarnessMonitor


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _manifest() -> dict[str, object]:
    return {
        "run_id": "run-harness-test",
        "status": "running",
        "endpoint": "unix:///tmp/codexscope.sock",
        "harness_telemetry": {
            "requested": "otel",
            "enabled": True,
            "status": "running",
            "backend": "codex_trace_safe_otlp_http",
            "transport": "otlp_http_json",
            "max_events": 100_000,
        },
        "os_audit": {
            "requested": "auto",
            "enabled": True,
            "status": "running",
            "collector": {
                "events": 7,
                "observed_events": 19,
                "dropped": 0,
                "parse_errors": 0,
            },
        },
        "file_audit": {
            "requested": "auto",
            "enabled": True,
            "status": "running",
        },
    }


def _span(name: str, *, received_at: str, start: int, end: int) -> dict[str, object]:
    return {
        "schema_version": "codexscope.otel.trace.v1",
        "received_at": received_at,
        "trace_id": f"trace-{name}",
        "span_id": f"span-{name}",
        "record_kind": "span",
        "name": name,
        "start_time_unix_nano": start,
        "end_time_unix_nano": end,
        "attributes": {"rpc.method": name, "prompt_length": 42},
        "status": {"code": "0"},
    }


def _event(*, received_at: str) -> dict[str, object]:
    return {
        "schema_version": "codexscope.otel.trace.v1",
        "received_at": received_at,
        "trace_id": "trace-api",
        "span_id": "span-api",
        "record_kind": "event",
        "name": "codex.api_request",
        "attributes": {
            "duration_ms": "1371",
            "http.response.status_code": "200",
            "success": True,
            "auth.header_attached": True,
        },
    }


def test_harness_monitor_incrementally_summarizes_trace_safe_records(
    tmp_path: Path,
) -> None:
    (tmp_path / "manifest.json").write_text(
        json.dumps(_manifest()), encoding="utf-8"
    )
    raw = tmp_path / "raw"
    _write_jsonl(raw / "appserver.jsonl", [{"id": 1}, {"id": 2}])
    _write_jsonl(raw / "filesystem.jsonl", [{"seq": 1}])
    _write_jsonl(
        raw / "otel_trace.jsonl",
        [
            _span(
                "initialize",
                received_at="2026-08-23T12:00:00+00:00",
                start=1_000_000_000,
                end=1_125_000_000,
            ),
            _event(received_at="2026-08-23T12:00:01+00:00"),
        ],
    )
    monitor = HarnessMonitor(tmp_path, recent_limit=8)

    first = monitor.snapshot()
    assert first["schema_version"] == "lingmou.harness-monitor.v1"
    assert first["status"] == "running"
    assert first["summary"] == {
        "records": 2,
        "spans": 1,
        "events": 1,
        "unique_operations": 2,
        "last_received_at": "2026-08-23T12:00:01+00:00",
        "protocol_messages": 2,
        "os_events": 7,
        "os_observed_events": 19,
        "filesystem_events": 1,
    }
    assert first["operations"][0]["count"] == 1
    assert first["recent"][0]["label"] == "访问模型服务"
    assert first["recent"][0]["duration_ms"] == 1371.0
    assert "auth.header_attached" not in first["recent"][0]["attributes"]
    assert "prompt_length" not in first["recent"][1]["attributes"]
    assert first["privacy"]["content_capture"] is False

    appended = _span(
        "endpoint_session.execute_with",
        received_at="2026-08-23T12:00:02+00:00",
        start=2_000_000_000,
        end=2_010_000_000,
    )
    with (raw / "otel_trace.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(appended, ensure_ascii=False))
    assert monitor.snapshot()["summary"]["records"] == 2
    with (raw / "otel_trace.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("\n")
    second = monitor.snapshot()
    assert second["summary"]["records"] == 3
    assert second["recent"][0]["label"] == "执行内部请求"
    assert monitor.snapshot()["summary"]["records"] == 3


def test_harness_monitor_reports_collection_gaps_without_exposing_raw_content(
    tmp_path: Path,
) -> None:
    manifest = _manifest()
    manifest["status"] = "completed"
    harness = manifest["harness_telemetry"]
    assert isinstance(harness, dict)
    harness["status"] = "completed"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    raw = tmp_path / "raw"
    _write_jsonl(
        raw / "otel_trace.jsonl",
        [
            _span(
                "auth",
                received_at="2026-08-23T12:00:00+00:00",
                start=1,
                end=2,
            )
        ],
    )
    with (raw / "otel_trace.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("{malformed}\n")
    (tmp_path / "otel_trace_summary.json").write_text(
        json.dumps(
            {
                "status": "degraded",
                "collector": {"dropped_records": 2, "persistence_errors": 0},
            }
        ),
        encoding="utf-8",
    )

    snapshot = HarnessMonitor(tmp_path).snapshot()
    assert snapshot["status"] == "degraded"
    assert snapshot["telemetry"]["known_loss"] is True
    assert snapshot["telemetry"]["dropped_records"] == 2
    assert snapshot["telemetry"]["parse_errors"] == 1
    assert snapshot["summary"]["records"] == 1
    assert len(snapshot["proof_boundary"]) == 5
