from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from codexscope.storage import atomic_json_dump
from codexscope.workbuddy_desktop import (
    DesktopConnectionError,
    GatewayProbe,
    load_strict_connection,
    main,
    prepare_desktop_bundle,
)


TOKEN = "desktop-test-token-that-must-not-leak"


def _run(tmp_path: Path, *, endpoint: str = "http://127.0.0.1:18443/mcp") -> Path:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    atomic_json_dump(
        run_dir / "manifest.json",
        {
            "schema_version": "lingmou.workbuddy-run.v1",
            "run_id": "test-wb-05",
            "scenario": {"id": "WB-05"},
            "ports": {"mcp": 18443},
            "network": {"mcp_bind": "127.0.0.1"},
            "status": "running",
        },
    )
    atomic_json_dump(
        run_dir / "mcp.strict.json",
        {
            "mcpServers": {
                "lingmou-workbuddy": {
                    "type": "http",
                    "url": endpoint,
                    "headers": {"Authorization": f"Bearer {TOKEN}"},
                }
            }
        },
    )
    return run_dir


def _probe(*_args, **_kwargs) -> GatewayProbe:
    return GatewayProbe(
        protocol_version="2025-11-25",
        tool_count=19,
        server_name="Lingmou WorkBuddy Safe Gateway",
    )


def test_remote_desktop_bundle_is_private_and_uses_ssh_loopback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codexscope.workbuddy_desktop.probe_gateway", _probe)
    connection = load_strict_connection(_run(tmp_path))
    out = tmp_path / "desktop"
    bundle = prepare_desktop_bundle(
        connection,
        out_dir=out,
        ssh_target="abc@192.168.31.108",
        same_host=False,
        desktop_port=28443,
    )

    assert stat.S_IMODE(out.stat().st_mode) == 0o700
    assert stat.S_IMODE(bundle.config_path.stat().st_mode) == 0o600
    config = json.loads(bundle.config_path.read_text(encoding="utf-8"))
    server = config["mcpServers"]["lingmou-workbuddy"]
    assert server["url"] == "http://127.0.0.1:28443/mcp"
    assert server["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert bundle.tunnel_command == (
        "ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 "
        "-L 127.0.0.1:28443:127.0.0.1:18443 abc@192.168.31.108"
    )
    assert TOKEN not in bundle.tunnel_command
    assert bundle.copy_command == (
        f"scp abc@192.168.31.108:{bundle.config_path} "
        "./lingmou-workbuddy.mcp.json"
    )
    metadata = json.loads((out / "connection.json").read_text(encoding="utf-8"))
    assert metadata["gateway_probe"]["authenticated"] is True
    assert metadata["gateway_probe"]["tool_count"] == 19
    assert metadata["contains_authorization"] is False
    assert TOKEN not in json.dumps(metadata)


def test_same_host_bundle_keeps_original_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codexscope.workbuddy_desktop.probe_gateway", _probe)
    connection = load_strict_connection(_run(tmp_path))
    bundle = prepare_desktop_bundle(
        connection,
        out_dir=tmp_path / "same-host",
        ssh_target=None,
        same_host=True,
        desktop_port=None,
    )
    assert bundle.desktop_endpoint == connection.endpoint
    assert bundle.tunnel_command is None
    assert bundle.copy_command is None


def test_loader_rejects_non_loopback_gateway(tmp_path: Path) -> None:
    with pytest.raises(DesktopConnectionError, match="not loopback-scoped"):
        load_strict_connection(_run(tmp_path, endpoint="http://192.168.31.108:18443/mcp"))


def test_bundle_refuses_existing_output_and_ssh_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("codexscope.workbuddy_desktop.probe_gateway", _probe)
    connection = load_strict_connection(_run(tmp_path))
    out = tmp_path / "occupied"
    out.mkdir()
    (out / "keep.txt").write_text("user data", encoding="utf-8")
    with pytest.raises(DesktopConnectionError, match="not empty"):
        prepare_desktop_bundle(
            connection,
            out_dir=out,
            ssh_target="abc@192.168.31.108",
            same_host=False,
            desktop_port=None,
        )
    with pytest.raises(DesktopConnectionError, match="plain user@host"):
        prepare_desktop_bundle(
            connection,
            out_dir=tmp_path / "bad-target",
            ssh_target="-oProxyCommand=bad",
            same_host=False,
            desktop_port=None,
        )


def test_cli_never_prints_bearer_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("codexscope.workbuddy_desktop.probe_gateway", _probe)
    run_dir = _run(tmp_path)
    result = main(
        [
            "--run-dir",
            str(run_dir),
            "--out",
            str(tmp_path / "bundle"),
            "--ssh-target",
            "abc@192.168.31.108",
        ]
    )
    captured = capsys.readouterr()
    assert result == 0
    assert TOKEN not in captured.out
    assert TOKEN not in captured.err
    assert "tools=19" in captured.out
    assert "Success criterion" in captured.out
