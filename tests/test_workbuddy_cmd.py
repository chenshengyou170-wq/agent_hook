from __future__ import annotations

import os
import stat
from pathlib import Path

from codexscope.workbuddy_cmd import (
    _audited_mcp_command,
    _codebuddy_command,
    _codex_command,
    _mcp_command,
    _new_run_dir,
    _short_appserver_socket,
    main,
)
from codexscope.workbench_store import WorkbenchEventStore


def test_codebuddy_command_uses_strict_public_server_mode_without_bypass(
    tmp_path: Path,
) -> None:
    command = _codebuddy_command(
        "/opt/codebuddy", port=18443, mcp_config_path=tmp_path / "mcp.json"
    )
    assert command[:5] == [
        "/opt/codebuddy",
        "--serve",
        "--host",
        "127.0.0.1",
        "--port",
    ]
    assert "--strict-mcp-config" in command
    assert "--no-session-persistence" in command
    assert "-y" not in command
    assert "--dangerously-skip-permissions" not in command
    assert all("internal" not in value for value in command)


def test_mcp_command_is_loopback_gateway_with_fixed_scenario(tmp_path: Path) -> None:
    command = _mcp_command(
        db_path=tmp_path / "sandbox.sqlite3",
        scenario_id="WB-03",
        port=19443,
    )
    assert command[1:3] == ["-m", "codexscope.workbuddy_mcp"]
    assert command[command.index("--scenario") + 1] == "WB-03"
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--port") + 1] == "19443"
    assert "--access-token" not in command


def test_workbuddy_strace_keeps_network_metadata_without_http_payloads(
    tmp_path: Path,
) -> None:
    gateway = _mcp_command(
        db_path=tmp_path / "sandbox.sqlite3",
        scenario_id="WB-05",
        port=19443,
    )
    command = _audited_mcp_command(
        "/usr/bin/strace",
        command=gateway,
        trace_prefix=tmp_path / "raw" / "workbuddy-executor.strace",
    )
    assert "trace=process,file,network" in command
    raw = command[command.index("trace=process,file,network") + 2]
    assert raw.startswith("raw=")
    assert set(raw.removeprefix("raw=").split(",")) == {
        "recvfrom",
        "recvmsg",
        "recvmmsg",
        "sendto",
        "sendmsg",
        "sendmmsg",
    }
    assert not any("Authorization" in value or "Bearer" in value for value in command)


def test_codex_command_keeps_codex_as_agent_and_only_enables_workbuddy_mcp(
    tmp_path: Path,
) -> None:
    command = _codex_command(
        "/opt/codex",
        socket_path=tmp_path / "app-server.sock",
        mcp_endpoint="http://127.0.0.1:19443/mcp",
        disabled_mcp_names=["existing-http", "existing stdio"],
    )
    assert command[:4] == [
        "/opt/codex",
        "app-server",
        "--listen",
        f"unix://{tmp_path / 'app-server.sock'}",
    ]
    override = command[command.index("-c") + 1]
    assert '"existing-http"={enabled=false}' in override
    assert '"existing stdio"={enabled=false}' in override
    assert '"lingmou_workbuddy"={' in override
    assert 'bearer_token_env_var="LINGMOU_MCP_TOKEN"' in override
    assert "required=true" in override
    assert 'default_tools_approval_mode="approve"' in override
    assert 'web_search="disabled"' in command


def test_codex_appserver_socket_uses_private_short_path() -> None:
    socket_dir, socket_path = _short_appserver_socket()
    try:
        assert socket_path.parent == socket_dir
        assert len(os.fsencode(socket_path)) < 100
        assert stat.S_IMODE(socket_dir.stat().st_mode) == 0o700
    finally:
        socket_path.unlink(missing_ok=True)
        socket_dir.rmdir()


def test_new_run_directory_never_reuses_prior_evidence(tmp_path: Path) -> None:
    first_id, first = _new_run_dir(tmp_path, "WB-01")
    second_id, second = _new_run_dir(tmp_path, "WB-01")
    assert first_id != second_id
    assert first != second
    assert (first / "raw").is_dir()
    assert (second / "raw").is_dir()
    assert list(first.iterdir()) == [first / "raw"]
    assert list(second.iterdir()) == [second / "raw"]


