from __future__ import annotations

import json
from pathlib import Path

from codexscope.enrich import enrich_run
from codexscope.cli import _compatibility_warnings, _compare, process_run
from codexscope.model import CanonicalEvent, EventSource, EventStatus
from codexscope.normalize import (
    correlate_filesystem_events,
    normalize_filesystem_rows,
    normalize_run,
)
from codexscope.provenance import build_provenance
from codexscope.render import render_timeline
from codexscope.storage import RunLayout, atomic_json_dump, json_load, write_jsonl


def _command_event(
    event_id: str, *, start: int, end: int
) -> CanonicalEvent:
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


def _filesystem_row(
    seq: int,
    operation: str,
    path: str | None,
    *,
    mono: int,
) -> dict[str, object]:
    return {
        "schema_version": "codexscope.filesystem.v1",
        "seq": seq,
        "backend": "linux_inotify",
        "monotonic_ns": mono,
        "wall_time_ns": mono * 10,
        "operation": operation,
        "path": path,
        "is_dir": False,
        "mask": 8,
        "cookie": 0,
        "synthetic": False,
    }


def test_filesystem_rows_are_observations_with_noncausal_tool_correlation() -> None:
    observations, raw = normalize_filesystem_rows(
        [_filesystem_row(1, "close_write", "src/module.py", mono=200)],
        repo=Path("/workspace"),
    )
    command = _command_event("command-1", start=100, end=300)

    correlation = correlate_filesystem_events([command, *observations])
    event = observations[0]

    assert raw["operation_counts"] == {"close_write": 1}
    assert event.source is EventSource.OS
    assert event.actor == "filesystem_observer"
    assert event.targets == ["src/module.py"]
    assert event.affected_files == []
    assert event.related_event_id == command.event_id
    assert event.correlation_kind == "filesystem_event_to_tool_window"
    assert event.correlation_confidence == 0.65
    assert correlation["correlated_unique_tool_window"] == 1

    graph = build_provenance([command.as_dict(), event.as_dict()])
    observed_edges = [
        edge for edge in graph["edges"] if edge["source"] == event.event_id
    ]
    assert any(edge["type"] == "OBSERVES_ACTIVITY" for edge in observed_edges)
    assert any(edge["type"] == "CORRELATES_WITH" for edge in observed_edges)
    assert not any(
        edge["type"] in {"WRITES", "MODIFIES"} for edge in observed_edges
    )


def test_overlapping_and_background_events_remain_unattributed() -> None:
    observations, _raw = normalize_filesystem_rows(
        [
            _filesystem_row(1, "modify", "shared.txt", mono=200),
            _filesystem_row(2, "delete", "later.txt", mono=900),
        ]
    )
    first = _command_event("command-1", start=100, end=300)
    second = _command_event("command-2", start=150, end=350)

    summary = correlate_filesystem_events([first, second, *observations])

    assert observations[0].related_event_id is None
    assert observations[0].anomalies == [
        "filesystem_event_overlaps_multiple_tool_windows"
    ]
    assert set(observations[0].payload["candidate_event_ids"]) == {
        "command-1",
        "command-2",
    }
    assert observations[1].related_event_id is None
    assert observations[1].anomalies == [
        "filesystem_event_outside_tool_windows"
    ]
    assert summary["ambiguous_overlapping_tool_windows"] == 1
    assert summary["outside_tool_windows"] == 1


