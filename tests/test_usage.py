from __future__ import annotations

import os
from pathlib import Path

import pytest

from codexscope.cli import _parser, main
from codexscope.usage import (
    UsageError,
    build_ccusage_argv,
    resolve_ccusage_command,
    split_usage_argv,
)


def test_split_usage_argv_defaults_and_report_names():
    assert split_usage_argv([]) == ("daily", [])
    assert split_usage_argv(["daily"]) == ("daily", [])
    assert split_usage_argv(["monthly", "--json"]) == ("monthly", ["--json"])
    assert split_usage_argv(["session", "--since", "2026-07-01"]) == (
        "session",
        ["--since", "2026-07-01"],
    )
    assert split_usage_argv(["--json"]) == ("daily", ["--json"])
    assert split_usage_argv(["--", "--offline"]) == ("daily", ["--offline"])


def test_cli_parser_accepts_usage_history_command():
    args = _parser().parse_args(["usage-history", "daily", "--json"])
    assert args.command == "usage-history"
    assert args.usage_args == ["daily", "--json"]


def test_cli_parser_accepts_status_command():
    args = _parser().parse_args(["status", "--watch", "--interval", "0.5"])
    assert args.command == "status"
    assert args.watch is True
    assert args.interval == 0.5


def test_resolve_prefers_explicit_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake = tmp_path / "ccusage"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.delenv("CODEXSCOPE_CCUSAGE_BIN", raising=False)
    command = resolve_ccusage_command(str(fake))
    assert command.source == "explicit"
    assert command.argv == (str(fake.resolve()),)


def test_resolve_uses_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    fake = tmp_path / "ccusage"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.delenv("CODEXSCOPE_CCUSAGE_BIN", raising=False)
    command = resolve_ccusage_command()
    assert command.source == "path"
    assert Path(command.argv[0]).name == "ccusage"


def test_resolve_falls_back_to_npx(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    npx = tmp_path / "npx"
    npx.write_text("#!/bin/sh\n", encoding="utf-8")
    npx.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("CODEXSCOPE_CCUSAGE_BIN", raising=False)
    command = resolve_ccusage_command()
    assert command.source == "npx"
    assert command.argv[0] == str(npx)
    assert "ccusage@latest" in command.argv


def test_build_argv_sets_codex_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake = tmp_path / "ccusage"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.delenv("CODEXSCOPE_CCUSAGE_BIN", raising=False)
    argv, env = build_ccusage_argv(
        "session",
        extra_args=["--json"],
        ccusage_bin=str(fake),
        codex_home=tmp_path / "codex-home",
    )
    assert argv[:1] == [str(fake.resolve())]
    assert argv[-3:] == ["codex", "session", "--json"]
    assert env == {"CODEX_HOME": str((tmp_path / "codex-home").expanduser())}


def test_build_argv_rejects_unknown_report(tmp_path: Path):
    fake = tmp_path / "ccusage"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    with pytest.raises(UsageError, match="unknown report"):
        build_ccusage_argv("hourly", ccusage_bin=str(fake))


def test_main_routes_usage_history_without_invoking_ccusage(
    monkeypatch: pytest.MonkeyPatch,
):
    captured: dict[str, object] = {}

    def fake_run(report, *, extra_args=(), ccusage_bin=None, codex_home=None, check=False):
        captured["report"] = report
        captured["extra_args"] = list(extra_args)
        captured["ccusage_bin"] = ccusage_bin
        captured["codex_home"] = codex_home
        return 0

    monkeypatch.setattr("codexscope.usage.run_ccusage", fake_run)
    assert main(["usage-history", "monthly", "--json", "--offline"]) == 0
    assert captured["report"] == "monthly"
    assert captured["extra_args"] == ["--json", "--offline"]


def test_main_routes_status(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        "codexscope.status_cmd.main",
        lambda argv=None: 0 if list(argv or []) == ["--json"] else 1,
    )
    assert main(["status", "--json"]) == 0