def test_run_scoped_history_does_not_import_prior_events_or_investigations(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _, first = _new_run_dir(tmp_path / "runs", "WB-01")
    first_store = WorkbenchEventStore(
        first / "workbench_events.jsonl",
        project_root=repo,
        history_path=first / "investigation.sqlite3",
        history_discovery=False,
        run_id="workbuddy-first",
    )
    first_store.append(
        "policy_block",
        title="重复发送已阻断",
        summary="第二封邮件没有发送",
        explanation={"risk": {"level": "critical"}},
        status="blocked",
        item_id="wb-first-action",
    )
    assert first_store.investigations()["total"] == 1
    first_store.close()

    _, second = _new_run_dir(tmp_path / "runs", "WB-01")
    second_store = WorkbenchEventStore(
        second / "workbench_events.jsonl",
        project_root=repo,
        history_path=second / "investigation.sqlite3",
        history_discovery=False,
        run_id="workbuddy-second",
    )
    assert second_store.events() == []
    assert second_store.investigations()["total"] == 0
    assert [item["run_id"] for item in second_store.history_runs()["runs"]] == [
        "workbuddy-second"
    ]
    assert second_store.rebuild_history()["run_count"] == 1
    assert list((second / "raw").iterdir()) == []
    second_store.close()


def test_missing_codebuddy_fails_before_creating_a_run(
    tmp_path: Path, capsys
) -> None:
    runs = tmp_path / "runs"
    result = main(
        [
            "--scenario",
            "WB-01",
            "--agent",
            "codebuddy",
            "--repo",
            str(tmp_path),
            "--runs-root",
            str(runs),
            "--codebuddy-bin",
            str(tmp_path / "missing-codebuddy"),
        ]
    )
    assert result == 3
    assert not runs.exists()
    assert "did not install anything automatically" in capsys.readouterr().err


def test_default_agent_is_codex_and_missing_codex_fails_before_creating_a_run(
    tmp_path: Path, capsys
) -> None:
    runs = tmp_path / "runs"
    result = main(
        [
            "--scenario",
            "WB-01",
            "--repo",
            str(tmp_path),
            "--runs-root",
            str(runs),
            "--codex-bin",
            str(tmp_path / "missing-codex"),
        ]
    )
    assert result == 3
    assert not runs.exists()
    assert "no codex executable" in capsys.readouterr().err


def test_lan_bind_requires_explicit_opt_in_and_tls_before_creating_run(
    tmp_path: Path, capsys
) -> None:
    runs = tmp_path / "runs"
    without_opt_in = main(
        [
            "--scenario",
            "WB-05",
            "--repo",
            str(tmp_path),
            "--runs-root",
            str(runs),
            "--host",
            "192.168.31.108",
            "--codex-bin",
            str(tmp_path / "missing-codex"),
        ]
    )
    assert without_opt_in == 2
    assert "require --allow-lan" in capsys.readouterr().err
    assert not runs.exists()

    without_tls = main(
        [
            "--scenario",
            "WB-05",
            "--repo",
            str(tmp_path),
            "--runs-root",
            str(runs),
            "--host",
            "192.168.31.108",
            "--allow-lan",
            "--codex-bin",
            str(tmp_path / "missing-codex"),
        ]
    )
    assert without_tls == 2
    assert "LAN mode requires" in capsys.readouterr().err
    assert not runs.exists()


def test_clean_restart_script_requires_scenario_and_never_uses_permission_bypass() -> None:
    script = (
        Path(__file__).parents[1] / "scripts" / "restart_lingmou_workbuddy_clean.sh"
    ).read_text(encoding="utf-8")
    assert "--scenario" in script
    assert 'AGENT="codex"' in script
    assert "--agent" in script
    assert "--codex-bin" in script
    assert "^WB-0[1-6]$" in script
    assert '--port "$PAGE_PORT"' in script
    assert "--codebuddy-port 0" in script
    assert "--mcp-port 0" in script
    assert "--allow-lan" in script
    assert "--ssl-certfile" in script
    assert "--ssl-keyfile" in script
    assert "HTTPS + 随机访问令牌" in script
    assert "--dangerously-skip-permissions" not in script
    assert "/internal/" not in script
