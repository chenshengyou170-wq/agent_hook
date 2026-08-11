from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import codexscope.render as render_module
from codexscope.enrich import enrich_run
from codexscope.model import CanonicalEvent, EventPhase, EventSource, EventStatus
from codexscope.normalize import (
    correlate_hook_events,
    normalize_appserver,
    normalize_hooks,
    normalize_run,
)
from codexscope.provenance import build_provenance
from codexscope.render import render_timeline
from codexscope.storage import RunLayout, atomic_json_dump, iter_jsonl, json_load, write_jsonl


def _server_row(
    seq: int,
    method: str,
    params: dict[str, Any],
    *,
    mono_ns: int | None = None,
    wall_ns: int | None = None,
) -> dict[str, Any]:
    return {
        "seq": seq,
        "direction": "server_to_client",
        "mono_ns": mono_ns if mono_ns is not None else seq * 100,
        "wall_time_ns": wall_ns if wall_ns is not None else seq * 1_000,
        "message": {"method": method, "params": params},
    }


def test_normalize_items_pairs_completion_and_marks_dangling_start_incomplete() -> None:
    rows = [
        _server_row(
            1,
            "turn/started",
            {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "inProgress"}},
        ),
        _server_row(
            2,
            "item/started",
            {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {
                    "id": "command-1",
                    "type": "commandExecution",
                    "status": "inProgress",
                    "command": "python -m pytest tests/test_parser.py",
                    "cwd": "/repo",
                },
            },
        ),
        _server_row(
            3,
            "item/commandExecution/outputDelta",
            {"threadId": "thread-1", "turnId": "turn-1", "itemId": "command-1", "delta": "one passed\n"},
        ),
        _server_row(
            4,
            "item/completed",
            {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {
                    "id": "command-1",
                    "type": "commandExecution",
                    "status": "completed",
                    "command": "python -m pytest tests/test_parser.py",
                    "cwd": "/repo",
                    "exitCode": 0,
                    "durationMs": 12.5,
                },
            },
        ),
        _server_row(
            5,
            "item/started",
            {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {
                    "id": "command-2",
                    "type": "commandExecution",
                    "status": "inProgress",
                    "command": "make test",
                    "cwd": "/repo",
                },
            },
        ),
        _server_row(
            6,
            "item/commandExecution/outputDelta",
            {"threadId": "thread-1", "turnId": "turn-1", "itemId": "command-2", "delta": "still running"},
        ),
        _server_row(
            7,
            "turn/completed",
            {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "completed"}},
        ),
    ]

    by_id = {event.event_id: event for event in normalize_appserver(rows)}

    completed = by_id["item:command-1"]
    assert completed.phase is EventPhase.COMPLETED
    assert completed.status is EventStatus.COMPLETED
    assert completed.source_event == "item/completed"
    assert completed.timestamp_start_ns == 200
    assert completed.timestamp_end_ns == 400
    assert completed.parent_event_id == "turn:turn-1"
    assert completed.operation == "python -m pytest tests/test_parser.py"
    assert completed.exit_code == 0
    assert completed.duration_ms == 12.5
    assert completed.payload["output"] == "one passed\n"
    assert completed.anomalies == []

    incomplete = by_id["item:command-2"]
    assert incomplete.phase is EventPhase.INCOMPLETE
    assert incomplete.status is EventStatus.INCOMPLETE
    assert incomplete.source_event == "item/started"
    assert incomplete.timestamp_start_ns == 500
    assert incomplete.timestamp_end_ns == 700
    assert incomplete.parent_event_id == "turn:turn-1"
    assert incomplete.payload["partial_output"] == "still running"
    assert incomplete.anomalies == ["item_did_not_complete"]


def test_normalize_pairs_hook_lifecycle_and_preserves_failed_turn() -> None:
    rows = [
        _server_row(
            1,
            "turn/started",
            {"threadId": "thread-1", "turn": {"id": "turn-failed", "status": "inProgress"}},
        ),
        _server_row(
            2,
            "hook/started",
            {
                "threadId": "thread-1",
                "turnId": "turn-failed",
                "run": {"id": "hook-1", "eventName": "PreToolUse", "status": "inProgress"},
            },
        ),
        _server_row(
            3,
            "hook/completed",
            {
                "threadId": "thread-1",
                "turnId": "turn-failed",
                "run": {
                    "id": "hook-1",
                    "eventName": "PreToolUse",
                    "status": "completed",
                    "durationMs": 0.75,
                },
            },
        ),
        _server_row(
            4,
            "turn/completed",
            {
                "threadId": "thread-1",
                "turn": {
                    "id": "turn-failed",
                    "status": "failed",
                    "durationMs": 9,
                    "error": {"message": "tool failed"},
                },
            },
        ),
    ]

    events = normalize_appserver(rows)
    by_id = {event.event_id: event for event in events}

    hook = next(event for event in events if event.hook_run_id == "hook-1")
    assert hook.source is EventSource.APP_SERVER
    assert hook.source_event == "hook/completed"
    assert hook.phase is EventPhase.COMPLETED
    assert hook.status is EventStatus.COMPLETED
    assert hook.timestamp_start_ns == 200
    assert hook.timestamp_end_ns == 300
    assert hook.parent_event_id == "turn:turn-failed"
    assert hook.tool == "PreToolUse"
    assert hook.hook_event_name == "PreToolUse"
    assert hook.duration_ms == 0.75
    assert hook.anomalies == []
    assert not any(event.source_event == "hook/started" for event in events)

    terminal_turn = next(event for event in events if event.source_event == "turn/completed")
    assert terminal_turn.turn_id == "turn-failed"
    assert terminal_turn.parent_event_id == "turn:turn-failed"
    assert terminal_turn.phase is EventPhase.FAILED
    assert terminal_turn.status is EventStatus.FAILED
    assert terminal_turn.duration_ms == 9
    assert terminal_turn.anomalies == ["turn_error"]


