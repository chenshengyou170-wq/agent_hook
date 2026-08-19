from __future__ import annotations

import asyncio
import json
import os
import signal
import stat
import textwrap
from pathlib import Path
from typing import Any

import pytest

from codexscope.appserver import (
    AppServerClient,
    AppServerError,
    JsonlRecorder,
)


FAKE_SERVER = r"""
#!/usr/bin/env python3
import json
import os
import signal
import sys
import time


def send(message):
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


mode = os.environ.get("FAKE_APP_SERVER_MODE", "rpc")

if mode == "invalid":
    sys.stdout.write("not-json\n")
    sys.stdout.flush()
    time.sleep(0.02)
    raise SystemExit(0)

if mode == "ignore_close":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    for _line in sys.stdin:
        pass
    while True:
        time.sleep(1)

for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if "id" not in message:
        continue
    request_id = message["id"]

    if method == "echo":
        if os.environ.get("FAKE_STDERR"):
            sys.stderr.write("diagnostic from fake app-server\n")
            sys.stderr.flush()
        send({
            "id": request_id,
            "result": {
                "params": message.get("params"),
                "env": os.environ.get("CODEXSCOPE_FAKE_VALUE"),
            },
        })
    elif method == "server_request":
        send({
            "id": "server-request-1",
            "method": "client/answer",
            "params": {"question": 42},
        })
        response = json.loads(sys.stdin.readline())
        send({"id": request_id, "result": {"response": response}})
    elif method == "unknown_server_request":
        send({
            "id": "server-request-unknown",
            "method": "client/missing",
            "params": {},
        })
        response = json.loads(sys.stdin.readline())
        send({"id": request_id, "result": {"response": response}})
    elif method == "hang":
        pass
    elif method == "die":
        raise SystemExit(7)
    else:
        send({"id": request_id, "error": {"code": 123, "message": "bad method"}})
"""


def _fake_server(tmp_path: Path) -> Path:
    path = tmp_path / "fake-codex"
    path.write_text(textwrap.dedent(FAKE_SERVER).lstrip(), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _read_rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_round_trip_records_complete_envelopes_and_consumes_callbacks(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        raw = tmp_path / "raw.jsonl"
        callback_rows: list[dict[str, Any]] = []
        callback_seen = asyncio.Event()

        async def on_message(envelope: dict[str, Any]) -> None:
            callback_rows.append(envelope)
            callback_seen.set()

        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(raw),
            on_message,
            env={
                "FAKE_APP_SERVER_MODE": "rpc",
                "CODEXSCOPE_FAKE_VALUE": "inherited-and-overridden",
            },
            callback_queue_size=2,
        )
        await client.start()
        try:
            result = await client.request("echo", {"value": 3}, timeout=1)
            assert result == {
                "params": {"value": 3},
                "env": "inherited-and-overridden",
            }
            await asyncio.wait_for(callback_seen.wait(), timeout=1)
            await asyncio.wait_for(client.events.join(), timeout=1)
            assert client.events.maxsize == 2
            assert client.events.qsize() == 0
        finally:
            await client.close()

        rows = _read_rows(raw)
        assert [row["seq"] for row in rows] == list(range(1, len(rows) + 1))
        assert {row["direction"] for row in rows} == {
            "client_to_server",
            "server_to_client",
        }
        for row in rows:
            assert isinstance(row["wall_time"], float)
            assert isinstance(row["wall_time_ns"], int)
            assert isinstance(row["mono_ns"], int)
            assert isinstance(row["message"], dict)
        assert callback_rows[-1]["message"]["result"] == result

    asyncio.run(exercise())


def test_recorder_transform_changes_only_persisted_message(tmp_path: Path) -> None:
    async def exercise() -> None:
        raw = tmp_path / "raw.jsonl"
        callbacks: list[dict[str, Any]] = []

        def redact(message: dict[str, Any]) -> dict[str, Any]:
            # Deliberately mutate the transform input: the live Envelope and
            # callback must still retain the unmodified protocol message.
            if "params" in message:
                message["params"] = "[REDACTED]"
            return message

        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(raw, transform=redact),
            callbacks.append,
            env={"FAKE_APP_SERVER_MODE": "rpc"},
        )
        await client.start()
        try:
            result = await client.request("echo", {"secret": "visible-to-protocol"})
            assert result["params"] == {"secret": "visible-to-protocol"}
            await asyncio.wait_for(client.events.join(), timeout=1)
        finally:
            await client.close()

        assert callbacks[0]["message"]["result"]["params"] == {
            "secret": "visible-to-protocol"
        }
        rows = _read_rows(raw)
        sent = next(row for row in rows if row["direction"] == "client_to_server")
        assert sent["message"]["params"] == "[REDACTED]"

    asyncio.run(exercise())


