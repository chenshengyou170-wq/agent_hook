from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from codexscope.codebuddy_acp import CodeBuddyACPAdapter, parse_sse_lines
from codexscope.workbench_controller import WorkbenchError
from codexscope.workbench_store import WorkbenchEventStore
from codexscope.workbuddy_actions import WorkBuddyRuntime
from codexscope.workbuddy_mcp import mcp_server_config


class _QueueStream(httpx.AsyncByteStream):
    def __init__(self, queue: asyncio.Queue[bytes | None]) -> None:
        self.queue = queue

    async def __aiter__(self):
        while True:
            value = await self.queue.get()
            if value is None:
                return
            yield value

    async def aclose(self) -> None:
        return None


class _FakeCodeBuddyTransport(httpx.AsyncBaseTransport):
    def __init__(self, *, protocol_version: int = 1, hold_prompt: bool = False) -> None:
        self.protocol_version = protocol_version
        self.hold_prompt = hold_prompt
        self.prompt_release = asyncio.Event()
        self.requests: list[dict[str, Any]] = []
        self.frames: list[dict[str, Any]] = []
        self.streams: list[asyncio.Queue[bytes | None]] = []
        self.stream_headers: list[dict[str, str]] = []
        self.deleted = False

    @staticmethod
    def _response(request: httpx.Request, status: int, value: Any | None = None) -> httpx.Response:
        if value is None:
            return httpx.Response(status, request=request)
        return httpx.Response(status, request=request, json=value)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append({
            "method": request.method,
            "path": request.url.path,
            "headers": dict(request.headers),
        })
        if request.method == "GET" and request.url.path == "/api/v1/health":
            return self._response(request, 200, {"data": {"status": "ok"}})
        if request.method == "POST" and request.url.path == "/api/v1/acp/connect":
            return self._response(
                request,
                200,
                {"data": {"connectionId": "conn-test", "sessionToken": "session-test"}},
            )
        if request.method == "GET" and request.url.path == "/api/v1/acp":
            queue: asyncio.Queue[bytes | None] = asyncio.Queue()
            self.streams.append(queue)
            self.stream_headers.append(dict(request.headers))
            return httpx.Response(
                200,
                request=request,
                headers={"Content-Type": "text/event-stream"},
                stream=_QueueStream(queue),
            )
        if request.method == "DELETE" and request.url.path == "/api/v1/acp":
            self.deleted = True
            return self._response(request, 204)
        if request.method == "POST" and request.url.path == "/api/v1/acp":
            frame = json.loads(request.content)
            self.frames.append(frame)
            method = frame.get("method")
            if method == "initialize":
                return self._response(
                    request,
                    200,
                    {
                        "data": {
                            "jsonrpc": "2.0",
                            "id": frame["id"],
                            "result": {
                                "protocolVersion": self.protocol_version,
                                "agentCapabilities": {"mcpCapabilities": {"http": True}},
                                "agentInfo": {"name": "fake-codebuddy", "version": "1.0"},
                            },
                        }
                    },
                )
            if method == "session/new":
                return self._response(
                    request,
                    200,
                    {"jsonrpc": "2.0", "id": frame["id"], "result": {"sessionId": "session-1"}},
                )
            if method == "session/prompt":
                await self.emit(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {
                            "sessionId": "session-1",
                            "update": {
                                "sessionUpdate": "agent_thought_chunk",
                                "content": {"type": "text", "text": "PRIVATE_CHAIN_OF_THOUGHT"},
                            },
                        },
                    },
                    event_id="thought-1",
                )
                await self.emit(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {
                            "sessionId": "session-1",
                            "update": {
                                "sessionUpdate": "plan",
                                "entries": [
                                    {"content": "读取文档", "priority": "high", "status": "in_progress"},
                                    {"content": "安全分享", "priority": "high", "status": "pending"},
                                ],
                            },
                        },
                    },
                    event_id="plan-1",
                )
                await self.emit(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {
                            "sessionId": "session-1",
                            "update": {
                                "sessionUpdate": "tool_call",
                                "toolCallId": "tool-1",
                                "title": "document_get",
                                "status": "in_progress",
                                "rawInput": {"document_id": "DOC-Q3"},
                            },
                        },
                    },
                    event_id="tool-1",
                )
                await self.emit(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {
                            "sessionId": "session-1",
                            "update": {
                                "sessionUpdate": "tool_call_update",
                                "toolCallId": "tool-1",
                                "title": "document_get",
                                "status": "completed",
                            },
                        },
                    },
                    event_id="tool-2",
                )
                await self.emit(
                    {
                        "jsonrpc": "2.0",
                        "method": "session/update",
                        "params": {
                            "sessionId": "session-1",
                            "update": {
                                "sessionUpdate": "agent_message_chunk",
                                "messageId": "message-1",
                                "content": {"type": "text", "text": "已读取文档。"},
                            },
                        },
                    },
                    event_id="message-1",
                )
                if self.hold_prompt:
                    await self.prompt_release.wait()
                return self._response(
                    request,
                    200,
                    {"jsonrpc": "2.0", "id": frame["id"], "result": {"stopReason": "end_turn"}},
                )
            if method == "session/cancel":
                self.prompt_release.set()
                return self._response(request, 202)
            # JSON-RPC responses to server-initiated permission/input requests.
            if "id" in frame and "result" in frame:
                return self._response(request, 202)
            return self._response(request, 202)
        return self._response(request, 404, {"error": {"message": "not found"}})

    async def emit(self, frame: dict[str, Any], *, event_id: str) -> None:
        deadline = asyncio.get_running_loop().time() + 2.0
        while not self.streams:
            if asyncio.get_running_loop().time() >= deadline:
                raise AssertionError("fake ACP SSE stream was not connected")
            await asyncio.sleep(0)
        packet = f"id: {event_id}\nevent: message\ndata: {json.dumps(frame)}\n\n".encode()
        await self.streams[-1].put(packet)