def test_normalize_run_merges_hook_spool_with_app_server_events(tmp_path: Path) -> None:
    layout = RunLayout.create(tmp_path / "run")
    write_jsonl(
        layout.appserver_raw,
        [
            _server_row(
                2,
                "thread/status/changed",
                {"threadId": "thread-1", "status": "idle"},
                mono_ns=200,
                wall_ns=2_000,
            )
        ],
    )
    write_jsonl(
        layout.hooks_raw,
        [
            {
                "schema": "codexscope.hook.v1",
                "source": "hook",
                "wall_time_ns": 1_000,
                "monotonic_ns": 100,
                "session_id": "session-1",
                "turn_id": "turn-1",
                "hook_event_name": "PostToolUse",
                "payload": {
                    "session_id": "session-1",
                    "turn_id": "turn-1",
                    "hook_event_name": "PostToolUse",
                    "cwd": "/repo",
                    "tool_name": "shell",
                    "tool_response": {"status": "ok"},
                },
            }
        ],
    )

    rows = normalize_run(layout.root)

    assert [row["source"] for row in rows] == ["hook", "app_server"]
    assert [row["seq"] for row in rows] == [1, 2]
    hook = rows[0]
    assert hook["source_event"] == "PostToolUse"
    assert hook["action_type"] == "hook_input"
    assert hook["session_id"] == "session-1"
    assert hook["turn_id"] == "turn-1"
    assert hook["tool"] == "shell"
    assert hook["cwd"] == "/repo"
    assert hook["payload"]["hook_input"]["tool_response"] == {"status": "ok"}
    assert list(iter_jsonl(layout.events)) == rows

    summary = json_load(layout.root / "normalization_summary.json")
    assert summary["event_count"] == 2
    assert summary["source_counts"] == {"app_server": 1, "hook": 1}
    assert summary["action_counts"] == {"hook_input": 1, "thread": 1}


def test_normalization_summary_keeps_latest_cumulative_usage_per_thread(
    tmp_path: Path,
) -> None:
    layout = RunLayout.create(tmp_path / "run")

    def usage(total: int) -> dict[str, Any]:
        return {
            "last": {
                "cachedInputTokens": total // 10,
                "inputTokens": total // 2,
                "outputTokens": total // 5,
                "reasoningOutputTokens": total // 20,
                "totalTokens": total,
            },
            "total": {
                "cachedInputTokens": total // 10,
                "inputTokens": total // 2,
                "outputTokens": total // 5,
                "reasoningOutputTokens": total // 20,
                "totalTokens": total,
            },
            "modelContextWindow": 200_000,
        }

    write_jsonl(
        layout.appserver_raw,
        [
            _server_row(
                1,
                "thread/tokenUsage/updated",
                {
                    "threadId": "thread-a",
                    "turnId": "turn-a-1",
                    "tokenUsage": usage(100),
                },
            ),
            _server_row(
                2,
                "thread/tokenUsage/updated",
                {
                    "threadId": "thread-b",
                    "turnId": "turn-b-1",
                    "tokenUsage": usage(20),
                },
            ),
            _server_row(
                3,
                "thread/tokenUsage/updated",
                {
                    "threadId": "thread-a",
                    "turnId": "turn-a-2",
                    "tokenUsage": usage(150),
                },
            ),
        ],
    )

    rows = normalize_run(layout.root)
    summary = json_load(layout.root / "normalization_summary.json")
    token_summary = summary["token_usage"]

    assert [row["action_type"] for row in rows] == ["token_usage"] * 3
    assert token_summary["updates"] == 3
    assert token_summary["valid_updates"] == 3
    assert token_summary["invalid_updates"] == 0
    assert [item["thread_id"] for item in token_summary["latest_by_thread"]] == [
        "thread-a",
        "thread-b",
    ]
    assert token_summary["latest_by_thread"][0]["turn_id"] == "turn-a-2"
    assert token_summary["latest_by_thread"][0]["total"]["total_tokens"] == 150
    assert token_summary["aggregate_total"] == {
        "cached_input_tokens": 17,
        "input_tokens": 85,
        "output_tokens": 34,
        "reasoning_output_tokens": 8,
        "total_tokens": 170,
    }
    assert (
        token_summary["aggregate_semantics"]
        == "sum_of_latest_cumulative_total_per_thread"
    )


