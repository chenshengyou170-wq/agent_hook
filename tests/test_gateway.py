from __future__ import annotations

import asyncio
import os
import stat
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.client import unix_connect
from websockets.asyncio.server import Server, unix_serve
from websockets.exceptions import ConnectionClosed

from codexscope.gateway import GatewayError, UnixSocketGateway


async def _echo_backend(path: Path, received: list[str] | None = None) -> Server:
    async def echo(websocket: Any) -> None:
        async for frame in websocket:
            assert isinstance(frame, str)
            if received is not None:
                received.append(frame)
            await websocket.send(frame)

    return await unix_serve(echo, path=os.fspath(path), max_size=None)


async def _close_backend(server: Server, path: Path) -> None:
    server.close()
    await server.wait_closed()
    try:
        path.unlink()
    except FileNotFoundError:
        pass


async def _eventually(predicate: Any, timeout: float = 1.0) -> None:
    async def wait() -> None:
        while not predicate():
            await asyncio.sleep(0)

    await asyncio.wait_for(wait(), timeout=timeout)


def test_round_trip_is_raw_and_callbacks_only_observe_json_objects(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        backend_received: list[str] = []
        messages: list[dict[str, Any]] = []
        lifecycle: list[dict[str, Any]] = []
        two_messages = asyncio.Event()
        disconnected = asyncio.Event()

        async def on_message(envelope: dict[str, Any]) -> None:
            await asyncio.sleep(0)
            messages.append(envelope)
            if len(messages) == 2:
                two_messages.set()

        async def on_connect(event: dict[str, Any]) -> None:
            await asyncio.sleep(0)
            lifecycle.append(event)

        def on_disconnect(event: dict[str, Any]) -> None:
            lifecycle.append(event)
            disconnected.set()

        backend = await _echo_backend(backend_path, backend_received)
        gateway = UnixSocketGateway(
            frontend_path,
            backend_path,
            on_message=on_message,
            on_connect=on_connect,
            on_disconnect=on_disconnect,
        )
        assert not gateway.ready.is_set()
        await gateway.start()
        assert gateway.ready.is_set()
        assert gateway.endpoint == f"unix://{frontend_path}"
        assert stat.S_IMODE(frontend_path.stat().st_mode) == 0o600

        client = await unix_connect(path=os.fspath(frontend_path), max_size=None)
        raw_object = '{ "method": "echo", "id": 7, "params": {"x": 1} }'
        await client.send(raw_object)
        assert await client.recv() == raw_object

        # These frames remain transparent to the peers, but aren't valid
        # JSON-RPC object candidates and therefore aren't observer events.
        await client.send("not-json")
        assert await client.recv() == "not-json"
        await client.send("[1, 2, 3]")
        assert await client.recv() == "[1, 2, 3]"

        await asyncio.wait_for(two_messages.wait(), timeout=1)
        assert backend_received == [raw_object, "not-json", "[1, 2, 3]"]
        assert [row["direction"] for row in messages] == [
            "client_to_server",
            "server_to_client",
        ]
        assert [row["seq"] for row in messages] == [1, 2]
        assert messages[0]["message"] == {
            "method": "echo",
            "id": 7,
            "params": {"x": 1},
        }
        assert messages[0]["connection_id"] == messages[1]["connection_id"]

        # Ping/pong control frames are handled by the WebSocket endpoints and
        # don't stall either JSON-RPC forwarding direction.
        pong = await client.ping(b"codexscope-test")
        await asyncio.wait_for(pong, timeout=1)

        await client.close()
        await asyncio.wait_for(disconnected.wait(), timeout=1)
        await _eventually(lambda: gateway.active_connection_id is None)
        assert [event["event"] for event in lifecycle] == [
            "connected",
            "disconnected",
        ]
        assert lifecycle[0]["connection_id"] == lifecycle[1]["connection_id"]

        await gateway.close()
        await gateway.wait_closed()
        assert not gateway.ready.is_set()
        assert not frontend_path.exists()
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_rejects_second_active_tui_without_interrupting_first(tmp_path: Path) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        connected = asyncio.Event()

        def on_connect(_event: dict[str, Any]) -> None:
            connected.set()

        backend = await _echo_backend(backend_path)
        gateway = UnixSocketGateway(
            frontend_path, backend_path, on_connect=on_connect
        )
        await gateway.start()

        first = await unix_connect(path=os.fspath(frontend_path))
        await asyncio.wait_for(connected.wait(), timeout=1)
        active_id = gateway.active_connection_id
        assert active_id is not None

        second = await unix_connect(path=os.fspath(frontend_path))
        with pytest.raises(ConnectionClosed):
            await second.recv()
        assert second.close_code == 1013
        assert "already connected" in second.close_reason

        message = '{"id":1,"method":"still/alive"}'
        await first.send(message)
        assert await first.recv() == message
        assert gateway.active_connection_id == active_id

        await first.close()
        await _eventually(lambda: gateway.active_connection_id is None)

        # "One active" isn't "one for the gateway lifetime": reconnecting
        # after a clean disconnect is supported and gets a new identity.
        third = await unix_connect(path=os.fspath(frontend_path))
        await _eventually(lambda: gateway.active_connection_id is not None)
        assert gateway.active_connection_id != active_id
        await third.send(message)
        assert await third.recv() == message
        await third.close()

        await gateway.close()
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_binary_frame_is_closed_explicitly_and_gateway_remains_reusable(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        backend = await _echo_backend(backend_path)
        gateway = UnixSocketGateway(frontend_path, backend_path)
        await gateway.start()

        first = await unix_connect(path=os.fspath(frontend_path))
        await first.send(b"not-json-rpc")
        await first.wait_closed()
        assert first.close_code == 1003
        assert "binary WebSocket frame" in first.close_reason
        await _eventually(lambda: gateway.active_connection_id is None)

        second = await unix_connect(path=os.fspath(frontend_path))
        message = '{"id":"second","method":"echo"}'
        await second.send(message)
        assert await second.recv() == message
        await second.close()

        await gateway.close()
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_backend_failure_and_observer_failure_do_not_deadlock_transport(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "missing.sock"
        frontend_path = tmp_path / "public.sock"
        lifecycle: list[dict[str, Any]] = []
        disconnected = asyncio.Event()

        def on_disconnect(event: dict[str, Any]) -> None:
            lifecycle.append(event)
            disconnected.set()

        gateway = UnixSocketGateway(
            frontend_path,
            backend_path,
            on_connect=lifecycle.append,
            on_disconnect=on_disconnect,
            open_timeout=0.1,
            close_timeout=0.1,
            shutdown_timeout=0.2,
        )
        await gateway.start()
        client = await unix_connect(path=os.fspath(frontend_path))
        await asyncio.wait_for(client.wait_closed(), timeout=1)
        assert client.close_code == 1011
        await asyncio.wait_for(disconnected.wait(), timeout=1)
        assert [event["event"] for event in lifecycle] == [
            "connected",
            "disconnected",
        ]
        assert lifecycle[-1]["error"]
        await asyncio.wait_for(gateway.close(), timeout=1)

        # A broken observer is isolated from a healthy interactive transport.
        backend = await _echo_backend(backend_path)
        second_frontend = tmp_path / "second-public.sock"

        def broken_observer(_envelope: dict[str, Any]) -> None:
            raise ValueError("observer exploded")

        second_gateway = UnixSocketGateway(
            second_frontend,
            backend_path,
            on_message=broken_observer,
            callback_barrier=lambda _envelope: True,
        )
        await second_gateway.start()
        healthy_client = await unix_connect(path=os.fspath(second_frontend))
        message = '{"id":9,"method":"echo"}'
        await healthy_client.send(message)
        assert await healthy_client.recv() == message
        await _eventually(lambda: bool(second_gateway.callback_errors))
        assert isinstance(second_gateway.callback_errors[0], ValueError)
        await healthy_client.close()
        await asyncio.wait_for(second_gateway.close(), timeout=1)
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_selected_callback_barrier_finishes_before_frame_is_forwarded(
    tmp_path: Path,
) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        entered = asyncio.Event()
        release = asyncio.Event()

        async def on_message(envelope: dict[str, Any]) -> None:
            if envelope["direction"] == "server_to_client":
                entered.set()
                await release.wait()

        backend = await _echo_backend(backend_path)
        gateway = UnixSocketGateway(
            frontend_path,
            backend_path,
            on_message=on_message,
            callback_barrier=lambda envelope: (
                envelope["direction"] == "server_to_client"
            ),
        )
        await gateway.start()
        client = await unix_connect(path=os.fspath(frontend_path), max_size=None)
        message = '{"id":11,"method":"snapshot/boundary"}'
        await client.send(message)

        receive = asyncio.create_task(client.recv())
        await asyncio.wait_for(entered.wait(), timeout=1)
        await asyncio.sleep(0)
        assert not receive.done()
        release.set()
        assert await asyncio.wait_for(receive, timeout=1) == message

        await client.close()
        await gateway.close()
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_shutdown_timeout_reports_and_drains_queued_callbacks(tmp_path: Path) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        observer_started = asyncio.Event()
        never_finish = asyncio.Event()

        async def slow_observer(_envelope: dict[str, Any]) -> None:
            observer_started.set()
            await never_finish.wait()

        backend = await _echo_backend(backend_path)
        gateway = UnixSocketGateway(
            frontend_path,
            backend_path,
            on_message=slow_observer,
            shutdown_timeout=0.01,
            close_timeout=0.05,
        )
        await gateway.start()
        client = await unix_connect(path=os.fspath(frontend_path), max_size=None)
        message = '{"id":12,"method":"slow/observer"}'
        await client.send(message)
        assert await client.recv() == message
        await asyncio.wait_for(observer_started.wait(), timeout=1)
        await client.close()

        await asyncio.wait_for(gateway.close(), timeout=1)
        assert any(
            isinstance(error, GatewayError)
            and "did not drain" in str(error)
            for error in gateway.callback_errors
        )
        assert not frontend_path.exists()
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_lifecycle_validation_and_context_manager_cleanup(tmp_path: Path) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        backend = await _echo_backend(backend_path)

        with pytest.raises(ValueError, match="absolute"):
            UnixSocketGateway(Path("relative.sock"), backend_path)
        with pytest.raises(ValueError, match="different"):
            UnixSocketGateway(frontend_path, frontend_path)

        not_started = UnixSocketGateway(frontend_path, backend_path)
        with pytest.raises(GatewayError, match="not been started"):
            await not_started.wait_closed()
        await not_started.close()
        await not_started.close()
        with pytest.raises(GatewayError, match="closed"):
            await not_started.start()

        async with UnixSocketGateway(frontend_path, backend_path) as gateway:
            assert gateway.ready.is_set()
            with pytest.raises(GatewayError, match="already been started"):
                await gateway.start()
            waiter = asyncio.create_task(gateway.wait_closed())
            await asyncio.sleep(0)
            assert not waiter.done()

        await asyncio.wait_for(waiter, timeout=1)
        assert not frontend_path.exists()
        await _close_backend(backend, backend_path)

    asyncio.run(exercise())


def test_socket_cleanup_never_removes_an_unowned_path(tmp_path: Path) -> None:
    async def exercise() -> None:
        backend_path = tmp_path / "private.sock"
        frontend_path = tmp_path / "public.sock"
        backend = await _echo_backend(backend_path)

        frontend_path.write_text("pre-existing", encoding="utf-8")
        occupied = UnixSocketGateway(frontend_path, backend_path)
        with pytest.raises(GatewayError, match="already exists"):
            await occupied.start()
        assert frontend_path.read_text(encoding="utf-8") == "pre-existing"
        frontend_path.unlink()

        gateway = UnixSocketGateway(frontend_path, backend_path)
        await gateway.start()
        # Simulate another process replacing the filesystem name after bind.
        # Cleanup compares inode and device identity before unlinking.
        frontend_path.unlink()
        frontend_path.write_text("replacement", encoding="utf-8")
        await gateway.close()
        assert frontend_path.read_text(encoding="utf-8") == "replacement"

        await _close_backend(backend, backend_path)

    asyncio.run(exercise())