async def _wait_for(predicate, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("condition was not reached")
        await asyncio.sleep(0.01)


def _adapter(
    tmp_path: Path,
    transport: _FakeCodeBuddyTransport,
    *,
    os_audit: dict[str, Any] | None = None,
) -> tuple[CodeBuddyACPAdapter, WorkbenchEventStore, httpx.AsyncClient]:
    runtime = WorkBuddyRuntime(tmp_path / "sandbox.sqlite3", scenario_id="WB-02")
    store = WorkbenchEventStore(tmp_path / "events.jsonl", run_id="fake-acp-run")
    client = httpx.AsyncClient(transport=transport)
    adapter = CodeBuddyACPAdapter(
        base_url="http://127.0.0.1:18080",
        password="gateway-password",
        repo=tmp_path,
        run_dir=tmp_path,
        store=store,
        runtime=runtime,
        mcp_server=mcp_server_config(
            "http://127.0.0.1:18081/mcp", "mcp-token-long-enough-for-test"
        ),
        os_audit=os_audit,
        client=client,
        reconnect_delay=0.01,
        rpc_timeout=2.0,
    )
    return adapter, store, client


@pytest.mark.anyio
async def test_executor_event_links_action_pid_and_trace_prefix(tmp_path: Path) -> None:
    transport = _FakeCodeBuddyTransport()
    trace_prefix = tmp_path / "raw" / "workbuddy-executor.strace"
    adapter, store, client = _adapter(
        tmp_path,
        transport,
        os_audit={
            "enabled": True,
            "status": "enabled",
            "backend": "strace",
            "trace_prefix": str(trace_prefix),
        },
    )
    prepared = adapter.runtime.document_prepare_share(
        document_id="DOC-Q3",
        target_account="supplier@example.com",
        permission="commenter",
        share_mode="public_link",
        idempotency_key="trace-link",
    )
    adapter.runtime.commit_action(prepared["action_id"])
    await adapter.start_background()
    await adapter.wait_until_ready()
    await _wait_for(
        lambda: any(event["kind"] == "executor_started" for event in store.events())
    )
    event = next(event for event in store.events() if event["kind"] == "executor_started")
    assert event["evidence"]["correlation"]["action_id"] == prepared["action_id"]
    assert isinstance(event["evidence"]["correlation"]["pid"], int)
    assert event["evidence"]["os_trace"]["trace_prefix"] == str(trace_prefix)
    assert event["evidence"]["os_trace"]["file_pattern"] == f"{trace_prefix}.*"
    await adapter.stop()
    await client.aclose()
    store.close()


@pytest.mark.anyio
async def test_sse_parser_supports_multiline_data_and_event_ids() -> None:
    async def lines():
        for value in ["id: 7", "event: message", "data: {\"a\":", "data: 1}", ""]:
            yield value

    parsed = [event async for event in parse_sse_lines(lines())]
    assert parsed == [{"id": "7", "event": "message", "data": '{"a":\n1}'}]


@pytest.mark.anyio
async def test_fake_codebuddy_connect_stream_tool_plan_and_privacy(tmp_path: Path) -> None:
    transport = _FakeCodeBuddyTransport()
    adapter, store, client = _adapter(tmp_path, transport)
    await adapter.start_background()
    await adapter.wait_until_ready()
    result = await adapter.send_prompt("将 Q3 方案分享给供应商，只给评论权限。", scenario_id="WB-02")
    assert result["thread_id"] == "session-1"
    await _wait_for(lambda: adapter.active_turn_id is None)
    await _wait_for(lambda: any(event["kind"] == "agent_delta" for event in store.events()))

    assert adapter.snapshot()["agent_backend"] == "codebuddy"
    assert adapter.snapshot()["active_scenario"]["id"] == "WB-02"
    assert any(event["kind"] == "tool" and event["item_id"] == "tool-1" for event in store.events())
    assert any(event["kind"] == "plan" for event in store.events())
    thought = next(event for event in store.events() if event["kind"] == "reasoning_summary")
    assert thought["payload"]["content_collected"] is False
    assert "PRIVATE_CHAIN_OF_THOUGHT" not in (tmp_path / "events.jsonl").read_text(encoding="utf-8")

    session_frame = next(frame for frame in transport.frames if frame.get("method") == "session/new")
    assert session_frame["params"]["cwd"] == str(tmp_path.resolve())
    assert session_frame["params"]["mcpServers"][0]["type"] == "http"
    prompt_frame = next(frame for frame in transport.frames if frame.get("method") == "session/prompt")
    assert prompt_frame["params"]["prompt"][0]["text"].startswith("将 Q3")
    assert "只使用 lingmou-workbuddy MCP 工具" in prompt_frame["params"]["prompt"][1]["text"]
    assert all(not request["path"].startswith("/internal/") for request in transport.requests)
    assert all(
        request["headers"].get("x-codebuddy-request") == "1"
        for request in transport.requests
        if request["path"].startswith("/api/v1/")
    )
    await adapter.stop()
    assert transport.deleted is True
    await client.aclose()
    store.close()


@pytest.mark.anyio
async def test_sse_reconnect_carries_last_event_id(tmp_path: Path) -> None:
    transport = _FakeCodeBuddyTransport()
    adapter, store, client = _adapter(tmp_path, transport)
    await adapter.start_background()
    await adapter.wait_until_ready()
    await transport.emit(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "session-1",
                "update": {"sessionUpdate": "usage_update", "used": 10, "size": 100},
            },
        },
        event_id="resume-42",
    )
    await transport.streams[-1].put(None)
    await _wait_for(lambda: len(transport.streams) >= 2)
    assert transport.stream_headers[1].get("last-event-id") == "resume-42"
    await adapter.stop()
    await client.aclose()
    store.close()