def test_function_hooks_correlate_pre_tool_post_across_both_sources(
    tmp_path: Path,
) -> None:
    layout = RunLayout.create(tmp_path / "run")
    routing = {"threadId": "thread-1", "turnId": "turn-1"}
    write_jsonl(
        layout.appserver_raw,
        [
            _server_row(
                1,
                "turn/started",
                {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "inProgress"}},
                mono_ns=50,
            ),
            _server_row(
                2,
                "hook/started",
                {
                    **routing,
                    "run": {
                        "id": "pre-tool-use:0:/hooks.json:tool-1",
                        "eventName": "preToolUse",
                        "status": "running",
                    },
                },
                mono_ns=80,
            ),
            _server_row(
                3,
                "hook/completed",
                {
                    **routing,
                    "run": {
                        "id": "pre-tool-use:0:/hooks.json:tool-1",
                        "eventName": "preToolUse",
                        "status": "completed",
                    },
                },
                mono_ns=90,
            ),
            _server_row(
                4,
                "item/started",
                {
                    **routing,
                    "item": {
                        "id": "tool-1",
                        "type": "commandExecution",
                        "status": "inProgress",
                        "command": "missing-command",
                        "cwd": "/repo",
                    },
                },
                mono_ns=200,
            ),
            _server_row(
                5,
                "item/completed",
                {
                    **routing,
                    "item": {
                        "id": "tool-1",
                        "type": "commandExecution",
                        "status": "failed",
                        "command": "missing-command",
                        "cwd": "/repo",
                        "exitCode": 127,
                    },
                },
                mono_ns=300,
            ),
            _server_row(
                6,
                "hook/started",
                {
                    **routing,
                    "run": {
                        "id": "post-tool-use:2:/hooks.json:tool-1",
                        "eventName": "postToolUse",
                        "status": "running",
                    },
                },
                mono_ns=310,
            ),
            _server_row(
                7,
                "hook/completed",
                {
                    **routing,
                    "run": {
                        "id": "post-tool-use:2:/hooks.json:tool-1",
                        "eventName": "postToolUse",
                        "status": "completed",
                    },
                },
                mono_ns=320,
            ),
        ],
    )
    write_jsonl(
        layout.hooks_raw,
        [
            {
                "monotonic_ns": 100,
                "wall_time_ns": 1_000,
                "session_id": "session-1",
                "thread_id": "thread-1",
                "turn_id": "turn-1",
                "hook_event_name": "PreToolUse",
                "tool_use_id": "tool-1",
                "payload": {
                    "session_id": "session-1",
                    "thread_id": "thread-1",
                    "turn_id": "turn-1",
                    "hook_event_name": "PreToolUse",
                    "tool_use_id": "tool-1",
                    "tool_name": "Bash",
                },
            },
            {
                "monotonic_ns": 350,
                "wall_time_ns": 3_500,
                "session_id": "session-1",
                "thread_id": "thread-1",
                "turn_id": "turn-1",
                "hook_event_name": "PostToolUse",
                "tool_use_id": "tool-1",
                "payload": {
                    "session_id": "session-1",
                    "thread_id": "thread-1",
                    "turn_id": "turn-1",
                    "hook_event_name": "PostToolUse",
                    "tool_use_id": "tool-1",
                    "tool_name": "Bash",
                    "tool_response": "command not found",
                },
            },
        ],
    )

    rows = normalize_run(layout.root)
    command = next(row for row in rows if row["action_type"] == "command_execution")
    assert command["status"] == "failed"
    assert command["exit_code"] == 127
    assert command["item_id"] == "tool-1"
    assert command["tool_use_id"] is None

    hooks = [row for row in rows if row["action_type"] in {"hook", "hook_input"}]
    assert len(hooks) == 4
    assert {row["hook_event_name"] for row in hooks} == {"PreToolUse", "PostToolUse"}
    assert {row["tool_use_id"] for row in hooks} == {None, "tool-1"}
    assert all(row["item_id"] is None for row in hooks)
    spool_hooks = [row for row in hooks if row["source"] == "hook"]
    appserver_hooks = [row for row in hooks if row["source"] == "app_server"]
    assert {row["related_event_id"] for row in spool_hooks} == {
        command["event_id"]
    }
    assert all(row["related_event_id"] is None for row in appserver_hooks)
    assert all(row["parent_event_id"] == "turn:turn-1" for row in hooks)
    assert {
        row["correlation_evidence"] for row in spool_hooks
    } == {"hook_input.tool_use_id == app_server.item.id"}
    assert {row["correlation_kind"] for row in spool_hooks} == {"hook_to_tool"}
    assert {row["correlation_confidence"] for row in spool_hooks} == {1.0}

    summary = json_load(layout.root / "normalization_summary.json")
    assert summary["hook_correlation"] == {
        "hook_events": 4,
        "tool_scoped_hook_events": 4,
        "tool_hook_events_with_id": 2,
        "correlated_hook_events": 2,
        "unmatched_hook_events_with_id": 0,
        "spool_tool_hook_events": 2,
        "correlated_spool_tool_hook_events": 2,
        "tool_calls_with_hook_evidence": 1,
        "approval_requests_with_hook_evidence": 0,
        "complete_pre_post_pairs": 1,
        "pre_only_pairs": 0,
        "post_only_pairs": 0,
    }

    graph = build_provenance(rows)
    correlation_edges = [
        edge for edge in graph["edges"] if edge["type"] == "CORRELATES_WITH"
    ]
    assert len(correlation_edges) == 2
    assert {edge["target"] for edge in correlation_edges} == {command["event_id"]}
    assert {edge["evidence"] for edge in correlation_edges} == {
        "hook_input.tool_use_id == app_server.item.id",
    }
    assert any(edge["type"] == "CONTAINS" for edge in graph["edges"])
    assert not any(
        edge["type"] == "TRIGGERS"
        and edge["evidence"] == "canonical_event.parent_event_id"
        for edge in graph["edges"]
    )


