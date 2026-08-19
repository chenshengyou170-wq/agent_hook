from __future__ import annotations

import json
import re
from pathlib import Path

from codexscope.cli import _compatibility_warnings
from codexscope.enrich import enrich_run
from codexscope.model import CanonicalEvent, EventSource, EventStatus
from codexscope.normalize import (
    correlate_os_audit_events,
    normalize_os_audit_rows,
    normalize_run,
)
from codexscope.provenance import build_provenance
from codexscope.render import render_timeline
from codexscope.storage import RunLayout, atomic_json_dump, json_load, write_jsonl


def _os_row(
    seq: int,
    syscall: str,
    *,
    mono: int,
    pid: int | None = 4242,
    category: str = "file",
    access: str = "read",
    path: str | None = "src/module.py",
    endpoint: object = None,
    success: bool = True,
) -> dict[str, object]:
    return {
        "schema_version": "codexscope.os_audit.v1",
        "seq": seq,
        "backend": "linux_strace",
        "wall_time_ns": mono * 10,
        "monotonic_ns": mono,
        "pid": pid,
        "tid": pid,
        "ppid": 4000 if pid is not None else None,
        "comm": "worker",
        "syscall": syscall,
        "category": category,
        "access": access,
        "path": path,
        "path_scope": "workspace" if path else None,
        "fd": 7,
        "bytes": 12,
        "endpoint": endpoint,
        "result": 12 if success else -1,
        "errno": None if success else "EACCES",
        "success": success,
        "duration_ns": 5,
        "arguments": {"flags": "O_RDONLY"},
        "synthetic": False,
    }


def _tool_event(event_id: str, start: int, end: int) -> CanonicalEvent:
    return CanonicalEvent(
        event_id=event_id,
        seq=1,
        source=EventSource.APP_SERVER,
        source_event="item/completed",
        action_type="command_execution",
        timestamp_start_ns=start,
        timestamp_end_ns=end,
        status=EventStatus.COMPLETED,
        payload={"item": {"id": event_id, "type": "commandExecution"}},
    )


def test_os_syscall_normalization_has_verified_pid_and_noncausal_tool_link() -> None:
    events, raw = normalize_os_audit_rows(
        [_os_row(1, "read", mono=200)], repo=Path("/workspace")
    )
    tool = _tool_event("tool-1", 100, 300)

    correlation = correlate_os_audit_events([tool, *events])
    event = events[0]

    assert event.source is EventSource.OS
    assert event.action_type == "os_syscall"
    assert event.actor == "process:4242"
    assert event.process_id == 4242
    assert event.process_id_verified is True
    assert event.parent_process_id == 4000
    assert event.targets == ["src/module.py"]
    assert event.payload["pid_evidence"] == "linux_strace.syscall"
    assert event.payload["hidden_chain_of_thought_captured"] is False
    assert event.related_event_id == "tool-1"
    assert event.correlation_kind == "os_syscall_to_tool_window"
    assert "not causal attribution" in str(event.correlation_evidence)
    assert correlation["correlated_unique_tool_window"] == 1
    assert raw["syscalls"] == 1
    assert raw["processes"] == 1
    assert raw["reads"] == 1


def test_os_provenance_uses_actual_and_attempted_syscall_edges() -> None:
    rows = [
        _os_row(1, "read", mono=10, access="read"),
        _os_row(2, "write", mono=20, access="write"),
        _os_row(
            3,
            "sendto",
            mono=30,
            category="network",
            access="send",
            path=None,
            endpoint={"host": "127.0.0.1", "port": 443},
        ),
        _os_row(4, "write", mono=40, access="write", success=False),
    ]
    events, _raw = normalize_os_audit_rows(rows)

    graph = build_provenance([event.as_dict() for event in events])
    edges = graph["edges"]

    assert any(
        edge["type"] == "READS" and edge["evidence"] == "linux_strace.syscall"
        for edge in edges
    )
    assert any(edge["type"] == "WRITES" for edge in edges)
    assert any(edge["type"] == "SENDS_TO" for edge in edges)
    assert any(edge["type"] == "ATTEMPTS_WRITE" for edge in edges)
    assert not any(edge["type"] == "PRECEDES" for edge in edges)
    assert any(
        node["type"] == "process" and node.get("pid") == 4242
        for node in graph["nodes"]
    )
    assert any(node["type"] == "endpoint" for node in graph["nodes"])