def test_transient_events_survive_processing_without_claiming_a_net_write(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    layout = RunLayout.create(tmp_path / "run", repo=repo)
    atomic_json_dump(
        layout.manifest,
        {
            "schema_version": "1.1",
            "run_id": "file-audit-run",
            "repo": str(repo),
            "status": "completed",
            "file_audit": {
                "requested": "inotify",
                "enabled": True,
                "backend": "linux_inotify",
            },
        },
    )
    write_jsonl(layout.appserver_raw, [])
    write_jsonl(
        layout.filesystem_raw,
        [
            _filesystem_row(1, "create", "temporary.txt", mono=100),
            _filesystem_row(2, "close_write", "temporary.txt", mono=110),
            _filesystem_row(3, "delete", "temporary.txt", mono=120),
            _filesystem_row(4, "queue_overflow", None, mono=130),
        ],
    )
    atomic_json_dump(
        layout.file_audit_summary,
        {"events_emitted": 4, "kernel_overflows": 1},
    )

    rows = normalize_run(layout.root)
    actions = enrich_run(layout.root)

    fs_rows = [row for row in rows if row["action_type"] == "filesystem_event"]
    assert [row["operation"] for row in fs_rows] == [
        "create",
        "close_write",
        "delete",
        "queue_overflow",
    ]
    assert all(action["workspace_changes"] == [] for action in actions)
    normalization = json_load(layout.root / "normalization_summary.json")
    assert normalization["source_counts"] == {"os": 4}
    assert normalization["file_audit"]["raw"]["unique_paths"] == 1
    assert normalization["file_audit"]["raw"]["queue_overflows"] == 1
    assert normalization["file_audit"]["collector"]["kernel_overflows"] == 1
    summary = json_load(layout.root / "summary.json")
    assert summary["workspace_writes"] == 0
    graph = json.loads(layout.graph.read_text(encoding="utf-8"))
    fs_ids = {row["event_id"] for row in fs_rows}
    assert not any(
        edge["source"] in fs_ids and edge["type"] in {"WRITES", "MODIFIES"}
        for edge in graph["edges"]
    )


def test_non_utf8_linux_path_survives_the_complete_processing_pipeline(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    layout = RunLayout.create(tmp_path / "run", repo=repo)
    bad_name = "bad-\udcff.py"
    atomic_json_dump(
        layout.manifest,
        {
            "schema_version": "1.1",
            "run_id": "non-utf8-file-audit-run",
            "repo": str(repo),
            "status": "completed",
            "file_audit": {
                "requested": "inotify",
                "enabled": True,
                "backend": "linux_inotify",
                "status": "completed",
            },
        },
    )
    write_jsonl(layout.appserver_raw, [])
    write_jsonl(
        layout.filesystem_raw,
        [
            {
                **_filesystem_row(1, "close_write", bad_name, mono=100),
                "name_encoding_error": True,
            }
        ],
    )

    actions = process_run(layout.root)
    observation = next(
        action for action in actions if action["action_type"] == "filesystem_event"
    )
    assert observation["targets"] == [bad_name]
    assert observation["payload"]["name_encoding_error"] is True

    for path in (
        layout.events,
        layout.enriched,
        layout.graph,
        layout.root / "normalization_summary.json",
        layout.root / "summary.json",
        layout.root / "timeline.html",
    ):
        path.read_bytes().decode("utf-8")
    embedded = (layout.root / "timeline.html").read_text(encoding="utf-8")
    assert "bad-\\udcff.py" in embedded


def test_invalid_or_external_paths_never_become_graph_targets() -> None:
    events, raw = normalize_filesystem_rows(
        [
            _filesystem_row(1, "modify", "../outside", mono=1),
            _filesystem_row(2, "modify", "/absolute/outside", mono=2),
        ]
    )

    assert raw["valid_records"] == 2
    assert all(event.targets == [] for event in events)
    assert all(
        event.anomalies == ["filesystem_path_outside_workspace"]
        for event in events
    )


def test_synthetic_discovery_and_gap_diagnostics_are_not_tool_correlated() -> None:
    rows = [
        {**_filesystem_row(1, "create", "late/file.py", mono=150), "synthetic": True},
        _filesystem_row(2, "watch_limit", "late", mono=160),
        _filesystem_row(3, "delete_self", "late", mono=170),
        _filesystem_row(4, "move_self", "late", mono=180),
        _filesystem_row(5, "unmount", ".", mono=190),
        _filesystem_row(6, "watch_error", "late", mono=200),
        _filesystem_row(7, "limit_reached", None, mono=210),
    ]
    observations, raw = normalize_filesystem_rows(rows)
    command = _command_event("command-1", start=100, end=300)

    correlation = correlate_filesystem_events([command, *observations])

    synthetic = observations[0]
    assert synthetic.payload["synthetic"] is True
    assert synthetic.related_event_id is None
    assert "filesystem_synthetic_discovery_not_temporally_correlated" in synthetic.anomalies
    assert correlation["synthetic_discoveries_not_correlated"] == 1
    assert raw["gap_records"] == 6
    assert raw["watch_limit_records"] == 1
    for diagnostic in observations[1:]:
        assert diagnostic.status is EventStatus.INCOMPLETE
        assert diagnostic.targets == []
        assert "filesystem_capture_incomplete" in diagnostic.anomalies

    graph = build_provenance([command.as_dict(), *(event.as_dict() for event in observations)])
    diagnostic_ids = {event.event_id for event in observations[1:]}
    assert not any(
        edge["source"] in diagnostic_ids and edge["type"] == "OBSERVES_ACTIVITY"
        for edge in graph["edges"]
    )


def test_reconcile_uses_capture_time_and_remains_an_observation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "module.py").write_text("def value():\n    return 2\n", encoding="utf-8")
    layout = RunLayout.create(tmp_path / "run", repo=repo)
    atomic_json_dump(
        layout.manifest,
        {"repo": str(repo), "status": "completed"},
    )
    write_jsonl(
        layout.events,
        [
            {
                "event_id": "later-command",
                "seq": 1,
                "source": "app_server",
                "source_event": "item/completed",
                "action_type": "command_execution",
                "status": "completed",
                "timestamp_start_ns": 500,
                "timestamp_end_ns": 600,
                "payload": {
                    "_source_seq": 1,
                    "item": {"id": "later-command", "type": "commandExecution"},
                },
            }
        ],
    )
    baseline = layout.root / "snapshots" / "baseline" / "module.py"
    after = layout.root / "snapshots" / "items" / "window" / "module.py"
    baseline.parent.mkdir(parents=True)
    after.parent.mkdir(parents=True)
    baseline.write_text("def value():\n    return 1\n", encoding="utf-8")
    after.write_text("def value():\n    return 2\n", encoding="utf-8")
    write_jsonl(
        layout.root / "snapshots" / "index.jsonl",
        [
            {
                "seq": 2,
                "item_id": "filesystem-window-1",
                "action_type": "filesystem_observation",
                "path": "module.py",
                "before": "baseline/module.py",
                "after": "items/window/module.py",
                "reported_by_app_server": False,
                "capture_source": "filesystem_event_window",
                "capture_started_monotonic_ns": 250,
                "capture_ended_monotonic_ns": 300,
                "capture_started_wall_time_ns": 1_000,
                "capture_ended_wall_time_ns": 1_050,
                "observed_from_monotonic_ns": 100,
                "observed_to_monotonic_ns": 200,
            }
        ],
    )

    enriched = enrich_run(layout.root)
    reconcile = next(
        action for action in enriched if action["action_type"] == "workspace_reconcile"
    )
    assert [action["event_id"] for action in enriched] == [
        reconcile["event_id"],
        "later-command",
    ]
    assert reconcile["timestamp_start_ns"] == 250
    assert reconcile["timestamp_end_ns"] == 300
    assert reconcile["wall_time_start_ns"] == 1_000
    assert reconcile["anomalies"] == [
        "workspace_change_observed_after_filesystem_event_window"
    ]
    assert all(
        str(function["role"]).startswith("observed_")
        for function in reconcile["affected_functions"]
    )

    summary = json_load(layout.root / "summary.json")
    assert summary["workspace_writes"] == 0
    assert summary["hash_scan_writes"] == 0
    assert summary["workspace_observed_changes"] == 1
    assert summary["function_modifications"] == 0
    assert summary["observed_function_modifications"] >= 1
    graph = json_load(layout.graph)
    observation_edges = [
        edge
        for edge in graph["edges"]
        if edge["source"] == reconcile["event_id"]
        and edge["type"] == "OBSERVES_CHANGE"
    ]
    assert observation_edges
    assert {
        edge["evidence"] for edge in observation_edges
    } == {"filesystem_event_window_reconciliation"}
    assert any(
        edge["source"] == reconcile["event_id"]
        and edge["target"] == "later-command"
        and edge["type"] == "PRECEDES"
        for edge in graph["edges"]
    )


def test_compare_normalizes_disabled_audit_and_excludes_reconcile(tmp_path: Path) -> None:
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
        warning.startswith("file_audit.")
        for warning in _compatibility_warnings(
            common,
            {
                **common,
                "file_audit": {
                    "requested": "off",
                    "enabled": False,
                    "status": "disabled",
                    "max_events": 100_000,
                },
            },
        )
    )
    warnings = _compatibility_warnings(
        {
            **common,
            "file_audit": {
                "requested": "inotify",
                "enabled": True,
                "status": "completed",
                "backend": "linux_inotify",
                "max_events": 10,
                "collector": {"kernel_overflows": 0, "jsonl_dropped": 0},
            },
        },
        {
            **common,
            "file_audit": {
                "requested": "inotify",
                "enabled": True,
                "status": "degraded",
                "backend": "linux_inotify",
                "max_events": 10,
                "known_loss_detected": True,
                "collector": {"kernel_overflows": 1, "jsonl_dropped": 2},
            },
        },
    )
    assert any("file_audit.status differs" in warning for warning in warnings)
    assert any("file_audit.known_loss_detected differs" in warning for warning in warnings)
    assert any("file_audit.kernel_overflows differs" in warning for warning in warnings)
    assert any("file_audit.jsonl_dropped differs" in warning for warning in warnings)

    layouts = [
        RunLayout.create(tmp_path / name)
        for name in ("compare-a", "compare-b")
    ]
    command = {
        "event_id": "command",
        "seq": 1,
        "action_type": "command_execution",
        "status": "completed",
        "tool": "shell",
        "operation": "true",
    }
    reconcile = {
        "event_id": "observer-only",
        "seq": 2,
        "action_type": "workspace_reconcile",
        "status": "completed",
        "operation": "observed background change",
    }
    for index, layout in enumerate(layouts):
        atomic_json_dump(layout.manifest, common)
        atomic_json_dump(
            layout.enriched,
            [command, reconcile] if index == 0 else [command],
        )
    output = _compare(layouts[0].root, layouts[1].root, tmp_path / "comparison")
    comparison = json_load(output.parent / "comparison.json")
    assert comparison["token_count_a"] == comparison["token_count_b"] == 1