def test_appserver_hook_lifecycle_pairs_by_scope_not_only_run_id() -> None:
    run = {"id": "shared-run", "eventName": "preToolUse"}
    rows = [
        _server_row(
            1,
            "hook/started",
            {"threadId": "thread-a", "turnId": "turn-a", "run": {**run, "status": "running"}},
            mono_ns=100,
        ),
        _server_row(
            2,
            "hook/started",
            {"threadId": "thread-b", "turnId": "turn-b", "run": {**run, "status": "running"}},
            mono_ns=200,
        ),
        _server_row(
            3,
            "hook/completed",
            {"threadId": "thread-b", "turnId": "turn-b", "run": {**run, "status": "completed"}},
            mono_ns=300,
        ),
        _server_row(
            4,
            "hook/completed",
            {"threadId": "thread-a", "turnId": "turn-a", "run": {**run, "status": "completed"}},
            mono_ns=400,
        ),
    ]

    hooks = [event for event in normalize_appserver(rows) if event.action_type == "hook"]

    assert len(hooks) == 2
    assert len({event.event_id for event in hooks}) == 2
    by_thread = {event.thread_id: event for event in hooks}
    assert (by_thread["thread-a"].timestamp_start_ns, by_thread["thread-a"].timestamp_end_ns) == (
        100,
        400,
    )
    assert (by_thread["thread-b"].timestamp_start_ns, by_thread["thread-b"].timestamp_end_ns) == (
        200,
        300,
    )
    assert all(event.hook_event_name == "PreToolUse" for event in hooks)
    assert all(event.anomalies == [] for event in hooks)


def test_hook_lifecycle_does_not_pair_across_explicitly_conflicting_scopes() -> None:
    run = {"id": "shared-run", "eventName": "preToolUse"}
    rows = [
        _server_row(
            1,
            "hook/started",
            {"threadId": "thread-a", "turnId": "turn-a", "run": {**run, "status": "running"}},
            mono_ns=100,
        ),
        _server_row(
            2,
            "hook/completed",
            {"threadId": "thread-b", "turnId": "turn-b", "run": {**run, "status": "completed"}},
            mono_ns=200,
        ),
    ]

    hooks = [event for event in normalize_appserver(rows) if event.action_type == "hook"]

    assert len(hooks) == 2
    by_thread = {event.thread_id: event for event in hooks}
    assert by_thread["thread-a"].anomalies == ["hook_did_not_complete"]
    assert by_thread["thread-b"].anomalies == ["hook_completion_without_start"]
    assert by_thread["thread-a"].timestamp_end_ns == 200
    assert by_thread["thread-b"].timestamp_start_ns == 200


def test_hook_correlation_requires_every_shared_scope_dimension() -> None:
    hook = CanonicalEvent(
        event_id="hook-a",
        seq=1,
        source=EventSource.HOOK,
        source_event="PreToolUse",
        action_type="hook_input",
        thread_id="thread-a",
        turn_id="shared-turn",
        tool_use_id="shared-tool",
        hook_event_name="PreToolUse",
        payload={"_tool_use_id_evidence": "hook_input.tool_use_id"},
    )
    tool_a = CanonicalEvent(
        event_id="tool-a",
        seq=2,
        source=EventSource.APP_SERVER,
        source_event="item/completed",
        action_type="command_execution",
        thread_id="thread-a",
        turn_id="shared-turn",
        item_id="shared-tool",
        payload={"item": {"id": "shared-tool", "type": "commandExecution"}},
    )
    tool_b = CanonicalEvent(
        event_id="tool-b",
        seq=3,
        source=EventSource.APP_SERVER,
        source_event="item/completed",
        action_type="command_execution",
        thread_id="thread-b",
        turn_id="shared-turn",
        item_id="shared-tool",
        payload={"item": {"id": "shared-tool", "type": "commandExecution"}},
    )

    summary = correlate_hook_events([hook, tool_a, tool_b])

    assert hook.related_event_id == "tool-a"
    assert hook.anomalies == []
    assert summary["correlated_hook_events"] == 1