def test_complete_pipeline_correlates_inotify_and_reports_os_capture(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    layout = RunLayout.create(tmp_path / "run", repo=repo)
    atomic_json_dump(
        layout.manifest,
        {
            "schema_version": "1.2",
            "run_id": "os-audit-run",
            "repo": str(repo),
            "status": "completed",
            "os_audit": {"enabled": True, "backend": "linux_strace"},
        },
    )
    write_jsonl(layout.appserver_raw, [])
    write_jsonl(
        layout.filesystem_raw,
        [
            {
                "schema_version": "codexscope.filesystem.v1",
                "seq": 1,
                "backend": "linux_inotify",
                "monotonic_ns": 110,
                "wall_time_ns": 1100,
                "operation": "close_write",
                "path": "src/module.py",
                "is_dir": False,
                "mask": 8,
                "cookie": 0,
                "synthetic": False,
            }
        ],
    )
    os_rows = [
        _os_row(1, "write", mono=100, access="write"),
        _os_row(
            2,
            "connect",
            mono=200,
            category="network",
            access="connect",
            path=None,
            endpoint={"host": "example.test", "port": 443},
        ),
        {
            **_os_row(3, "parse_error", mono=300, pid=None, path=None),
            "category": "parse_error",
            "access": "none",
            "success": None,
            "synthetic": True,
        },
    ]
    write_jsonl(layout.root / "raw" / "os_audit.jsonl", os_rows)
    atomic_json_dump(
        layout.root / "os_audit_summary.json",
        {"status": "degraded", "parse_errors": 1, "records_dropped": 2},
    )

    normalized = normalize_run(layout.root)
    enriched = enrich_run(layout.root)
    html_path = render_timeline(layout.root, enriched)

    fs_event = next(
        row for row in normalized if row["action_type"] == "filesystem_event"
    )
    write_event = next(
        row
        for row in normalized
        if row["action_type"] == "os_syscall" and row["operation"] == "write"
    )
    gap_event = next(
        row
        for row in normalized
        if row["action_type"] == "os_syscall"
        and row["operation"] == "parse_error"
    )
    assert fs_event["payload"]["os_syscall_event_id"] == write_event["event_id"]
    assert fs_event["payload"]["os_syscall_pid"] == 4242
    assert gap_event["status"] == "incomplete"
    assert "os_audit_capture_incomplete" in gap_event["anomalies"]

    normalization = json_load(layout.root / "normalization_summary.json")
    assert normalization["os_audit"]["raw"]["syscalls"] == 2
    assert normalization["os_audit"]["raw"]["network"] == 1
    assert normalization["os_audit"]["raw"]["gap_records"] == 1
    assert normalization["os_audit"]["collector"]["status"] == "degraded"
    assert (
        normalization["os_audit"]["filesystem_correlation"][
            "matched_unique_write_syscall"
        ]
        == 1
    )
    summary = json_load(layout.root / "summary.json")
    assert summary["os_audit"]["raw"]["writes"] == 1

    graph = json_load(layout.graph)
    assert any(
        edge["source"] == fs_event["event_id"]
        and edge["target"] == write_event["event_id"]
        and edge["type"] == "CORRELATES_WITH"
        for edge in graph["edges"]
    )
    assert any(
        edge["source"] == write_event["event_id"] and edge["type"] == "WRITES"
        for edge in graph["edges"]
    )
    html = html_path.read_text(encoding="utf-8")
    assert "操作系统证据" in html
    assert "完整性与丢失诊断" in html
    assert "PID" in html
    assert "example.test" in html


def test_html_bounds_os_syscall_timeline_but_reports_omitted_count(
    tmp_path: Path,
) -> None:
    layout = RunLayout.create(tmp_path / "run")
    atomic_json_dump(layout.manifest, {"run_id": "bounded-os-html", "status": "completed"})
    atomic_json_dump(layout.root / "summary.json", {"event_count": 5_002, "os_audit": {}})
    atomic_json_dump(layout.graph, {"nodes": [], "edges": []})
    actions: list[dict[str, object]] = []
    for seq in range(1, 5_003):
        actions.append(
            {
                "event_id": f"os:{seq}",
                "seq": seq,
                "source": "os",
                "source_event": "linux_strace/read",
                "action_type": "os_syscall",
                "actor": "process:9",
                "status": "completed",
                "timestamp_start_ns": seq,
                "timestamp_end_ns": seq,
                "process_id": 9,
                "operation": "read",
                "payload": {
                    "pid": 9,
                    "comm": "bulk-reader",
                    "syscall": "read",
                    "is_read": True,
                    "success": True,
                },
            }
        )

    html = render_timeline(layout.root, actions).read_text(encoding="utf-8")
    match = re.search(
        r'<script id="trace-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    report = json.loads(match.group(1))
    assert len(report["events"]) == 0
    assert len(report["os_syscalls"]) == 5_000
    assert report["reports"]["os"]["total"] == 5_002
    assert report["reports"]["os"]["displayed"] == 5_000
    assert report["reports"]["os"]["omitted"] == 2
    assert report["reports"]["os"]["processes"][0]["syscalls"] == 5_002


def test_compare_warns_when_os_audit_scope_or_loss_differs() -> None:
    common = {
        "status": "completed",
        "git_head": "abc",
        "prompt_sha256": "prompt",
        "codex_version": "1",
        "model_resolved": "model",
        "config_sha256": "config",
        "protocol_schema": {"sha256": "schema"},
    }
    assert not any(
        warning.startswith("os_audit.")
        for warning in _compatibility_warnings(
            common,
            {
                **common,
                "os_audit": {
                    "requested": "off",
                    "enabled": False,
                    "status": "disabled",
                },
            },
        )
    )

    warnings = _compatibility_warnings(
        {
            **common,
            "os_audit": {
                "requested": "strace",
                "enabled": True,
                "backend": "linux_strace",
                "scope": "appserver_descendant_process_tree",
                "max_events": 200_000,
                "status": "completed",
                "collector": {
                    "max_bytes": 64 * 1024 * 1024,
                    "strace_version": "strace 1",
                },
            },
        },
        {
            **common,
            "os_audit": {
                "requested": "auto",
                "enabled": True,
                "backend": "linux_strace",
                "scope": "appserver_descendant_process_tree",
                "max_events": 10,
                "status": "degraded",
                "known_loss_detected": True,
                "collector": {
                    "max_bytes": 1024,
                    "strace_version": "strace 2",
                    "dropped": 4,
                    "parse_errors": 1,
                    "limit_reached": True,
                },
            },
        },
    )
    assert any("os_audit.requested differs" in warning for warning in warnings)
    assert any("os_audit.max_events differs" in warning for warning in warnings)
    assert any("os_audit.strace_version differs" in warning for warning in warnings)
    assert any("os_audit.known_loss_detected differs" in warning for warning in warnings)
    assert any("os_audit.dropped differs" in warning for warning in warnings)
