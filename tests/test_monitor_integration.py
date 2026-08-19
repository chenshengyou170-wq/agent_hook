from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import time
from pathlib import Path
from typing import Any, Callable

import pytest
from websockets.asyncio.client import unix_connect

from codexscope.cli import process_run
from codexscope.fswatch import inotify_available, inotify_unavailable_reason
from codexscope.monitor import active_monitor_path, monitor_codex


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _write_fake_codex(path: Path) -> Path:
    """Create an offline app-server whose edits require a TUI approval reply."""

    source = f"""#!{sys.executable}
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from websockets.asyncio.server import unix_serve


def _message(value):
    return json.dumps(value, ensure_ascii=False, separators=(\",\", \":\"))


async def main():
    if sys.argv[1:] == [\"--version\"]:
        print(\"fake-codex 1.0.0\")
        return

    if len(sys.argv) != 4 or sys.argv[1:3] != [\"app-server\", \"--listen\"]:
        raise SystemExit(f\"unsupported fake Codex arguments: {{sys.argv[1:]!r}}\")
    endpoint = sys.argv[3]
    if not endpoint.startswith(\"unix://\"):
        raise SystemExit(f\"expected a Unix endpoint, got {{endpoint!r}}\")

    socket_path = endpoint.removeprefix(\"unix://\")
    repo = Path(os.environ[\"FAKE_CODEX_REPO\"])
    counters = {{\"connections\": 0, \"turns\": 0}}

    async def send(websocket, value):
        await websocket.send(_message(value))

    async def handle(websocket):
        counters[\"connections\"] += 1
        connection_number = counters[\"connections\"]
        thread_id = f\"thread-{{connection_number}}\"
        pending = {{}}

        async for frame in websocket:
            request = json.loads(frame)
            method = request.get(\"method\")
            request_id = request.get(\"id\")

            if method == \"initialize\":
                await send(
                    websocket,
                    {{
                        \"id\": request_id,
                        \"result\": {{
                            \"serverInfo\": {{\"name\": \"fake-codex\", \"version\": \"1.0.0\"}}
                        }},
                    }},
                )
            elif method == \"initialized\":
                continue
            elif method == \"thread/start\":
                await send(
                    websocket,
                    {{
                        \"id\": request_id,
                        \"result\": {{
                            \"thread\": {{\"id\": thread_id, \"status\": \"idle\"}},
                            \"model\": \"fake-model\",
                            \"modelProvider\": \"offline-test\",
                            \"approvalPolicy\": \"on-request\",
                            \"sandbox\": {{\"type\": \"workspaceWrite\"}},
                        }},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"method\": \"thread/started\",
                        \"params\": {{\"thread\": {{\"id\": thread_id, \"status\": \"idle\"}}}},
                    }},
                )
            elif method == \"turn/start\":
                counters[\"turns\"] += 1
                turn_number = counters[\"turns\"]
                turn_id = f\"turn-{{turn_number}}\"
                item_id = f\"file-edit-{{turn_number}}\"
                approval_id = f\"approval-{{turn_number}}\"
                pending[approval_id] = (turn_number, turn_id, item_id)

                await send(
                    websocket,
                    {{
                        \"id\": request_id,
                        \"result\": {{
                            \"turn\": {{\"id\": turn_id, \"status\": \"inProgress\"}}
                        }},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"method\": \"turn/started\",
                        \"params\": {{
                            \"threadId\": thread_id,
                            \"turn\": {{\"id\": turn_id, \"status\": \"inProgress\"}},
                        }},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"method\": \"item/started\",
                        \"params\": {{
                            \"threadId\": thread_id,
                            \"turnId\": turn_id,
                            \"item\": {{
                                \"id\": item_id,
                                \"type\": \"fileChange\",
                                \"status\": \"inProgress\",
                            }},
                        }},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"id\": approval_id,
                        \"method\": \"item/fileChange/requestApproval\",
                        \"params\": {{
                            \"threadId\": thread_id,
                            \"turnId\": turn_id,
                            \"itemId\": item_id,
                            \"reason\": \"The fake server only edits after a real TUI reply\",
                        }},
                    }},
                )
            elif method is None and request_id in pending:
                turn_number, turn_id, item_id = pending.pop(request_id)
                decision = (request.get(\"result\") or {{}}).get(\"decision\")
                if decision != \"accept\":
                    raise RuntimeError(f\"TUI declined fake edit: {{request!r}}\")

                content = \"value = \" + repr(\"approved-\" + \"x\" * turn_number) + \"\\n\"
                (repo / \"module.py\").write_text(content, encoding=\"utf-8\")
                completion_delay = float(
                    os.environ.get(\"FAKE_CODEX_COMPLETION_DELAY\", \"0\")
                )
                if completion_delay:
                    await asyncio.sleep(completion_delay)
                await send(
                    websocket,
                    {{
                        \"method\": \"serverRequest/resolved\",
                        \"params\": {{\"requestId\": request_id}},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"method\": \"item/completed\",
                        \"params\": {{
                            \"threadId\": thread_id,
                            \"turnId\": turn_id,
                            \"item\": {{
                                \"id\": item_id,
                                \"type\": \"fileChange\",
                                \"status\": \"completed\",
                                \"changes\": [
                                    {{\"path\": \"module.py\", \"kind\": \"update\"}}
                                ],
                            }},
                        }},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"method\": \"thread/tokenUsage/updated\",
                        \"params\": {{
                            \"threadId\": thread_id,
                            \"turnId\": turn_id,
                            \"tokenUsage\": {{
                                \"last\": {{
                                    \"cachedInputTokens\": 0,
                                    \"inputTokens\": turn_number,
                                    \"outputTokens\": 1,
                                    \"reasoningOutputTokens\": 0,
                                    \"totalTokens\": turn_number + 1,
                                }},
                                \"total\": {{
                                    \"cachedInputTokens\": 0,
                                    \"inputTokens\": turn_number,
                                    \"outputTokens\": 1,
                                    \"reasoningOutputTokens\": 0,
                                    \"totalTokens\": turn_number + 1,
                                }},
                                \"modelContextWindow\": 1000,
                            }},
                        }},
                    }},
                )
                await send(
                    websocket,
                    {{
                        \"method\": \"turn/completed\",
                        \"params\": {{
                            \"threadId\": thread_id,
                            \"turn\": {{
                                \"id\": turn_id,
                                \"status\": \"completed\",
                                \"durationMs\": 1,
                            }},
                        }},
                    }},
                )

    async with unix_serve(
        handle,
        path=socket_path,
        max_size=None,
        compression=None,
    ):
        await asyncio.Future()


if __name__ == \"__main__\":
    asyncio.run(main())
"""
    path.write_text(source, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


async def _wait_until(
    predicate: Callable[[], bool],
    *,
    timeout: float = 5.0,
    failure: asyncio.Task[Any] | asyncio.subprocess.Process | None = None,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        if isinstance(failure, asyncio.Task) and failure.done():
            await failure
        if isinstance(failure, asyncio.subprocess.Process) and failure.returncode is not None:
            stdout, stderr = await failure.communicate()
            raise AssertionError(
                f"monitor exited before becoming ready: status={failure.returncode}\n"
                f"stdout={stdout.decode(errors='replace')}\n"
                f"stderr={stderr.decode(errors='replace')}"
            )
        await asyncio.sleep(0.01)
    raise AssertionError("timed out waiting for integration-test condition")


async def _fake_tui_session(
    socket_path: Path,
    prompts: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run a deterministic interactive client and answer server approvals."""

    sent: list[dict[str, Any]] = []
    received: list[dict[str, Any]] = []

    async with unix_connect(
        path=os.fspath(socket_path),
        max_size=None,
        compression=None,
    ) as websocket:
        async def send(value: dict[str, Any]) -> None:
            sent.append(value)
            await websocket.send(
                json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            )

        async def receive() -> dict[str, Any]:
            value = json.loads(await websocket.recv())
            assert isinstance(value, dict)
            received.append(value)
            return value

        await send(
            {
                "id": 1,
                "method": "initialize",
                "params": {
                    "clientInfo": {"name": "fake-tui", "version": "1.0.0"}
                },
            }
        )
        initialized = await receive()
        assert initialized["id"] == 1
        assert initialized["result"]["serverInfo"]["name"] == "fake-codex"
        await send({"method": "initialized", "params": {}})

        await send(
            {
                "id": 2,
                "method": "thread/start",
                "params": {
                    "cwd": "/observed/by/fake-tui",
                    "approvalPolicy": "on-request",
                },
            }
        )
        thread_response = await receive()
        assert thread_response["id"] == 2
        thread_started = await receive()
        assert thread_started["method"] == "thread/started"
        thread_id = thread_response["result"]["thread"]["id"]

        for offset, prompt in enumerate(prompts, start=10):
            await send(
                {
                    "id": offset,
                    "method": "turn/start",
                    "params": {
                        "threadId": thread_id,
                        "input": [{"type": "text", "text": prompt}],
                    },
                }
            )
            saw_start_response = False
            saw_turn_started = False
            saw_item_started = False
            saw_approval = False
            while True:
                message = await receive()
                if message.get("id") == offset and "result" in message:
                    saw_start_response = True
                elif message.get("method") == "turn/started":
                    saw_turn_started = True
                elif message.get("method") == "item/started":
                    saw_item_started = True
                elif message.get("method") == "item/fileChange/requestApproval":
                    saw_approval = True
                    await send(
                        {
                            "id": message["id"],
                            "result": {"decision": "accept"},
                        }
                    )
                elif message.get("method") == "turn/completed":
                    assert message["params"]["turn"]["status"] == "completed"
                    break
            assert saw_start_response
            assert saw_turn_started
            assert saw_item_started
            assert saw_approval

    return sent, received


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _manifest_connection_count(path: Path, expected: int) -> bool:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    connections = manifest.get("connections") or []
    return len(connections) >= expected and connections[expected - 1].get("status") == "disconnected"


def test_interactive_monitor_records_multiturn_approvals_and_snapshots(
    monkeypatch: Any,
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "module.py").write_text("value = 'baseline'\n", encoding="utf-8")
    run_dir = tmp_path / "run"
    runtime_dir = tmp_path / "runtime"
    frontend = tmp_path / "public.sock"
    fake_codex = _write_fake_codex(tmp_path / "fake-codex")
    monkeypatch.setenv("XDG_RUNTIME_DIR", os.fspath(runtime_dir))
    monkeypatch.setenv("FAKE_CODEX_REPO", os.fspath(repo))

    async def exercise() -> tuple[
        tuple[list[dict[str, Any]], list[dict[str, Any]]],
        tuple[list[dict[str, Any]], list[dict[str, Any]]],
    ]:
        stop = asyncio.Event()
        monitor = asyncio.create_task(
            monitor_codex(
                repo=repo,
                run_dir=run_dir,
                codex_bin=os.fspath(fake_codex),
                include_sensitive=True,
                capture_schema=False,
                frontend_socket=frontend,
                external_stop=stop,
            )
        )
        await _wait_until(
            lambda: frontend.exists() and active_monitor_path().exists(),
            failure=monitor,
        )

        first = await _fake_tui_session(frontend, ["first prompt", "second prompt"])
        await _wait_until(
            lambda: _manifest_connection_count(run_dir / "manifest.json", 1),
            failure=monitor,
        )
        # The lifecycle callback is queued just before the gateway releases its
        # single-client slot.  Give that tiny handoff a chance to complete.
        await asyncio.sleep(0.02)
        second = await _fake_tui_session(frontend, ["third prompt"])
        await _wait_until(
            lambda: _manifest_connection_count(run_dir / "manifest.json", 2),
            failure=monitor,
        )
        stop.set()
        result = await asyncio.wait_for(monitor, timeout=10)
        assert result == run_dir.resolve()
        return first, second

    first, second = asyncio.run(exercise())

    assert not frontend.exists()
    assert not active_monitor_path().exists()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["capture_mode"] == "interactive_monitor"
    assert manifest["status"] == "completed"
    assert manifest["stop_reason"] == "requested"
    assert manifest["codex_version"] == "fake-codex 1.0.0"
    assert [row["connection_id"] for row in manifest["connections"]] == [
        "connection-1",
        "connection-2",
    ]
    assert all(row["status"] == "disconnected" for row in manifest["connections"])
    assert len(manifest["threads"]) == 2
    assert len(manifest["turns"]) == 3
    assert all(turn["status"] == "completed" for turn in manifest["turns"])
    assert len(manifest["turn_prompt_sha256s"]) == 3
    assert manifest["last_token_usage"]["total"]["totalTokens"] == 4

    raw = _read_jsonl(run_dir / "raw" / "appserver.jsonl")
    assert [row["seq"] for row in raw] == list(range(1, len(raw) + 1))
    assert manifest["message_count"] == len(raw)
    for index, transcript in enumerate((first, second), start=1):
        sent, received = transcript
        connection_rows = [
            row for row in raw if row["connection_id"] == f"connection-{index}"
        ]
        assert [
            row["message"]
            for row in connection_rows
            if row["direction"] == "client_to_server"
        ] == sent
        assert [
            row["message"]
            for row in connection_rows
            if row["direction"] == "server_to_client"
        ] == received

    methods = [row["message"].get("method") for row in raw]
    assert methods.count("initialize") == 2
    assert methods.count("thread/start") == 2
    assert methods.count("turn/start") == 3
    approval_requests = [
        row
        for row in raw
        if row["direction"] == "server_to_client"
        and row["message"].get("method") == "item/fileChange/requestApproval"
    ]
    approval_answers = [
        row
        for row in raw
        if row["direction"] == "client_to_server"
        and row["message"].get("result") == {"decision": "accept"}
    ]
    assert len(approval_requests) == len(approval_answers) == 3
    assert {row["message"]["id"] for row in approval_requests} == {
        row["message"]["id"] for row in approval_answers
    }
    approval_request_seq = {
        row["message"]["id"]: row["seq"] for row in approval_requests
    }
    approval_answer_seq = {
        row["message"]["id"]: row["seq"] for row in approval_answers
    }
    completed_item_seq = {
        row["message"]["params"]["item"]["id"]: row["seq"]
        for row in raw
        if row["message"].get("method") == "item/completed"
    }
    for turn_number in range(1, 4):
        approval_id = f"approval-{turn_number}"
        item_id = f"file-edit-{turn_number}"
        assert (
            approval_request_seq[approval_id]
            < approval_answer_seq[approval_id]
            < completed_item_seq[item_id]
        )
    assert methods.count("item/completed") == 3
    assert methods.count("turn/completed") == 3

    baseline = run_dir / "snapshots" / "baseline" / "module.py"
    assert baseline.read_text(encoding="utf-8") == "value = 'baseline'\n"
    snapshot_rows = [
        row
        for row in _read_jsonl(run_dir / "snapshots" / "index.jsonl")
        if row["path"] == "module.py"
    ]
    assert [row["item_id"] for row in snapshot_rows] == [
        "file-edit-1",
        "file-edit-2",
        "file-edit-3",
    ]
    assert all(row["reported_by_app_server"] for row in snapshot_rows)
    assert all((run_dir / "snapshots" / row["after"]).is_file() for row in snapshot_rows)
    assert [
        (run_dir / "snapshots" / row["after"]).read_text(encoding="utf-8")
        for row in snapshot_rows
    ] == [
        "value = 'approved-x'\n",
        "value = 'approved-xx'\n",
        "value = 'approved-xxx'\n",
    ]
    assert (repo / "module.py").read_text(encoding="utf-8") == "value = 'approved-xxx'\n"


@pytest.mark.skipif(
    not inotify_available(),
    reason=inotify_unavailable_reason() or "inotify unavailable",
)
def test_monitor_file_audit_keeps_background_and_transient_activity(
    monkeypatch: Any,
    tmp_path: Path,
) -> None:
    repo = tmp_path / "audit-repo"
    repo.mkdir()
    (repo / "module.py").write_text("value = 'baseline'\n", encoding="utf-8")
    run_dir = tmp_path / "audit-run"
    frontend = tmp_path / "audit.sock"
    fake_codex = _write_fake_codex(tmp_path / "fake-codex-audit")
    monkeypatch.setenv("XDG_RUNTIME_DIR", os.fspath(tmp_path / "audit-runtime"))
    monkeypatch.setenv("FAKE_CODEX_REPO", os.fspath(repo))
    # The tool writes early, then remains active beyond the filesystem debounce
    # interval. Its item boundary must retain the write attribution.
    monkeypatch.setenv("FAKE_CODEX_COMPLETION_DELAY", "0.45")

    def raw_has(operation: str, path: str) -> bool:
        raw_path = run_dir / "raw" / "filesystem.jsonl"
        try:
            return any(
                row.get("operation") == operation and row.get("path") == path
                for row in _read_jsonl(raw_path)
            )
        except (FileNotFoundError, json.JSONDecodeError):
            return False

    async def exercise() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(
            monitor_codex(
                repo=repo,
                run_dir=run_dir,
                codex_bin=os.fspath(fake_codex),
                capture_schema=False,
                file_audit="inotify",
                frontend_socket=frontend,
                external_stop=stop,
            )
        )
        await _wait_until(
            lambda: frontend.exists() and active_monitor_path().exists(),
            failure=task,
        )
        await _fake_tui_session(frontend, ["one audited edit"])
        await _wait_until(
            lambda: _manifest_connection_count(run_dir / "manifest.json", 1),
            failure=task,
        )

        # These writes happen with no active tool item.  One persists and one
        # disappears before any final workspace scan.
        (repo / "background.py").write_text("answer = 42\n", encoding="utf-8")
        transient = repo / "transient.tmp"
        transient.write_text("short lived\n", encoding="utf-8")
        transient.unlink()
        await _wait_until(
            lambda: raw_has("close_write", "background.py")
            and raw_has("delete", "transient.tmp"),
            failure=task,
        )
        await asyncio.sleep(0.35)
        stop.set()
        await asyncio.wait_for(task, timeout=10)

    asyncio.run(exercise())
    actions = process_run(run_dir)

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert manifest["file_audit"]["enabled"] is True
    assert manifest["file_audit"]["status"] == "completed"
    assert manifest["file_audit"]["collector"]["kernel_overflows"] == 0

    filesystem_rows = _read_jsonl(run_dir / "raw" / "filesystem.jsonl")
    assert any(
        row["operation"] == "close_write" and row["path"] == "module.py"
        for row in filesystem_rows
    )
    assert any(
        row["operation"] == "delete" and row["path"] == "transient.tmp"
        for row in filesystem_rows
    )
    snapshot_rows = _read_jsonl(run_dir / "snapshots" / "index.jsonl")
    tool_snapshot = next(row for row in snapshot_rows if row["path"] == "module.py")
    assert tool_snapshot["item_id"] == "file-edit-1"
    assert tool_snapshot["capture_source"] == "app_server_file_change"
    assert tool_snapshot["capture_started_monotonic_ns"] <= (
        tool_snapshot["capture_ended_monotonic_ns"]
    )
    background_snapshot = next(
        row for row in snapshot_rows if row["path"] == "background.py"
    )
    assert background_snapshot["capture_source"] == "filesystem_event_window"
    assert background_snapshot["item_id"].startswith("filesystem-window-")

    reconciliation = next(
        action
        for action in actions
        if action["action_type"] == "workspace_reconcile"
        and "background.py" in action["affected_files"]
    )
    assert reconciliation["actor"] == "workspace_observer"
    assert reconciliation["anomalies"] == [
        "workspace_change_observed_after_filesystem_event_window"
    ]
    os_event_ids = {
        action["event_id"]
        for action in actions
        if action["action_type"] == "filesystem_event"
    }
    graph = json.loads((run_dir / "provenance_graph.json").read_text(encoding="utf-8"))
    assert any(
        edge["source"] in os_event_ids and edge["type"] == "OBSERVES_ACTIVITY"
        for edge in graph["edges"]
    )
    assert not any(
        edge["source"] in os_event_ids
        and edge["type"] in {"WRITES", "MODIFIES"}
        for edge in graph["edges"]
    )
    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["file_audit"]["raw"]["valid_records"] > 0
    assert summary["file_audit"]["filesystem_reconciliations"] >= 1


def test_monitor_cli_once_finalizes_after_first_tui_disconnect(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "once-repo"
    repo.mkdir()
    (repo / "module.py").write_text("value = 'baseline'\n", encoding="utf-8")
    run_dir = tmp_path / "once-run"
    runtime_dir = tmp_path / "once-runtime"
    frontend = tmp_path / "once.sock"
    fake_codex = _write_fake_codex(tmp_path / "fake-codex-once")

    async def exercise() -> tuple[int, str, str]:
        environment = os.environ.copy()
        environment["XDG_RUNTIME_DIR"] = os.fspath(runtime_dir)
        environment["FAKE_CODEX_REPO"] = os.fspath(repo)
        pythonpath = environment.get("PYTHONPATH")
        source_root = os.fspath(PROJECT_ROOT / "src")
        environment["PYTHONPATH"] = (
            source_root if not pythonpath else source_root + os.pathsep + pythonpath
        )
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "codexscope",
            "monitor",
            "--repo",
            os.fspath(repo),
            "--out",
            os.fspath(run_dir),
            "--codex-bin",
            os.fspath(fake_codex),
            "--socket",
            os.fspath(frontend),
            "--no-schema",
            "--include-sensitive",
            "--once",
            cwd=os.fspath(PROJECT_ROOT),
            env=environment,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await _wait_until(lambda: frontend.exists(), failure=process)
        await _fake_tui_session(frontend, ["finish after this connection"])
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=15)
        return (
            process.returncode or 0,
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )

    returncode, stdout, stderr = asyncio.run(exercise())
    assert returncode == 0, f"stdout={stdout}\nstderr={stderr}"
    assert "CodexScope interactive monitor is ready" in stdout
    assert os.fspath(run_dir / "timeline.html") in stdout
    assert stderr == ""
    assert not frontend.exists()
    assert not (runtime_dir / "codexscope" / "active.json").exists()

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert len(manifest["connections"]) == 1
    assert manifest["connections"][0]["status"] == "disconnected"
    assert len(manifest["turns"]) == 1
    assert manifest["turns"][0]["status"] == "completed"
    assert (run_dir / "timeline.html").is_file()
    assert (run_dir / "events.jsonl").is_file()
    assert (run_dir / "summary.json").is_file()

    raw = _read_jsonl(run_dir / "raw" / "appserver.jsonl")
    assert any(row["message"].get("method") == "initialize" for row in raw)
    assert any(row["message"].get("method") == "thread/start" for row in raw)
    assert any(row["message"].get("method") == "turn/start" for row in raw)
    assert any(
        row["direction"] == "client_to_server"
        and row["message"].get("result") == {"decision": "accept"}
        for row in raw
    )