def test_hook_correlation_reports_pre_only_and_post_only_pairs() -> None:
    tools = [
        CanonicalEvent(
            event_id=f"tool-{index}",
            seq=index,
            source=EventSource.APP_SERVER,
            source_event="item/completed",
            action_type="command_execution",
            turn_id="turn-1",
            item_id=f"item-{index}",
            payload={"item": {"id": f"item-{index}", "type": "commandExecution"}},
        )
        for index in (1, 2)
    ]
    hooks = [
        CanonicalEvent(
            event_id="pre-only",
            seq=3,
            source=EventSource.HOOK,
            source_event="PreToolUse",
            action_type="hook_input",
            turn_id="turn-1",
            tool_use_id="item-1",
            hook_event_name="PreToolUse",
            payload={"_tool_use_id_evidence": "hook_input.tool_use_id"},
        ),
        CanonicalEvent(
            event_id="post-only",
            seq=4,
            source=EventSource.HOOK,
            source_event="PostToolUse",
            action_type="hook_input",
            turn_id="turn-1",
            tool_use_id="item-2",
            hook_event_name="PostToolUse",
            payload={"_tool_use_id_evidence": "hook_input.tool_use_id"},
        ),
    ]

    summary = correlate_hook_events([*tools, *hooks])

    assert summary["complete_pre_post_pairs"] == 0
    assert summary["pre_only_pairs"] == 1
    assert summary["post_only_pairs"] == 1


def test_synthetic_item_event_id_is_never_used_as_a_tool_correlation_id() -> None:
    tool = normalize_appserver(
        [
            _server_row(
                1,
                "item/completed",
                {
                    "threadId": "thread-1",
                    "turnId": "turn-1",
                    "item": {
                        "type": "commandExecution",
                        "status": "completed",
                        "command": "true",
                    },
                },
            )
        ]
    )[0]
    hook = CanonicalEvent(
        event_id="hook-synthetic",
        seq=2,
        source=EventSource.HOOK,
        source_event="PreToolUse",
        action_type="hook_input",
        thread_id="thread-1",
        turn_id="turn-1",
        tool_use_id="seq-1",
        hook_event_name="PreToolUse",
        payload={"_tool_use_id_evidence": "hook_input.tool_use_id"},
    )

    summary = correlate_hook_events([tool, hook])

    assert tool.item_id == "seq-1"
    assert tool.tool_use_id is None
    assert hook.related_event_id is None
    assert hook.anomalies == ["hook_tool_event_not_observed"]
    assert summary["unmatched_hook_events_with_id"] == 1


def test_non_shell_local_tools_use_the_same_exact_hook_correlation() -> None:
    item_specs = [
        ("file-1", {"type": "fileChange", "changes": [], "status": "completed"}),
        (
            "mcp-1",
            {"type": "mcpToolCall", "server": "files", "tool": "write", "status": "completed"},
        ),
        (
            "dynamic-1",
            {"type": "dynamicToolCall", "namespace": "local", "tool": "edit", "status": "completed"},
        ),
        ("image-1", {"type": "imageView", "path": "image.png"}),
    ]
    appserver_rows = [
        _server_row(
            index,
            "item/completed",
            {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "item": {"id": item_id, **item},
            },
        )
        for index, (item_id, item) in enumerate(item_specs, start=1)
    ]
    hook_rows = [
        {
            "monotonic_ns": 1_000 + index,
            "thread_id": "thread-1",
            "turn_id": "turn-1",
            "hook_event_name": "PreToolUse",
            "tool_use_id": item_id,
            "payload": {
                "thread_id": "thread-1",
                "turn_id": "turn-1",
                "hook_event_name": "PreToolUse",
                "tool_use_id": item_id,
            },
        }
        for index, (item_id, _item) in enumerate(item_specs, start=1)
    ]
    events = [*normalize_appserver(appserver_rows), *normalize_hooks(hook_rows)]

    summary = correlate_hook_events(events)
    hooks = [event for event in events if event.action_type == "hook_input"]

    assert summary["correlated_hook_events"] == len(item_specs)
    assert summary["unmatched_hook_events_with_id"] == 0
    assert all(hook.related_event_id is not None for hook in hooks)
    assert {hook.correlation_kind for hook in hooks} == {"hook_to_tool"}


def test_permission_hook_correlates_to_declined_approval_without_tool_item(
    tmp_path: Path,
) -> None:
    layout = RunLayout.create(tmp_path / "run")
    write_jsonl(
        layout.appserver_raw,
        [
            {
                "seq": 1,
                "direction": "server_to_client",
                "mono_ns": 100,
                "wall_time_ns": 1_000,
                "message": {
                    "id": "approval-1",
                    "method": "item/commandExecution/requestApproval",
                    "params": {
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "itemId": "tool-approval",
                        "command": "dangerous-command",
                    },
                },
            },
            {
                "seq": 2,
                "direction": "client_to_server",
                "mono_ns": 200,
                "wall_time_ns": 2_000,
                "message": {
                    "id": "approval-1",
                    "result": {"decision": "decline"},
                },
            },
        ],
    )
    write_jsonl(
        layout.hooks_raw,
        [
            {
                "monotonic_ns": 150,
                "wall_time_ns": 1_500,
                "thread_id": "thread-1",
                "turn_id": "turn-1",
                "hook_event_name": "PermissionRequest",
                "tool_use_id": "tool-approval",
                "payload": {
                    "thread_id": "thread-1",
                    "turn_id": "turn-1",
                    "hook_event_name": "PermissionRequest",
                    "tool_use_id": "tool-approval",
                    "tool_name": "Bash",
                },
            }
        ],
    )

    rows = normalize_run(layout.root)
    approval = next(row for row in rows if row["action_type"] == "approval_request")
    hook = next(row for row in rows if row["action_type"] == "hook_input")

    assert approval["status"] == "declined"
    assert hook["related_event_id"] == approval["event_id"]
    assert hook["correlation_kind"] == "hook_to_approval"
    assert hook["correlation_evidence"] == (
        "hook_input.tool_use_id == app_server.request.params.itemId"
    )
    assert hook["anomalies"] == []
    summary = json_load(layout.root / "normalization_summary.json")
    assert summary["hook_correlation"]["approval_requests_with_hook_evidence"] == 1
    assert summary["hook_correlation"]["unmatched_hook_events_with_id"] == 0
    graph = build_provenance(rows)
    edge = next(edge for edge in graph["edges"] if edge["type"] == "CORRELATES_WITH")
    assert edge["target"] == approval["event_id"]
    assert edge["correlation_kind"] == "hook_to_approval"


