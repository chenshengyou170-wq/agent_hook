from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from codexscope.osaudit import (
    BACKEND_NAME,
    SCHEMA_VERSION,
    StraceAuditCollector,
    StraceUnavailable,
    probe_strace,
    strace_available,
    strace_unavailable_reason,
)


requires_strace = pytest.mark.skipif(
    not strace_available(), reason=strace_unavailable_reason() or "strace unavailable"
)


def _rows(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_availability_probe_is_non_raising_and_consistent() -> None:
    probe = probe_strace()
    assert isinstance(probe["available"], bool)
    assert strace_available() is (strace_unavailable_reason() is None)


def test_start_rejects_installed_but_ptrace_blocked_strace(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    fake = tmp_path / "fake-strace"
    fake.write_text(
        "#!/bin/sh\n"
        "if [ \"$1\" = --version ]; then echo 'strace -- version fake'; exit 0; fi\n"
        "echo 'strace: ptrace(PTRACE_TRACEME): Operation not permitted' >&2\n"
        "exit 1\n",
        encoding="utf-8",
    )
    fake.chmod(0o700)
    output = tmp_path / "audit.jsonl"

    with pytest.raises(StraceUnavailable, match="self-test exited"):
        StraceAuditCollector(repo, output, strace_bin=str(fake)).start()

    assert not output.exists()


@requires_strace
def test_real_process_tree_captures_file_network_pid_and_omits_payload(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "read-only.txt").write_text("source", encoding="utf-8")
    output = tmp_path / "os-audit.jsonl"
    secret = "AUDIT_PAYLOAD_MUST_NOT_APPEAR_93f3d"
    (repo / "secret-link").symlink_to(secret)
    script = (
        "import os,socket,subprocess;"
        "open('read-only.txt','rb').read();"
        "os.readlink('secret-link');"
        f"open('written.txt','wb').write({secret!r}.encode());"
        "s=socket.socket();s.settimeout(.05);"
        "\ntry:s.connect(('127.0.0.1',9))\nexcept OSError:pass\n"
        "subprocess.run(['/bin/true'],check=True)"
    )

    collector = StraceAuditCollector(repo, output, trace_profile="full").start()
    process = subprocess.Popen(
        collector.wrap_command([sys.executable, "-c", script]),
        cwd=repo,
        pass_fds=collector.pass_fds,
    )
    collector.after_spawn()
    assert process.wait(timeout=10) == 0
    stats = collector.close()
    rows = _rows(output)

    assert stats["reader_error"] is None
    assert stats["parse_errors"] == 0
    assert stats["known_loss"] is False
    assert output.stat().st_mode & 0o777 == 0o600
    assert secret not in output.read_text(encoding="utf-8")
    assert rows and all(row["schema_version"] == SCHEMA_VERSION for row in rows)
    assert all(row["backend"] == BACKEND_NAME for row in rows)
    assert all(isinstance(row["pid"], int) for row in rows)
    assert any(
        row["syscall"] in {"open", "openat"}
        and row["path"] == "read-only.txt"
        and row["access"] == "read"
        for row in rows
    )
    assert any(row["path"] == "written.txt" and row["access"] == "write" for row in rows)
    assert any(
        row["syscall"] == "connect"
        and row["endpoint"]
        and row["endpoint"].get("address") == "127.0.0.1"
        and row["endpoint"].get("port") == 9
        for row in rows
    )
    exec_rows = [row for row in rows if row["syscall"] in {"execve", "execveat"}]
    assert len({row["pid"] for row in exec_rows}) >= 2
    assert all("argv_omitted=true" in row["arguments"] for row in exec_rows)
    buffer_rows = [row for row in rows if row["syscall"] in {"read", "write", "sendto", "recvfrom"}]
    assert buffer_rows
    assert all("payload_omitted=true" in row["arguments"] for row in buffer_rows)


def test_wall_timestamp_is_mapped_to_monotonic_event_time(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    collector = StraceAuditCollector(repo, tmp_path / "unused.jsonl")
    wall_ns = time.time_ns() - 2_000_000_000

    row = collector._make_event(  # noqa: SLF001 - focused parser clock test
        os.getpid(),
        f"{wall_ns / 1_000_000_000:.9f}",
        "close",
        "3",
        "0",
        "0.000001",
    )

    assert abs(int(row["wall_time_ns"]) - wall_ns) < 2_000
    assert 1_500_000_000 < time.monotonic_ns() - int(row["monotonic_ns"]) < 2_500_000_000


def test_at_relative_path_uses_annotated_dirfd_instead_of_workspace_cwd(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    external = tmp_path / "agent-cache"
    external.mkdir()
    collector = StraceAuditCollector(repo, tmp_path / "unused.jsonl")

    external_row = collector._make_event(  # noqa: SLF001 - parser attribution regression
        os.getpid(),
        f"{time.time():.9f}",
        "unlinkat",
        f'10<{external}>, "plugin-creator", AT_REMOVEDIR',
        "0",
        "0.000001",
    )
    workspace_row = collector._make_event(  # noqa: SLF001 - parser attribution regression
        os.getpid(),
        f"{time.time():.9f}",
        "unlinkat",
        f'11<{repo}>, "scratch", AT_REMOVEDIR',
        "0",
        "0.000001",
    )

    assert external_row["path"] == os.fspath(external / "plugin-creator")
    assert external_row["path_scope"] == "external"
    assert workspace_row["path"] == "scratch"
    assert workspace_row["path_scope"] == "workspace"


def test_behavior_profile_filters_runtime_noise_without_calling_it_loss(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    collector = StraceAuditCollector(repo, tmp_path / "unused.jsonl", trace_profile="behavior")
    base = {
        "synthetic": False,
        "pid": 101,
        "category": "file",
        "access": "read",
        "syscall": "openat",
        "success": True,
        "errno": None,
        "path": "/usr/lib/libc.so",
        "path_scope": "external",
        "endpoint": None,
        "wall_time_ns": 1_000_000_000,
        "monotonic_ns": 1_000_000_000,
    }

    assert collector._behavior_decision(base) == (False, "routine_external_read")  # noqa: SLF001
    assert collector._behavior_decision(  # noqa: SLF001
        {**base, "path": "src/main.py", "path_scope": "workspace"}
    ) == (True, "workspace_or_sensitive_read")
    assert collector._behavior_decision(  # noqa: SLF001
        {
            **base,
            "category": "process",
            "access": "execute",
            "syscall": "execve",
            "success": False,
            "errno": "ENOENT",
        }
    ) == (False, "path_search_probe")
    network = {
        **base,
        "category": "network",
        "access": "send",
        "syscall": "sendto",
        "path": None,
        "path_scope": None,
        "endpoint": {"family": "AF_INET", "address": "192.0.2.1", "port": 443},
    }
    assert collector._behavior_decision(network) == (True, "network_endpoint_activity")  # noqa: SLF001
    assert collector._behavior_decision(  # noqa: SLF001
        {**network, "monotonic_ns": 1_500_000_000}
    ) == (False, "repeated_behavior")
    assert collector.stats.known_loss is False


@requires_strace
def test_real_behavior_profile_retains_actions_and_deduplicates_network(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "read-only.txt").write_text("source", encoding="utf-8")
    output = tmp_path / "behavior.jsonl"
    network_secret = "NETWORK_PAYLOAD_MUST_NOT_PERSIST_4c1b"
    script = (
        "import socket,subprocess;"
        "open('read-only.txt','rb').read();"
        "open('/etc/hosts','rb').read();"
        "open('written.txt','wb').write(b'x');"
        "s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);"
        f"[s.sendto({network_secret!r}.encode(),('127.0.0.1',9)) for _ in range(3)];"
        "subprocess.run(['/bin/true'],check=True)"
    )

    collector = StraceAuditCollector(repo, output, trace_profile="behavior").start()
    process = subprocess.Popen(
        collector.wrap_command([sys.executable, "-c", script]),
        cwd=repo,
        pass_fds=collector.pass_fds,
    )
    collector.after_spawn()
    assert process.wait(timeout=10) == 0
    stats = collector.close()
    rows = _rows(output)

    assert any(row["path"] == "read-only.txt" for row in rows)
    assert any(row["path"] == "written.txt" for row in rows)
    assert not any(row["path"] == "/etc/hosts" for row in rows)
    assert any(row["syscall"] in {"execve", "execveat"} and row["success"] for row in rows)
    loopback_sends = [
        row
        for row in rows
        if row["syscall"] == "sendto"
        and (row.get("endpoint") or {}).get("address") == "127.0.0.1"
        and (row.get("endpoint") or {}).get("port") == 9
    ]
    assert len(loopback_sends) == 1
    assert network_secret not in output.read_text(encoding="utf-8")
    assert [row["seq"] for row in rows] == list(range(1, len(rows) + 1))
    assert stats["observed_events"] > stats["events"]
    assert stats["filtered_events"] == stats["observed_events"] - stats["events"]
    assert stats["filtered_repeats"] >= 2
    assert stats["known_loss"] is False


def test_ipv6_endpoint_parser_keeps_address_and_port(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    collector = StraceAuditCollector(repo, tmp_path / "unused.jsonl")

    endpoint = collector._extract_endpoint(  # noqa: SLF001 - parser unit test
        '3, {sa_family=AF_INET6, sin6_port=htons(443), '
        'inet_pton(AF_INET6, "::1", &sin6_addr)}, 28'
    )

    assert endpoint == {"family": "AF_INET6", "address": "::1", "port": 443}


@requires_strace
def test_event_limit_is_bounded_and_reader_continues_to_eof(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "limited.jsonl"
    collector = StraceAuditCollector(repo, output, max_events=3).start()
    process = subprocess.Popen(
        collector.wrap_command(["/bin/sh", "-c", "i=0; while [ $i -lt 20 ]; do : > f-$i; i=$((i+1)); done"]),
        cwd=repo,
        pass_fds=collector.pass_fds,
    )
    collector.after_spawn()
    assert process.wait(timeout=10) == 0
    stats = collector.close()
    rows = _rows(output)

    assert stats["events"] == 3
    assert stats["dropped"] > 0
    assert stats["limit_reached"] is True
    assert stats["known_loss"] is True
    assert stats["reader_error"] is None
    assert len([row for row in rows if row["syscall"] != "limit_reached"]) == 3
    assert len([row for row in rows if row["syscall"] == "limit_reached"]) == 1
    assert output.stat().st_size <= collector.max_bytes


@requires_strace
@pytest.mark.parametrize("kind", ["regular", "hardlink", "fifo"])
def test_output_refuses_preexisting_regular_hardlink_and_fifo(
    tmp_path: Path, kind: str
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "audit.jsonl"
    victim = tmp_path / "victim"
    original = b"do not truncate"
    if kind == "regular":
        output.write_bytes(original)
    elif kind == "hardlink":
        victim.write_bytes(original)
        os.link(victim, output)
    else:
        os.mkfifo(output)

    with pytest.raises(FileExistsError):
        StraceAuditCollector(repo, output).start()

    if kind != "fifo":
        assert output.read_bytes() == original
        if kind == "hardlink":
            assert victim.read_bytes() == original
    else:
        assert output.is_fifo()


@requires_strace
def test_close_without_spawn_closes_parent_pipe_and_is_idempotent(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    output = tmp_path / "audit.jsonl"
    collector = StraceAuditCollector(repo, output).start()

    first = collector.close()
    second = collector.close()

    assert first == second
    assert first["status"] == "complete"
    assert collector.running is False
    assert collector.reader_alive is False
    assert collector.pass_fds == ()