def test_render_orders_null_time_last_and_surfaces_audit_loss(tmp_path: Path) -> None:
    layout = RunLayout.create(tmp_path / "render-run")
    atomic_json_dump(layout.manifest, {"run_id": "render", "status": "completed"})
    atomic_json_dump(
        layout.root / "summary.json",
        {
            "file_audit": {
                "status": "degraded",
                "known_loss_detected": True,
                "raw": {"valid_records": 2, "gap_records": 1},
                "collector": {"kernel_overflows": 1},
            }
        },
    )
    bad_name = "bad-\udcff.py"
    actions = [
        {
            "event_id": "missing-time",
            "seq": 1,
            "action_type": "workspace_reconcile",
            "status": "completed",
            "timestamp_start_ns": None,
            "affected_files": [bad_name],
            "affected_functions": [
                {"path": bad_name, "name": "changed", "role": "observed_write"}
            ],
        },
        {
            "event_id": "timed",
            "seq": 2,
            "action_type": "command_execution",
            "status": "completed",
            "timestamp_start_ns": 100,
            "timestamp_end_ns": 200,
        },
    ]

    output = render_timeline(layout.root, actions)
    html = output.read_text(encoding="utf-8")
    marker = '<script id="trace-data" type="application/json">'
    payload = html.split(marker, 1)[1].split("</script>", 1)[0]
    embedded = json.loads(payload)
    assert [event["event_id"] for event in embedded["events"]] == [
        "timed",
        "missing-time",
    ]
    assert embedded["events"][1]["affected_files"] == [bad_name]
    assert embedded["events"][1]["observation_only"] is True
    assert embedded["summary"]["file_audit"]["raw"]["gap_records"] == 1
    assert embedded["summary"]["file_audit"]["known_loss_detected"] is True
    assert "完整性与丢失诊断" in html