def test_real_demo_replays_all_explicit_function_hook_pairs(tmp_path: Path) -> None:
    project = Path(__file__).parents[1]
    fixture = project / "tests" / "fixtures" / "demo_run"
    run_dir = tmp_path / "demo-run"
    shutil.copytree(fixture, run_dir)

    repo = tmp_path / "demo-repo"
    repo.mkdir()
    (repo / "main.py").write_text(
        'def hello():\n    return "world"\n', encoding="utf-8"
    )
    subprocess.run(["git", "init", "--quiet"], cwd=repo, check=True)
    subprocess.run(["git", "add", "main.py"], cwd=repo, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=CodexScope Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "fixture baseline",
        ],
        cwd=repo,
        check=True,
    )

    recorded_repo = "/fixture/demo-repo"
    for relative in ("raw/appserver.jsonl", "raw/hooks.jsonl", "snapshots/index.jsonl"):
        path = run_dir / relative
        path.write_text(
            path.read_text(encoding="utf-8").replace(recorded_repo, str(repo)),
            encoding="utf-8",
        )
    manifest = json_load(run_dir / "manifest.json")
    manifest["repo"] = str(repo)
    manifest["git"]["repo"] = manifest["repo"]
    manifest["git"]["git_head"] = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    atomic_json_dump(run_dir / "manifest.json", manifest)

    rows = normalize_run(run_dir)
    actions = enrich_run(run_dir)
    summary = json_load(run_dir / "normalization_summary.json")

    assert len(rows) == 45
    turn_request = next(row for row in rows if row["action_type"] == "turn_request")
    assert turn_request["thread_id"] == manifest["thread_id"]
    assert turn_request["turn_id"] == manifest["turn_id"]
    assert summary["hook_correlation"] == {
        "hook_events": 26,
        "tool_scoped_hook_events": 20,
        "tool_hook_events_with_id": 10,
        "correlated_hook_events": 10,
        "unmatched_hook_events_with_id": 0,
        "spool_tool_hook_events": 10,
        "correlated_spool_tool_hook_events": 10,
        "tool_calls_with_hook_evidence": 5,
        "approval_requests_with_hook_evidence": 0,
        "complete_pre_post_pairs": 5,
        "pre_only_pairs": 0,
        "post_only_pairs": 0,
    }
    assert summary["anomalies"] == []

    modified = next(action for action in actions if action["affected_functions"])
    assert modified["action_type"] == "command_execution"
    assert {function["name"] for function in modified["affected_functions"]} == {
        "hello"
    }
    related_hooks = [
        action
        for action in actions
        if action.get("related_event_id") == modified["event_id"]
    ]
    assert {hook["hook_event_name"] for hook in related_hooks} == {
        "PreToolUse",
        "PostToolUse",
    }
    graph = json_load(run_dir / "provenance_graph.json")
    assert any(
        edge["type"] == "CORRELATES_WITH"
        and edge["target"] == modified["event_id"]
        for edge in graph["edges"]
    )
    assert any(
        edge["type"] == "MODIFIES"
        and edge["source"] == modified["event_id"]
        and graph_node["name"] == "hello"
        for edge in graph["edges"]
        for graph_node in graph["nodes"]
        if graph_node["id"] == edge["target"] and graph_node["type"] == "function"
    )


def test_render_embeds_parseable_application_json_without_raw_payload(tmp_path: Path) -> None:
    layout = RunLayout.create(tmp_path / "run")
    atomic_json_dump(layout.manifest, {"run_id": "run-1", "status": "completed"})
    atomic_json_dump(
        layout.root / "summary.json",
        {
            "token_usage": {
                "aggregate_total": {"total_tokens": 321},
                "latest_by_thread": [],
            }
        },
    )
    payload_secret = "payload-secret-must-not-leak-7a91"
    operation = "printf '</script><tag>& safe'"
    actions = [
        {
            "event_id": "event-1",
            "seq": 1,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "command_execution",
            "actor": "main_agent",
            "thread_id": "thread-1",
            "turn_id": "turn-1",
            "phase": "completed",
            "status": "completed",
            "timestamp_start_ns": 100,
            "timestamp_end_ns": 200,
            "duration_ms": float("nan"),
            "tool": "shell",
            "operation": operation,
            "payload": {
                "item": {
                    "aggregatedOutput": payload_secret,
                    "credentials": {"password": payload_secret},
                }
            },
        }
    ]

    output = render_timeline(layout.root, actions)
    html = output.read_text(encoding="utf-8")
    match = re.search(
        r'<script\s+id="trace-data"\s+type="application/json">(.*?)</script>',
        html,
        flags=re.DOTALL,
    )

    assert match is not None
    embedded = json.loads(match.group(1))
    assert embedded["manifest"]["run_id"] == "run-1"
    assert embedded["events"][0]["operation"] == operation
    assert embedded["events"][0]["thread_id"] == "thread-1"
    assert embedded["events"][0]["turn_id"] == "turn-1"
    assert embedded["events"][0]["duration_ms"] is None
    assert embedded["summary"]["token_usage"]["aggregate_total"]["total_tokens"] == 321
    assert "payload" not in embedded["events"][0]
    assert payload_secret not in html


