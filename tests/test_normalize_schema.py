from __future__ import annotations

from typing import Any

from codexscope.model import CanonicalEvent, EventPhase, EventSource, EventStatus
from codexscope.normalize import _ITEM_TYPES, normalize_appserver


def _row(
    seq: int,
    direction: str,
    message: dict[str, Any],
) -> dict[str, Any]:
    return {
        "seq": seq,
        "direction": direction,
        "mono_ns": seq * 1_000_000,
        "wall_time_ns": seq * 10_000_000,
        "message": message,
    }


def _notification(seq: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
    return _row(
        seq,
        "server_to_client",
        {"method": method, "params": params},
    )


def _connection_row(
    seq: int,
    connection_id: str,
    direction: str,
    message: dict[str, Any],
) -> dict[str, Any]:
    row = _row(seq, direction, message)
    row["connection_id"] = connection_id
    return row


def test_turn_start_request_is_visible_and_dangling_turn_is_incomplete() -> None:
    rows = [
        _connection_row(
            1,
            "connection-a",
            "client_to_server",
            {
                "id": 7,
                "method": "turn/start",
                "params": {
                    "threadId": "thread-1",
                    "input": [
                        {
                            "type": "text",
                            "text": "[OMITTED]",
                            "text_sha256": "prompt-hash",
                            "text_length": 12,
                        }
                    ],
                },
            },
        ),
        _connection_row(
            2,
            "connection-a",
            "server_to_client",
            {"id": 7, "result": {"turn": {"id": "turn-1", "status": "inProgress"}}},
        ),
        _connection_row(
            3,
            "connection-a",
            "server_to_client",
            {
                "method": "turn/started",
                "params": {
                    "threadId": "thread-1",
                    "turn": {"id": "turn-1", "status": "inProgress"},
                },
            },
        ),
    ]

    events = normalize_appserver(rows)
    request = next(event for event in events if event.action_type == "turn_request")
    assert request.source_event == "turn/start"
    assert request.actor == "user"
    assert request.thread_id == "thread-1"
    assert request.turn_id == "turn-1"
    assert request.status is EventStatus.COMPLETED
    assert request.payload["params"]["input"][0]["text_sha256"] == "prompt-hash"

    turn = next(event for event in events if event.action_type == "turn")
    assert turn.phase is EventPhase.INCOMPLETE
    assert turn.status is EventStatus.INCOMPLETE
    assert turn.anomalies == ["turn_did_not_complete"]


def test_turn_steer_pairs_by_connection_and_preserves_prompt_hash() -> None:
    steer_params = {
        "threadId": "thread-1",
        "expectedTurnId": "turn-1",
        "input": [
            {
                "type": "text",
                "text": "[OMITTED]",
                "text_sha256": "steer-prompt-hash",
                "text_length": 21,
            }
        ],
    }
    rows = [
        _connection_row(
            1,
            "connection-a",
            "client_to_server",
            {"id": 9, "method": "turn/steer", "params": steer_params},
        ),
        # The same request id on another connection is a distinct pending
        # steer and must remain incomplete when only connection-a responds.
        _connection_row(
            2,
            "connection-b",
            "client_to_server",
            {
                "id": 9,
                "method": "turn/steer",
                "params": {
                    "threadId": "thread-2",
                    "expectedTurnId": "turn-2",
                    "input": [
                        {
                            "type": "text",
                            "text": "[OMITTED]",
                            "text_sha256": "other-hash",
                            "text_length": 5,
                        }
                    ],
                },
            },
        ),
        _connection_row(
            3,
            "connection-a",
            "server_to_client",
            {"id": 9, "result": {"turnId": "turn-1"}},
        ),
    ]

    steers = [
        event for event in normalize_appserver(rows) if event.action_type == "turn_steer"
    ]
    assert len(steers) == 2
    by_thread = {event.thread_id: event for event in steers}
    resolved = by_thread["thread-1"]
    assert resolved.source_event == "turn/steer"
    assert resolved.actor == "user"
    assert resolved.turn_id == "turn-1"
    assert resolved.status is EventStatus.COMPLETED
    assert resolved.payload["response"]["result"]["turnId"] == "turn-1"
    assert (
        resolved.payload["params"]["input"][0]["text_sha256"]
        == "steer-prompt-hash"
    )

    incomplete = by_thread["thread-2"]
    assert incomplete.turn_id == "turn-2"
    assert incomplete.phase is EventPhase.INCOMPLETE
    assert incomplete.status is EventStatus.INCOMPLETE
    assert incomplete.anomalies == ["turn_steer_did_not_resolve"]


def test_item_lifecycle_is_scoped_by_connection_thread_and_turn() -> None:
    def item_row(
        seq: int, connection: str, method: str, thread: str, turn: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return _connection_row(
            seq,
            connection,
            "server_to_client",
            {
                "method": method,
                "params": {"threadId": thread, "turnId": turn, **payload},
            },
        )

    rows = [
        item_row(
            1,
            "connection-a",
            "item/started",
            "thread-a",
            "turn-a",
            {
                "item": {
                    "id": "reused-item",
                    "type": "commandExecution",
                    "status": "inProgress",
                    "command": "echo a",
                }
            },
        ),
        item_row(
            2,
            "connection-b",
            "item/started",
            "thread-b",
            "turn-b",
            {
                "item": {
                    "id": "reused-item",
                    "type": "commandExecution",
                    "status": "inProgress",
                    "command": "echo b",
                }
            },
        ),
        item_row(
            3,
            "connection-a",
            "item/commandExecution/outputDelta",
            "thread-a",
            "turn-a",
            {"itemId": "reused-item", "delta": "A"},
        ),
        item_row(
            4,
            "connection-b",
            "item/commandExecution/outputDelta",
            "thread-b",
            "turn-b",
            {"itemId": "reused-item", "delta": "B"},
        ),
        item_row(
            5,
            "connection-a",
            "item/completed",
            "thread-a",
            "turn-a",
            {
                "item": {
                    "id": "reused-item",
                    "type": "commandExecution",
                    "status": "completed",
                    "command": "echo a",
                    "exitCode": 0,
                }
            },
        ),
        item_row(
            6,
            "connection-b",
            "item/completed",
            "thread-b",
            "turn-b",
            {
                "item": {
                    "id": "reused-item",
                    "type": "commandExecution",
                    "status": "completed",
                    "command": "echo b",
                    "exitCode": 0,
                }
            },
        ),
    ]

    commands = [
        event
        for event in normalize_appserver(rows)
        if event.action_type == "command_execution"
    ]
    assert len(commands) == 2
    assert len({event.event_id for event in commands}) == 2
    by_thread = {event.thread_id: event for event in commands}
    assert by_thread["thread-a"].payload["output"] == "A"
    assert by_thread["thread-b"].payload["output"] == "B"
    assert by_thread["thread-a"].timestamp_start_ns == 1_000_000
    assert by_thread["thread-b"].timestamp_start_ns == 2_000_000
    assert all("completion_without_start" not in event.anomalies for event in commands)


def test_thread_item_types_and_schema_defined_item_updates_are_preserved() -> None:
    assert set(_ITEM_TYPES) == {
        "userMessage",
        "hookPrompt",
        "agentMessage",
        "plan",
        "reasoning",
        "commandExecution",
        "fileChange",
        "mcpToolCall",
        "dynamicToolCall",
        "collabAgentToolCall",
        "collabToolCall",
        "subAgentActivity",
        "webSearch",
        "imageView",
        "sleep",
        "imageGeneration",
        "enteredReviewMode",
        "exitedReviewMode",
        "contextCompaction",
    }

    routing = {"threadId": "thread-1", "turnId": "turn-1"}
    rows = [
        _notification(
            1,
            "turn/started",
            {"threadId": "thread-1", "turn": {"id": "turn-1", "status": "inProgress"}},
        ),
        _notification(
            2,
            "item/started",
            {
                **routing,
                "startedAtMs": 100,
                "item": {"id": "reason-1", "type": "reasoning", "summary": [], "content": []},
            },
        ),
        _notification(
            3,
            "item/reasoning/summaryPartAdded",
            {**routing, "itemId": "reason-1", "summaryIndex": 0},
        ),
        _notification(
            4,
            "item/reasoning/summaryTextDelta",
            {**routing, "itemId": "reason-1", "summaryIndex": 0, "delta": "summary"},
        ),
        _notification(
            5,
            "item/reasoning/textDelta",
            {**routing, "itemId": "reason-1", "contentIndex": 0, "delta": "detail"},
        ),
        _notification(
            6,
            "item/completed",
            {
                **routing,
                "completedAtMs": 104,
                "item": {
                    "id": "reason-1",
                    "type": "reasoning",
                    "summary": ["summary"],
                    "content": ["detail"],
                },
            },
        ),
        _notification(
            7,
            "item/completed",
            {
                **routing,
                "completedAtMs": 105,
                "item": {
                    "id": "collab-1",
                    "type": "collabAgentToolCall",
                    "senderThreadId": "thread-1",
                    "receiverThreadIds": ["thread-child-a", "thread-child-b"],
                    "agentsStates": {},
                    "tool": "spawnAgent",
                    "status": "completed",
                },
            },
        ),
        _notification(
            8,
            "item/started",
            {
                **routing,
                "startedAtMs": 106,
                "item": {
                    "id": "patch-1",
                    "type": "fileChange",
                    "changes": [],
                    "status": "inProgress",
                },
            },
        ),
        _notification(
            9,
            "item/fileChange/patchUpdated",
            {
                **routing,
                "itemId": "patch-1",
                "changes": [{"path": "src/a.py", "kind": {"type": "add"}, "diff": "+x"}],
            },
        ),
    ]

    events = {event.event_id: event for event in normalize_appserver(rows)}
    reasoning = events["item:reason-1"]
    assert reasoning.action_type == "reasoning"
    assert reasoning.payload["startedAtMs"] == 100
    assert reasoning.payload["completedAtMs"] == 104
    assert [update["method"] for update in reasoning.payload["updates"]] == [
        "item/reasoning/summaryPartAdded",
        "item/reasoning/summaryTextDelta",
        "item/reasoning/textDelta",
    ]
    assert reasoning.payload["updates"][2]["contentIndex"] == 0

    collab = events["item:collab-1"]
    assert collab.actor == "thread-1"
    assert collab.operation == "spawnAgent"
    assert collab.targets == ["thread-child-a", "thread-child-b"]

    patch = events["item:patch-1"]
    assert patch.phase is EventPhase.INCOMPLETE
    assert patch.status is EventStatus.INCOMPLETE
    assert patch.payload["updates"][0]["changes"][0]["path"] == "src/a.py"


def test_legacy_collab_tool_call_keeps_current_collaboration_semantics() -> None:
    events = normalize_appserver(
        [
            _notification(
                1,
                "item/completed",
                {
                    "threadId": "thread-1",
                    "turnId": "turn-1",
                    "item": {
                        "id": "legacy-collab",
                        "type": "collabToolCall",
                        "senderThreadId": "thread-1",
                        "receiverThreadIds": ["thread-child"],
                        "tool": "spawnAgent",
                        "status": "completed",
                    },
                },
            )
        ]
    )

    event = events[0]
    assert event.action_type == "collab_agent_tool_call"
    assert event.actor == "thread-1"
    assert event.tool == "collaboration"
    assert event.operation == "spawnAgent"
    assert event.targets == ["thread-child"]


def test_canonical_event_1_0_remains_readable_after_hook_schema_extension() -> None:
    legacy = CanonicalEvent.from_dict(
        {
            "event_id": "legacy-event",
            "seq": 1,
            "source": "app_server",
            "source_event": "item/completed",
            "schema_version": "1.0",
        }
    )

    assert legacy.schema_version == "1.0"
    assert legacy.tool_use_id is None
    assert legacy.related_event_id is None
    assert legacy.correlation_evidence is None
    assert legacy.process_handle is None
    assert legacy.process_id_verified is False
    current = CanonicalEvent(
        event_id="current-event",
        seq=2,
        source=EventSource.HOOK,
        source_event="PreToolUse",
    )
    assert current.as_dict()["schema_version"] == "1.2"


def test_turn_and_hook_terminal_statuses_follow_01441_schema() -> None:
    rows = [
        _notification(
            1,
            "turn/completed",
            {"threadId": "thread-1", "turn": {"id": "turn-interrupted", "items": [], "status": "interrupted"}},
        ),
        _notification(
            2,
            "turn/completed",
            {"threadId": "thread-1", "turn": {"id": "turn-bad", "items": [], "status": "inProgress"}},
        ),
        _notification(
            3,
            "hook/started",
            {
                "threadId": "thread-1",
                "turnId": "turn-interrupted",
                "run": {"id": "hook-blocked", "eventName": "permissionRequest", "status": "running"},
            },
        ),
        _notification(
            4,
            "hook/completed",
            {
                "threadId": "thread-1",
                "turnId": "turn-interrupted",
                "run": {"id": "hook-blocked", "eventName": "permissionRequest", "status": "blocked"},
            },
        ),
        _notification(
            5,
            "hook/started",
            {
                "threadId": "thread-1",
                "turnId": None,
                "run": {"id": "hook-dangling", "eventName": "sessionStart", "status": "running"},
            },
        ),
    ]

    events = normalize_appserver(rows)
    interrupted = next(
        event for event in events if event.turn_id == "turn-interrupted" and event.action_type == "turn"
    )
    assert interrupted.status is EventStatus.INTERRUPTED
    assert interrupted.phase is EventPhase.INTERRUPTED
    assert "turn_completion_without_start" in interrupted.anomalies

    nonterminal = next(event for event in events if event.turn_id == "turn-bad")
    assert nonterminal.status is EventStatus.INCOMPLETE
    assert nonterminal.phase is EventPhase.INCOMPLETE
    assert "turn_completed_with_nonterminal_status" in nonterminal.anomalies

    blocked = next(event for event in events if event.hook_run_id == "hook-blocked")
    assert blocked.status is EventStatus.BLOCKED
    assert blocked.phase is EventPhase.COMPLETED
    dangling = next(event for event in events if event.hook_run_id == "hook-dangling")
    assert dangling.status is EventStatus.INCOMPLETE
    assert dangling.phase is EventPhase.INCOMPLETE
    assert dangling.anomalies == ["hook_did_not_complete"]


def test_server_requests_merge_client_responses_and_leave_only_dangling_incomplete() -> None:
    routing = {"threadId": "thread-1", "turnId": "turn-1"}
    rows = [
        _row(
            1,
            "server_to_client",
            {
                "id": "same-id",
                "method": "item/commandExecution/requestApproval",
                "params": {**routing, "itemId": "command-1", "startedAtMs": 1},
            },
        ),
        _row(
            2,
            "server_to_client",
            {
                "id": 1,
                "method": "item/tool/call",
                "params": {**routing, "callId": "call-1", "tool": "custom", "arguments": {}},
            },
        ),
        _row(
            3,
            "client_to_server",
            {"id": "same-id", "result": {"decision": "decline"}},
        ),
        _row(
            4,
            "client_to_server",
            {"id": 1, "result": {"success": False, "contentItems": []}},
        ),
        _row(
            5,
            "server_to_client",
            {
                "id": "resolved-id",
                "method": "item/tool/requestUserInput",
                "params": {**routing, "itemId": "question-1", "questions": []},
            },
        ),
        _notification(
            6,
            "serverRequest/resolved",
            {"threadId": "thread-1", "requestId": "resolved-id"},
        ),
        _row(
            7,
            "server_to_client",
            {
                "id": "dangling-id",
                "method": "attestation/generate",
                "params": {"nonce": "n"},
            },
        ),
    ]

    requests = [
        event
        for event in normalize_appserver(rows)
        if event.action_type in {"approval_request", "server_request"}
    ]
    assert len(requests) == 4
    assert not any(event.status is EventStatus.RUNNING for event in requests)

    approval = next(event for event in requests if event.action_type == "approval_request")
    assert approval.status is EventStatus.DECLINED
    assert approval.phase is EventPhase.INTERRUPTED
    assert approval.approval == "decline"
    assert approval.item_id == "command-1"
    assert approval.parent_event_id == "turn:turn-1"
    assert approval.timestamp_start_ns == 1_000_000
    assert approval.timestamp_end_ns == 3_000_000
    assert approval.payload["response"]["result"]["decision"] == "decline"

    dynamic = next(event for event in requests if event.item_id == "call-1")
    assert dynamic.status is EventStatus.FAILED
    assert dynamic.phase is EventPhase.FAILED

    resolved = next(event for event in requests if event.item_id == "question-1")
    assert resolved.status is EventStatus.COMPLETED
    assert resolved.phase is EventPhase.COMPLETED
    assert resolved.anomalies == ["resolved_without_captured_response"]

    dangling = next(event for event in requests if event.source_event == "attestation/generate")
    assert dangling.status is EventStatus.INCOMPLETE
    assert dangling.phase is EventPhase.INCOMPLETE
    assert dangling.anomalies == ["server_request_did_not_resolve"]


def test_reused_server_request_ids_are_scoped_to_their_connection() -> None:
    method = "item/commandExecution/requestApproval"
    rows = [
        _connection_row(
            1,
            "connection-a",
            "server_to_client",
            {
                "id": "request-1",
                "method": method,
                "params": {
                    "threadId": "thread-a",
                    "turnId": "turn-a",
                    "itemId": "command-a",
                },
            },
        ),
        _connection_row(
            2,
            "connection-b",
            "server_to_client",
            {
                "id": "request-1",
                "method": method,
                "params": {
                    "threadId": "thread-b",
                    "turnId": "turn-b",
                    "itemId": "command-b",
                },
            },
        ),
        _connection_row(
            3,
            "connection-b",
            "server_to_client",
            {
                "method": "serverRequest/resolved",
                "params": {"requestId": "request-1", "threadId": "thread-b"},
            },
        ),
        _connection_row(
            4,
            "connection-a",
            "client_to_server",
            {"id": "request-1", "result": {"decision": "decline"}},
        ),
    ]

    requests = [
        event
        for event in normalize_appserver(rows)
        if event.action_type == "approval_request"
    ]
    assert len(requests) == 2
    by_item = {event.item_id: event for event in requests}
    assert by_item["command-a"].thread_id == "thread-a"
    assert by_item["command-a"].approval == "decline"
    assert by_item["command-a"].status is EventStatus.DECLINED
    assert by_item["command-b"].thread_id == "thread-b"
    assert by_item["command-b"].approval is None
    assert by_item["command-b"].status is EventStatus.COMPLETED
    assert by_item["command-b"].anomalies == ["resolved_without_captured_response"]
    assert all("duplicate_server_request_id" not in event.anomalies for event in requests)


def test_thread_token_usage_notification_becomes_a_canonical_metric_event() -> None:
    rows = [
        _notification(
            1,
            "turn/started",
            {
                "threadId": "thread-1",
                "turn": {"id": "turn-1", "status": "inProgress"},
            },
        ),
        _notification(
            2,
            "thread/tokenUsage/updated",
            {
                "threadId": "thread-1",
                "turnId": "turn-1",
                "tokenUsage": {
                    "last": {
                        "cachedInputTokens": 10,
                        "inputTokens": 20,
                        "outputTokens": 5,
                        "reasoningOutputTokens": 2,
                        "totalTokens": 25,
                    },
                    "total": {
                        "cachedInputTokens": 100,
                        "inputTokens": 200,
                        "outputTokens": 50,
                        "reasoningOutputTokens": 20,
                        "totalTokens": 250,
                    },
                    "modelContextWindow": 200_000,
                },
            },
        ),
    ]

    usage = next(
        event
        for event in normalize_appserver(rows)
        if event.action_type == "token_usage"
    )
    assert usage.source_event == "thread/tokenUsage/updated"
    assert usage.thread_id == "thread-1"
    assert usage.turn_id == "turn-1"
    assert usage.parent_event_id == "turn:turn-1"
    assert usage.status is EventStatus.COMPLETED
    assert usage.payload["token_usage"] == {
        "last": {
            "cached_input_tokens": 10,
            "input_tokens": 20,
            "output_tokens": 5,
            "reasoning_output_tokens": 2,
            "total_tokens": 25,
        },
        "total": {
            "cached_input_tokens": 100,
            "input_tokens": 200,
            "output_tokens": 50,
            "reasoning_output_tokens": 20,
            "total_tokens": 250,
        },
        "model_context_window": 200_000,
    }
