from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any

import pytest

import codexscope.runner as runner
from codexscope.environment import hash_json
from codexscope.storage import json_load


class FakeSnapshotManager:
    instances: list["FakeSnapshotManager"] = []

    def __init__(self, repo: Path, run_dir: Path) -> None:
        self.repo = repo
        self.run_dir = run_dir
        self.baseline = False
        self.closed = False
        self.captures: list[tuple[int, dict[str, Any], str]] = []
        self.__class__.instances.append(self)

    def capture_baseline(self) -> None:
        self.baseline = True

    def capture_after(self, seq: int, item: dict[str, Any]) -> None:
        self.captures.append((seq, item, threading.current_thread().name))

    def close(self) -> None:
        self.closed = True


class FakeAppServerClient:
    instances: list["FakeAppServerClient"] = []
    terminal_status: str | None = "completed"
    terminal_error: Any = None
    reader_error: BaseException | None = None
    config_error: Exception | None = None
    item_type = "commandExecution"
    emit_foreign_terminal = False

    def __init__(
        self,
        codex_bin: str,
        recorder: Any,
        on_message: Any = None,
        *,
        env: dict[str, str] | None = None,
        **_kwargs: Any,
    ) -> None:
        self.codex_bin = codex_bin
        self.recorder = recorder
        self.on_message = on_message
        self.env = env or {}
        self.handlers: dict[str, Any] = {}
        self.requests: list[tuple[str, dict[str, Any], float]] = []
        self.notifications: list[tuple[str, dict[str, Any]]] = []
        self.started = False
        self.closed = False
        self._reader = asyncio.Event()
        self._emit_tasks: list[asyncio.Task[None]] = []
        self.__class__.instances.append(self)

    def register_request_handler(self, method: str, handler: Any) -> None:
        self.handlers[method] = handler

    async def start(self) -> None:
        self.started = True

    async def request(
        self, method: str, params: dict[str, Any], timeout: float = 60.0
    ) -> Any:
        self.requests.append((method, params, timeout))
        if method == "initialize":
            return {
                "userAgent": "fake-app-server",
                "platformFamily": "unix",
                "platformOs": "linux",
                "codexHome": "/private/codex",
            }
        if method == "config/read":
            if self.__class__.config_error is not None:
                raise self.__class__.config_error
            return {
                "config": {"model": "configured-model", "api_key": "secret"},
                "origins": {},
                "layers": [],
            }
        if method == "thread/start":
            return {
                "thread": {"id": "thread-1"},
                "model": "resolved-model",
                "modelProvider": "openai",
                "instructionSources": ["/repo/AGENTS.md"],
                "approvalPolicy": "never",
                "sandbox": {
                    "type": "workspaceWrite",
                    "networkAccess": False,
                },
            }
        if method == "turn/start":
            task = asyncio.create_task(self._emit_terminal())
            self._emit_tasks.append(task)
            return {"turn": {"id": "turn-1", "status": "inProgress"}}
        if method == "turn/interrupt":
            return {}
        raise AssertionError(f"unexpected request: {method}")

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        self.notifications.append((method, params))

    async def _emit_terminal(self) -> None:
        await asyncio.sleep(0)
        if self.__class__.reader_error is not None:
            self._reader.set()
            return
        if self.__class__.terminal_status is None:
            return
        assert self.on_message is not None
        if self.__class__.emit_foreign_terminal:
            await self.on_message(
                {
                    "seq": 9,
                    "message": {
                        "method": "turn/completed",
                        "params": {
                            "threadId": "subagent-thread",
                            "turn": {
                                "id": "subagent-turn",
                                "status": "completed",
                                "error": None,
                            },
                        },
                    },
                }
            )
        await self.on_message(
            {
                "seq": 10,
                "message": {
                    "method": "item/completed",
                    "params": {
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "item": {
                            "id": "command-1",
                            "type": self.__class__.item_type,
                            "status": "completed",
                            "command": "python -m pytest",
                        },
                    },
                },
            }
        )
        await self.on_message(
            {
                "seq": 11,
                "message": {
                    "method": "turn/completed",
                    "params": {
                        "threadId": "thread-1",
                        "turn": {
                            "id": "turn-1",
                            "status": self.__class__.terminal_status,
                            "error": self.__class__.terminal_error,
                            "durationMs": 12,
                        },
                    },
                },
            }
        )

    async def wait_reader_failure(self) -> None:
        await self._reader.wait()
        if self.__class__.reader_error is not None:
            raise self.__class__.reader_error

    async def close(self) -> None:
        self.closed = True
        if self._emit_tasks:
            await asyncio.gather(*self._emit_tasks, return_exceptions=True)
        self._reader.set()
        self.recorder.close()