def test_render_includes_hook_details_correlations_and_safe_payload(tmp_path: Path) -> None:
    layout = RunLayout.create(tmp_path / "run")
    atomic_json_dump(layout.manifest, {"run_id": "hook-report", "status": "completed"})
    payload_marker = "</script><img src=x onerror=alert(1)>"
    actions = [
        {
            "event_id": "tool-1",
            "seq": 1,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "command_execution",
            "status": "completed",
            "timestamp_start_ns": 100,
            "timestamp_end_ns": 200,
        },
        {
            "event_id": "hook-pre",
            "seq": 2,
            "source": "hook",
            "source_event": "PreToolUse",
            "action_type": "hook_input",
            "status": "completed",
            "timestamp_start_ns": 90,
            "timestamp_end_ns": 90,
            "thread_id": "thread-1",
            "turn_id": "turn-1",
            "hook_event_name": "PreToolUse",
            "hook_run_id": "run-pre",
            "tool_use_id": "tool-source-id",
            "related_event_id": "tool-1",
            "correlation_kind": "hook_to_tool",
            "correlation_evidence": "hook_input.tool_use_id == app_server.item.id",
            "correlation_confidence": 1.0,
            "payload": {"hook_input": {"tool_name": "Bash", "marker": payload_marker}},
        },
        {
            "event_id": "hook-post",
            "seq": 3,
            "source": "hook",
            "source_event": "PostToolUse",
            "action_type": "hook_input",
            "status": "completed",
            "timestamp_start_ns": 210,
            "timestamp_end_ns": 210,
            "thread_id": "thread-1",
            "turn_id": "turn-1",
            "hook_event_name": "PostToolUse",
            "hook_run_id": "run-post",
            "tool_use_id": "tool-source-id",
            "related_event_id": "tool-1",
            "correlation_kind": "hook_to_tool",
            "correlation_evidence": "hook_input.tool_use_id == app_server.item.id",
            "correlation_confidence": 1.0,
            "payload": {"hook_input": {"tool_name": "Bash", "tool_response": {"status": "ok"}}},
        },
    ]
    atomic_json_dump(
        layout.graph,
        {
            "nodes": [
                {"id": "tool-1", "type": "command_execution"},
                {"id": "hook-pre", "type": "hook_input"},
                {"id": "hook-post", "type": "hook_input"},
            ],
            "edges": [
                {
                    "source": "hook-pre",
                    "target": "tool-1",
                    "type": "CORRELATES_WITH",
                    "confidence": 1.0,
                    "evidence": "exact id",
                    "correlation_kind": "hook_to_tool",
                    "hook_event": "PreToolUse",
                    "tool_use_id": "tool-source-id",
                }
            ],
        },
    )

    html = render_timeline(layout.root, actions).read_text(encoding="utf-8")
    match = re.search(
        r'<script\s+id="trace-data"\s+type="application/json">(.*?)</script>',
        html,
        flags=re.DOTALL,
    )
    assert match is not None
    embedded = json.loads(match.group(1))
    assert [row["hook_event_name"] for row in embedded["hooks"]] == [
        "PreToolUse",
        "PostToolUse",
    ]
    assert embedded["hooks"][0]["hook_run_id"] == "run-pre"
    assert embedded["hooks"][0]["tool_use_id"] == "tool-source-id"
    assert embedded["hooks"][0]["related_event_id"] == "tool-1"
    assert embedded["hooks"][0]["payload"]["hook_input"]["marker"] == payload_marker
    assert embedded["reports"]["hooks"]["complete_pre_post_pairs"] == 1
    assert embedded["reports"]["graph"]["hook_edges"][0]["correlation_kind"] == "hook_to_tool"
    assert payload_marker not in html