def test_optional_stderr_log_is_private_and_captured(tmp_path: Path) -> None:
    async def exercise() -> None:
        stderr_path = tmp_path / "raw" / "appserver.stderr.log"
        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(tmp_path / "raw.jsonl"),
            env={"FAKE_APP_SERVER_MODE": "rpc", "FAKE_STDERR": "1"},
            stderr_path=stderr_path,
        )
        await client.start()
        try:
            await client.request("echo", {}, timeout=1)
        finally:
            await client.close()

        assert stderr_path.read_text(encoding="utf-8") == "diagnostic from fake app-server\n"
        assert stat.S_IMODE(stderr_path.stat().st_mode) == 0o600

    asyncio.run(exercise())


def test_dispatches_string_id_server_request_and_replies_to_unknown_method(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(tmp_path / "raw.jsonl"),
            env={"FAKE_APP_SERVER_MODE": "rpc"},
        )

        async def answer(params: dict[str, Any]) -> dict[str, Any]:
            await asyncio.sleep(0)
            return {"answer": params["question"]}

        client.register_request_handler("client/answer", answer)
        await client.start()
        try:
            handled = await client.request("server_request", {}, timeout=1)
            assert handled["response"] == {
                "id": "server-request-1",
                "result": {"answer": 42},
            }

            unknown = await client.request("unknown_server_request", {}, timeout=1)
            response = unknown["response"]
            assert response["id"] == "server-request-unknown"
            assert response["error"]["code"] == -32601
            assert "client/missing" in response["error"]["message"]
        finally:
            await client.close()

    asyncio.run(exercise())


def test_request_timeout_removes_pending_entry_and_transport_stays_usable(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(tmp_path / "raw.jsonl"),
            env={"FAKE_APP_SERVER_MODE": "rpc"},
        )
        await client.start()
        try:
            with pytest.raises(asyncio.TimeoutError):
                await client.request("hang", {}, timeout=0.03)
            assert client._pending == {}
            result = await client.request("echo", {"after": "timeout"}, timeout=1)
            assert result["params"] == {"after": "timeout"}
        finally:
            await client.close()

    asyncio.run(exercise())


def test_reader_failure_reaches_pending_request_and_failure_waiter(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(tmp_path / "raw.jsonl"),
            env={"FAKE_APP_SERVER_MODE": "rpc"},
        )
        await client.start()
        try:
            with pytest.raises(AppServerError, match="stdout closed unexpectedly"):
                await asyncio.wait_for(client.request("die", {}, timeout=2), timeout=1)
            with pytest.raises(AppServerError, match="stdout closed unexpectedly"):
                await client.wait_reader_failure()
            assert client._pending == {}
        finally:
            await client.close()

    asyncio.run(exercise())


def test_callback_failure_is_fatal(tmp_path: Path) -> None:
    async def exercise() -> None:
        async def broken_callback(_envelope: dict[str, Any]) -> None:
            raise ValueError("callback exploded")

        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(tmp_path / "raw.jsonl"),
            broken_callback,
            env={"FAKE_APP_SERVER_MODE": "rpc"},
        )
        await client.start()
        try:
            # The JSON-RPC response may win the race with the callback, but the
            # explicitly exposed failure waiter must always report the callback.
            await client.request("echo", {}, timeout=1)
            with pytest.raises(AppServerError, match="callback exploded"):
                await asyncio.wait_for(client.wait_reader_failure(), timeout=1)
            with pytest.raises(AppServerError, match="callback exploded"):
                await client.notify("after/failure", {})
        finally:
            await client.close()

    asyncio.run(exercise())


@pytest.mark.skipif(os.name != "posix", reason="signal escalation is POSIX-specific")
def test_close_escalates_from_terminate_to_kill(tmp_path: Path) -> None:
    async def exercise() -> None:
        client = AppServerClient(
            os.fspath(_fake_server(tmp_path)),
            JsonlRecorder(tmp_path / "raw.jsonl"),
            env={"FAKE_APP_SERVER_MODE": "ignore_close"},
            shutdown_timeout=0.03,
            terminate_timeout=0.03,
            kill_timeout=1,
        )
        await client.start()
        await client.close()
        assert client.proc is not None
        assert client.proc.returncode == -signal.SIGKILL

    asyncio.run(exercise())