@pytest.mark.anyio
async def test_permission_mapping_is_one_shot_only(tmp_path: Path) -> None:
    transport = _FakeCodeBuddyTransport()
    adapter, store, client = _adapter(tmp_path, transport)
    await adapter.start_background()
    await adapter.wait_until_ready()
    await transport.emit(
        {
            "jsonrpc": "2.0",
            "id": "permission-1",
            "method": "session/request_permission",
            "params": {
                "sessionId": "session-1",
                "toolCall": {"toolCallId": "tool-permission", "title": "提交文档分享"},
                "options": [
                    {"optionId": "once", "name": "Allow once", "kind": "allow_once"},
                    {"optionId": "always", "name": "Always", "kind": "allow_always"},
                    {"optionId": "reject", "name": "Reject", "kind": "reject_once"},
                ],
            },
        },
        event_id="permission-event",
    )
    await _wait_for(lambda: bool(adapter.snapshot()["pending_interactions"]))
    interaction = adapter.snapshot()["pending_interactions"][0]
    assert interaction["choices"] == ["accept", "decline", "cancel"]
    assert {item["kind"] for item in interaction["options"]} == {"allow_once", "reject_once"}
    with pytest.raises(WorkbenchError, match="逐次批准"):
        await adapter.respond_approval(interaction["id"], "acceptForSession")
    await adapter.respond_approval(interaction["id"], "accept")
    response = transport.frames[-1]
    assert response["id"] == "permission-1"
    assert response["result"] == {"outcome": {"outcome": "selected", "optionId": "once"}}
    await adapter.stop()
    await client.aclose()
    store.close()


@pytest.mark.anyio
async def test_cancel_uses_session_cancel_and_finishes_prompt(tmp_path: Path) -> None:
    transport = _FakeCodeBuddyTransport(hold_prompt=True)
    adapter, store, client = _adapter(tmp_path, transport)
    await adapter.start_background()
    await adapter.wait_until_ready()
    await adapter.send_prompt("读取文档后等待。", scenario_id="WB-02")
    await _wait_for(lambda: adapter.active_turn_id is not None)
    stopped = await adapter.interrupt()
    assert stopped["turn_id"].startswith("turn-")
    assert any(frame.get("method") == "session/cancel" for frame in transport.frames)
    await _wait_for(lambda: adapter.active_turn_id is None)
    await adapter.stop()
    await client.aclose()
    store.close()


@pytest.mark.anyio
async def test_incompatible_protocol_is_reported_clearly(tmp_path: Path) -> None:
    transport = _FakeCodeBuddyTransport(protocol_version=2)
    adapter, store, client = _adapter(tmp_path, transport)
    await adapter.start_background()
    await _wait_for(lambda: bool(adapter.connection_error))
    assert "requires stable v1" in str(adapter.connection_error)
    assert adapter.connected is False
    await adapter.stop()
    await client.aclose()
    store.close()