def test_render_samples_high_volume_hooks_but_aggregates_all(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(render_module, "_MAX_HOOK_ROWS", 3)
    layout = RunLayout.create(tmp_path / "run")
    atomic_json_dump(layout.manifest, {"run_id": "sample-hooks", "status": "completed"})
    actions = [
        {
            "event_id": f"hook-{index}",
            "seq": index,
            "source": "hook",
            "source_event": f"Hook{index}",
            "action_type": "hook_input",
            "hook_event_name": f"Hook{index}",
            "status": "completed",
            "timestamp_start_ns": index,
            "timestamp_end_ns": index,
            "payload": {"hook_input": {"index": index}},
        }
        for index in range(1, 7)
    ]

    html = render_timeline(layout.root, actions).read_text(encoding="utf-8")
    match = re.search(
        r'<script\s+id="trace-data"\s+type="application/json">(.*?)</script>',
        html,
        flags=re.DOTALL,
    )
    assert match is not None
    embedded = json.loads(match.group(1))
    assert len(embedded["hooks"]) == 3
    assert embedded["reports"]["hooks"]["total"] == 6
    assert embedded["reports"]["hooks"]["displayed"] == 3
    assert embedded["reports"]["hooks"]["omitted"] == 3
    assert set(embedded["reports"]["hooks"]["event_names"]) == {
        f"Hook{index}" for index in range(1, 7)
    }


def test_render_includes_runtime_activations_and_preserves_full_graph(tmp_path: Path) -> None:
    layout = RunLayout.create(tmp_path / "run")
    atomic_json_dump(layout.manifest, {"run_id": "run-1", "status": "completed"})
    actions = [
        {
            "event_id": "command-1",
            "seq": 1,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "command_execution",
            "status": "completed",
            "timestamp_start_ns": 100,
            "timestamp_end_ns": 400,
        },
        {
            "event_id": "runtime-1",
            "seq": 2,
            "source": "runtime",
            "source_event": "python_profile",
            "action_type": "function_call",
            "status": "completed",
            "timestamp_start_ns": 200,
            "timestamp_end_ns": 300,
            "process_instance_id": "process-1",
            "runtime_thread_id": 7,
            "language": "python",
            "call_id": "call-1",
            "related_event_id": "command-1",
            "correlation_kind": "runtime_to_command_temporal",
            "correlation_evidence": "unique command window",
            "correlation_confidence": 0.75,
            "executed_functions": [
                {
                    "path": "a.py",
                    "name": "work",
                    "start_line": 1,
                    "end_line": 3,
                    "role": "executed",
                    "confidence": 0.99,
                    "evidence": "python code object",
                }
            ],
        },
        {
            "event_id": "runtime-2",
            "seq": 3,
            "source": "runtime",
            "source_event": "python_profile",
            "action_type": "function_call",
            "status": "completed",
            "timestamp_start_ns": 220,
            "timestamp_end_ns": 260,
            "process_instance_id": "process-1",
            "runtime_thread_id": 7,
            "language": "python",
            "call_id": "call-2",
            "parent_call_id": "call-1",
            "caller_event_id": "runtime-1",
            "related_event_id": "command-1",
            "correlation_kind": "runtime_to_command_temporal",
            "correlation_evidence": "unique command window",
            "correlation_confidence": 0.75,
            "executed_functions": [
                {
                    "path": "a.py",
                    "name": "inner",
                    "start_line": 5,
                    "end_line": 6,
                    "role": "executed",
                    "confidence": 0.99,
                    "evidence": "python code object",
                }
            ],
        },
    ]
    graph = {
        "nodes": [
            {"id": "command-1", "type": "command_execution", "label": "python a.py"},
            {"id": "runtime-1", "type": "function_call", "label": "a.py::work"},
            {"id": "runtime-2", "type": "function_call", "label": "a.py::inner"},
            {"id": "file-1", "type": "file", "label": "a.py"},
            {"id": "function-1", "type": "function", "label": "a.py::work"},
        ],
        "edges": [
            {
                "source": "runtime-1",
                "target": "command-1",
                "type": "CORRELATES_WITH",
                "confidence": 0.75,
                "evidence": "unique command window",
            },
            {
                "source": "runtime-1",
                "target": "function-1",
                "type": "EXECUTES",
                "confidence": 0.99,
                "evidence": "python code object",
            },
            {
                "source": "runtime-1",
                "target": "runtime-2",
                "type": "CALLS",
                "confidence": 1.0,
                "evidence": "runtime parent",
            },
            {
                "source": "command-1",
                "target": "file-1",
                "type": "READS",
                "confidence": 1.0,
                "evidence": "command action",
            },
        ],
    }
    atomic_json_dump(layout.graph, graph)

    output = render_timeline(layout.root, actions)
    html = output.read_text(encoding="utf-8")
    match = re.search(
        r'<script\s+id="trace-data"\s+type="application/json">(.*?)</script>',
        html,
        flags=re.DOTALL,
    )

    assert match is not None
    embedded = json.loads(match.group(1))
    assert [event["event_id"] for event in embedded["events"]] == ["command-1"]
    assert [event["event_id"] for event in embedded["runtime_calls"]] == [
        "runtime-1",
        "runtime-2",
    ]
    runtime = embedded["runtime_calls"][0]
    assert runtime["related_event_id"] == "command-1"
    assert runtime["correlation_confidence"] == 0.75
    assert runtime["executed_functions"][0]["name"] == "work"
    assert runtime["depth"] == 0
    assert embedded["runtime_calls"][1]["caller_event_id"] == "runtime-1"
    assert embedded["runtime_calls"][1]["depth"] == 1
    assert embedded["reports"]["graph"]["node_count"] == 5
    assert embedded["reports"]["graph"]["edge_count"] == 4
    assert "runtime-1" in html
    assert json_load(layout.graph) == graph