@pytest.fixture
def fake_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSnapshotManager.instances.clear()
    FakeAppServerClient.instances.clear()
    FakeAppServerClient.terminal_status = "completed"
    FakeAppServerClient.terminal_error = None
    FakeAppServerClient.reader_error = None
    FakeAppServerClient.config_error = None
    FakeAppServerClient.item_type = "commandExecution"
    FakeAppServerClient.emit_foreign_terminal = False

    monkeypatch.setattr(runner, "SnapshotManager", FakeSnapshotManager)
    monkeypatch.setattr(runner, "AppServerClient", FakeAppServerClient)
    monkeypatch.setattr(
        runner,
        "git_metadata",
        lambda repo, require_clean=True: {
            "repo": str(repo),
            "git_head": "a" * 40,
            "git_branch": "main",
            "git_status_before": "",
        },
    )
    monkeypatch.setattr(runner, "codex_version", lambda _binary: "codex-cli test")


def _run(repo: Path, out: Path, **kwargs: Any) -> None:
    asyncio.run(
        runner.run_codex_trace(
            repo,
            "do not persist this prompt",
            out,
            capture_schema=False,
            **kwargs,
        )
    )


def test_success_records_reproducibility_policy_and_snapshots(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"

    _run(repo, out, model="requested-model")

    manifest = json_load(out / "manifest.json")
    assert manifest["status"] == "completed"
    assert manifest["git_head"] == "a" * 40
    assert manifest["codex_version"] == "codex-cli test"
    assert manifest["model_requested"] == "requested-model"
    assert manifest["model_resolved"] == "resolved-model"
    assert manifest["instruction_sources"] == ["/repo/AGENTS.md"]
    assert manifest["config_sha256"] == hash_json(
        {"model": "configured-model", "api_key": "secret"}
    )
    assert manifest["prompt_sha256"]
    assert "prompt" not in manifest

    client = FakeAppServerClient.instances[0]
    assert client.started and client.closed
    assert client.env["CODEXSCOPE_HOOK_SPOOL"] == str(out / "raw" / "hooks.jsonl")
    assert "CODEXSCOPE_FUNCTION_TRACE" not in client.env
    assert "item/commandExecution/requestApproval" in client.handlers
    thread_params = next(p for method, p, _ in client.requests if method == "thread/start")
    turn_params = next(p for method, p, _ in client.requests if method == "turn/start")
    assert thread_params["approvalPolicy"] == "never"
    assert thread_params["sandbox"] == "workspace-write"
    assert turn_params["approvalPolicy"] == "never"
    assert turn_params["sandboxPolicy"] == {
        "type": "workspaceWrite",
        "writableRoots": [str(repo.resolve())],
        "networkAccess": False,
        "excludeTmpdirEnvVar": False,
        "excludeSlashTmp": False,
    }

    transformed = client.recorder.transform(
        {
            "method": "turn/start",
            "params": {"input": [{"type": "text", "text": "private prompt"}]},
        }
    )
    assert transformed["params"]["input"][0]["text"] == "[OMITTED]"

    snapshots = FakeSnapshotManager.instances[0]
    assert snapshots.baseline and snapshots.closed
    assert snapshots.captures[0][0] == 10
    assert snapshots.captures[0][1]["type"] == "commandExecution"
    assert snapshots.captures[0][2] != threading.current_thread().name


def test_opt_in_function_trace_injects_private_transport_and_preserves_pythonpath(
    tmp_path: Path, fake_runtime: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    monkeypatch.setenv("PYTHONPATH", "/existing/pythonpath")
    monkeypatch.setenv("CODEXSCOPE_FUNCTION_TRACE_SUPPRESS", "1")

    _run(repo, out, function_trace="all", function_max_calls=17)

    client = FakeAppServerClient.instances[0]
    assert client.env["CODEXSCOPE_FUNCTION_TRACE"] == "python,c"
    assert client.env["CODEXSCOPE_FUNCTION_ROOT"] == str(repo.resolve())
    assert client.env["CODEXSCOPE_FUNCTION_MAX_CALLS"] == "17"
    assert client.env["CODEXSCOPE_FUNCTION_TRACE_SUPPRESS"] == "0"
    assert client.env["PYTHONPATH"].endswith(os.pathsep + "/existing/pythonpath")
    socket_path = Path(client.env["CODEXSCOPE_FUNCTION_SOCKET"])
    assert not socket_path.exists()
    manifest = json_load(out / "manifest.json")
    assert manifest["function_trace"]["enabled"] is True
    assert manifest["function_trace"]["max_bytes_per_run"] == 128 * 1024 * 1024
    assert manifest["function_trace"]["collector"]["written_records"] == 0
    assert (out / "raw" / "functions.jsonl").is_file()
    trace_summary = json_load(out / "function_trace_summary.json")
    assert trace_summary["mode"] == "all"
    assert trace_summary["loss_counts_are_observed_lower_bounds"] is True


def test_failed_turn_updates_manifest_before_reraising(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    FakeAppServerClient.terminal_status = "failed"
    FakeAppServerClient.terminal_error = {"message": "tool failed"}

    with pytest.raises(runner.TurnFailedError, match="tool failed"):
        _run(repo, out)

    manifest = json_load(out / "manifest.json")
    assert manifest["status"] == "failed"
    assert manifest["error"]["type"] == "TurnFailedError"
    assert FakeAppServerClient.instances[0].closed
    assert FakeSnapshotManager.instances[0].closed


def test_timeout_interrupts_turn_then_marks_timeout(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    FakeAppServerClient.terminal_status = None

    with pytest.raises(runner.TraceTimeoutError):
        _run(repo, out, timeout_seconds=0.01)

    client = FakeAppServerClient.instances[0]
    interrupt = next(
        (params, timeout)
        for method, params, timeout in client.requests
        if method == "turn/interrupt"
    )
    assert interrupt == (
        {"threadId": "thread-1", "turnId": "turn-1"},
        runner._INTERRUPT_TIMEOUT_SECONDS,
    )
    manifest = json_load(out / "manifest.json")
    assert manifest["status"] == "timeout"
    assert manifest["interrupt"] == {"requested": True, "succeeded": True}


def test_reader_failure_wins_without_waiting_for_turn_deadline(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    FakeAppServerClient.reader_error = RuntimeError("reader crashed")

    with pytest.raises(RuntimeError, match="reader crashed"):
        _run(repo, out, timeout_seconds=30)

    assert json_load(out / "manifest.json")["status"] == "failed"


def test_config_read_failure_is_degraded_not_terminal(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    FakeAppServerClient.config_error = RuntimeError("method unavailable")

    _run(repo, out)

    manifest = json_load(out / "manifest.json")
    assert manifest["status"] == "completed"
    assert manifest["config_sha256"] is None
    assert manifest["config_read_error"]["type"] == "RuntimeError"
    environment = json_load(out / "environment.json")
    assert environment["config_read"]["available"] is False


def test_output_directory_inside_repository_is_rejected(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = repo / "trace"

    with pytest.raises(ValueError, match="outside"):
        _run(repo, out)

    assert not out.exists()


def test_current_collaboration_item_is_a_snapshot_boundary(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    FakeAppServerClient.item_type = "collabAgentToolCall"

    _run(repo, out)

    assert FakeSnapshotManager.instances[0].captures[0][1]["type"] == "collabAgentToolCall"


def test_foreign_subagent_terminal_does_not_finish_main_turn(
    tmp_path: Path, fake_runtime: None
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    out = tmp_path / "run"
    FakeAppServerClient.emit_foreign_terminal = True

    _run(repo, out)

    manifest = json_load(out / "manifest.json")
    assert manifest["status"] == "completed"
    assert manifest["thread_id"] == "thread-1"
    assert manifest["turn_id"] == "turn-1"
