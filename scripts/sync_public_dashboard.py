#!/usr/bin/env python3
"""Continuously mirror CodexScope's sanitized live status to a remote host."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


MAX_STATUS_BYTES = 8 * 1024 * 1024


class SyncError(RuntimeError):
    """The current dashboard status cannot be synchronized safely."""


class SourceUnavailable(SyncError):
    """No valid active live-status source is available yet."""


@dataclass(frozen=True)
class Fingerprint:
    inode: int
    size: int
    modified_ns: int


def _default_registry() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        runtime = f"/run/user/{os.getuid()}"
    return Path(runtime) / "codexscope" / "active.json"


def _default_control_dir() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not runtime:
        runtime = f"/run/user/{os.getuid()}"
    return Path(runtime) / "codexscope-public-sync"


def _owned_regular_file(path: Path, *, label: str, max_bytes: int) -> os.stat_result:
    try:
        metadata = path.lstat()
    except FileNotFoundError as exc:
        raise SyncError(f"{label} is not available: {path}") from exc
    except OSError as exc:
        raise SyncError(f"cannot inspect {label}: {path}: {exc}") from exc
    if not stat.S_ISREG(metadata.st_mode):
        raise SyncError(f"{label} is not a regular file: {path}")
    if metadata.st_uid != os.getuid():
        raise SyncError(f"{label} is owned by another user: {path}")
    if metadata.st_size > max_bytes:
        raise SyncError(f"{label} exceeds the {max_bytes}-byte safety limit")
    return metadata


def _load_registry(path: Path) -> dict[str, object]:
    _owned_regular_file(path, label="active monitor registry", max_bytes=64 * 1024)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SyncError(f"cannot read active monitor registry: {exc}") from exc
    if not isinstance(payload, dict):
        raise SyncError("active monitor registry must contain a JSON object")
    pid = payload.get("pid")
    if type(pid) is not int or pid <= 0:
        raise SyncError("active monitor registry has no valid pid")
    try:
        os.kill(pid, 0)
    except ProcessLookupError as exc:
        raise SyncError("registered CodexScope monitor is no longer running") from exc
    except PermissionError:
        pass
    run_dir = payload.get("run_dir")
    if not isinstance(run_dir, str) or not run_dir.strip():
        raise SyncError("active monitor registry has no run_dir")
    return payload


def resolve_status_path(*, registry: Path, status_file: Path | None) -> Path:
    try:
        if status_file is not None:
            candidate = status_file.expanduser().absolute()
        else:
            payload = _load_registry(registry.expanduser().absolute())
            candidate = (
                Path(str(payload["run_dir"])).expanduser().absolute()
                / "live_status.json"
            )
        _owned_regular_file(candidate, label="live status", max_bytes=MAX_STATUS_BYTES)
        try:
            status = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SyncError(f"cannot read live status JSON: {exc}") from exc
        schema = status.get("schema_version") if isinstance(status, dict) else None
        if not isinstance(schema, str) or not schema.startswith(
            "codexscope.live-status."
        ):
            raise SyncError("source is not a CodexScope live-status payload")
    except SyncError as exc:
        raise SourceUnavailable(str(exc)) from exc
    return candidate


def fingerprint(path: Path) -> Fingerprint:
    metadata = _owned_regular_file(
        path,
        label="live status",
        max_bytes=MAX_STATUS_BYTES,
    )
    return Fingerprint(
        inode=metadata.st_ino,
        size=metadata.st_size,
        modified_ns=metadata.st_mtime_ns,
    )


def _validate_connection(args: argparse.Namespace) -> None:
    key = args.ssh_key.expanduser().absolute()
    metadata = _owned_regular_file(key, label="SSH private key", max_bytes=1024 * 1024)
    if stat.S_IMODE(metadata.st_mode) & 0o077:
        raise SyncError(f"SSH private key permissions must be 0600 or stricter: {key}")
    if any(character in args.remote for character in "\r\n\t ") or "@" not in args.remote:
        raise SyncError("remote must use the form user@host without whitespace")
    if not args.remote_path.startswith("/") or any(
        character in args.remote_path for character in "\r\n"
    ):
        raise SyncError("remote path must be an absolute path without newlines")


def sync_status(path: Path, args: argparse.Namespace) -> None:
    control_dir = args.control_dir.expanduser().absolute()
    control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    control_dir.chmod(0o700)
    control_path = control_dir / "%C"
    if len(os.fsencode(control_path)) > 88:
        raise SyncError(
            "SSH control socket path is too long; choose a shorter --control-dir"
        )
    ssh = [
        "ssh",
        "-i",
        os.fspath(args.ssh_key.expanduser().absolute()),
        "-o",
        "BatchMode=yes",
        "-o",
        "IdentitiesOnly=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=2",
        "-o",
        "ControlMaster=auto",
        "-o",
        "ControlPersist=5",
        "-o",
        f"ControlPath={control_path}",
    ]
    command = [
        "rsync",
        "--archive",
        "--no-owner",
        "--no-group",
        "--chmod=F600",
        "--timeout=20",
        "-e",
        shlex.join(ssh),
        os.fspath(path),
        f"{args.remote}:{args.remote_path}",
    ]
    try:
        completed = subprocess.run(
            command,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=40,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SyncError(f"cannot run rsync: {exc}") from exc
    if completed.returncode != 0:
        detail = [line.strip() for line in completed.stderr.splitlines() if line.strip()]
        message = (
            " | ".join(detail[-3:])
            if detail
            else f"exit code {completed.returncode}"
        )
        raise SyncError(f"rsync failed: {message}")


def _updated_at(path: Path) -> str:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return "unknown"
    value = payload.get("updated_at") if isinstance(payload, dict) else None
    return value if isinstance(value, str) else "unknown"


def _log(message: str) -> None:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] {message}", flush=True)


def run(args: argparse.Namespace) -> int:
    _validate_connection(args)
    last_synced: Fingerprint | None = None
    last_source: Path | None = None
    last_problem: str | None = None
    retry_delay = args.interval

    while True:
        try:
            source = resolve_status_path(
                registry=args.registry,
                status_file=args.status_file,
            )
            current = fingerprint(source)
            if source != last_source:
                _log(f"watching {source}")
                last_source = source
                last_synced = None
            if current != last_synced:
                sync_status(source, args)
                last_synced = current
                _log(f"synced updated_at={_updated_at(source)}")
            last_problem = None
            retry_delay = args.interval
        except SyncError as exc:
            problem = str(exc)
            if problem != last_problem:
                _log(f"waiting: {problem}")
                last_problem = problem
            if args.once:
                return 2
            retry_delay = (
                args.interval
                if isinstance(exc, SourceUnavailable)
                else min(max(args.interval, retry_delay * 2), 30.0)
            )

        if args.once:
            return 0
        try:
            time.sleep(retry_delay)
        except KeyboardInterrupt:
            _log("stopped")
            return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Mirror only CodexScope live_status.json to a remote public dashboard. "
            "The active monitor registry is re-read continuously so new runs are "
            "followed automatically."
        )
    )
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--registry", type=Path, default=_default_registry())
    parser.add_argument("--status-file", type=Path)
    parser.add_argument(
        "--ssh-key",
        type=Path,
        default=Path("/home/abc/.ssh/id_ed25519_work"),
    )
    parser.add_argument("--remote", default="b330@39.105.76.173")
    parser.add_argument(
        "--remote-path",
        default="/home/b330/apps/codexscope/state/live_status.json",
    )
    parser.add_argument("--control-dir", type=Path, default=_default_control_dir())
    parser.add_argument("--once", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.interval < 0.25 or args.interval > 300:
        parser.error("--interval must be between 0.25 and 300 seconds")
    try:
        return run(args)
    except SyncError as exc:
        print(f"codexscope-public-sync: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
