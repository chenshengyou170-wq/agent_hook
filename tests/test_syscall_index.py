from __future__ import annotations

import json
from pathlib import Path

from codexscope.storage import atomic_json_dump
from codexscope.syscall_index import SyscallIndex
from codexscope.workbench_store import WorkbenchEventStore


def _row(
    seq: int,
    *,
    pid: int = 100,
    ppid: int | None = 10,
    syscall: str = "openat",
    category: str = "file",
    access: str = "read",
    success: bool = True,
    wall_time_ns: int | None = None,
) -> dict[str, object]:
    return {
        "schema_version": "codexscope.os_audit.v1",
        "seq": seq,
        "backend": "linux_strace",
        "wall_time_ns": wall_time_ns or seq * 1_000_000_000,
        "monotonic_ns": seq * 10,
        "pid": pid,
        "tid": pid,
        "ppid": ppid,
        "comm": f"proc-{pid}",
        "syscall": syscall,
        "category": category,
        "access": access,
        "path": f"src/file-{seq}.py",
        "path_scope": "workspace",
        "fd": 3,
        "bytes": None,
        "endpoint": (
            {"family": "AF_INET", "address": "127.0.0.1", "port": 8766}
            if category == "network"
            else None
        ),
        "result": 0 if success else -1,
        "errno": None if success else "ENOENT",
        "success": success,
        "duration_ns": 50_000,
        "arguments": "payload_omitted=true",
        "synthetic": False,
    }


def _append(path: Path, *rows: dict[str, object], trailing_newline: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as output:
        payload = b"\n".join(
            json.dumps(row, separators=(",", ":")).encode("utf-8") for row in rows
        )
        output.write(payload)
        if trailing_newline:
            output.write(b"\n")


def test_syscall_index_incremental_filters_partial_line_and_rebuild(tmp_path: Path) -> None:
    raw = tmp_path / "raw" / "os_audit.jsonl"
    _append(
        raw,
        _row(1),
        _row(2, syscall="connect", category="network", access="connect", success=False),
    )
    atomic_json_dump(
        tmp_path / "manifest.json",
        {
            "run_id": "run-syscalls",
            "status": "running",
            "os_audit": {
                "enabled": True,
                "requested": "auto",
                "status": "running",
                "scope": "appserver_descendant_process_tree",
                "trace_profile": "full",
                "max_events": 200_000,
                "collector": {"events": 2, "parse_errors": 0, "dropped": 0},
            },
        },
    )
    index = SyscallIndex(tmp_path)
    first = index.sync()
    assert first["indexed_events"] == 2
    assert first["partial_line"] is False
    assert index.query(category="network")["items"][0]["errno"] == "ENOENT"
    assert index.query(success=False)["total"] == 1
    assert index.query(endpoint="127.0.0.1")["total"] == 1
    assert index.query(key_only=True)["total"] == 1

    _append(raw, _row(3), trailing_newline=False)
    partial = index.sync()
    assert partial["indexed_events"] == 2
    assert partial["partial_line"] is True
    with raw.open("ab") as output:
        output.write(b"\n")
    complete = index.sync()
    assert complete["indexed_events"] == 3
    assert complete["last_seq"] == 3

    raw.write_text(json.dumps(_row(7)) + "\n", encoding="utf-8")
    rebuilt_after_truncate = index.sync()
    assert rebuilt_after_truncate["reset"] is True
    assert [row["seq"] for row in index.query()["items"]] == [7]
    status = index.status()
    assert status["profile"] == "full"
    assert status["scope_label"] == "当前 Run · Codex app-server 及其后代进程"
    assert status["privacy"]["buffer_payloads"] == "omitted"
    index.close()


def test_syscall_index_correlates_exact_pid_and_descendants_but_not_time_only(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw" / "os_audit.jsonl"
    _append(
        raw,
        _row(1, pid=120, ppid=1, syscall="execve", category="process", access="execute"),
        _row(2, pid=121, ppid=120, syscall="openat", wall_time_ns=2_000_000_000),
        _row(3, pid=999, ppid=1, wall_time_ns=2_100_000_000),
    )
    store = WorkbenchEventStore(tmp_path / "workbench_events.jsonl")
    store.append(
        "command",
        title="运行检查命令",
        summary="safe command",
        payload={"lifecycle": "completed"},
        evidence={
            "availability": "available",
            "correlation": {
                "pid": 120,
                "started_at": 0.5,
                "ended_at": 2.5,
                "confidence": "exact_pid_or_process_tree",
            },
        },
        turn_id="turn-1",
        item_id="item-with-pid",
        occurred_at=2.5,
    )
    store.append(
        "command",
        title="没有 PID 的命令",
        summary="unknown command",
        payload={"lifecycle": "completed"},
        evidence={
            "availability": "available_unassociated",
            "correlation": {"pid": None, "started_at": 0.5, "ended_at": 2.5},
        },
        item_id="item-without-pid",
        occurred_at=2.5,
    )
    store.append(
        "command",
        title="PID 未出现在审计中的命令",
        summary="opaque process id",
        payload={"lifecycle": "completed"},
        evidence={
            "availability": "available_unassociated",
            "correlation": {"pid": 777, "started_at": 0.5, "ended_at": 2.5},
        },
        item_id="item-with-unobserved-pid",
        occurred_at=2.5,
    )
    index = SyscallIndex(tmp_path, event_store=store)
    correlated = index.query(item_id="item-with-pid", order="asc")
    assert [row["seq"] for row in correlated["items"]] == [1, 2]
    assert correlated["items"][0]["agent_item"]["confidence_tier"] == "fact"
    assert correlated["items"][1]["agent_item"]["confidence_tier"] == "strong"
    assert correlated["association"]["confidence"] == "exact_pid_or_process_tree"

    unassociated = index.query(item_id="item-without-pid")
    assert unassociated["items"] == []
    assert unassociated["association"]["availability"] == "available_unassociated"
    assert "未使用纯时间窗" in unassociated["association"]["reason"]
    unobserved = index.query(item_id="item-with-unobserved-pid")
    assert unobserved["items"] == []
    assert unobserved["association"]["availability"] == "available_unassociated"
    assert "未在当前 Run 的 OS 审计范围" in unobserved["association"]["reason"]
    processes = index.processes()["items"]
    root_index = next(i for i, row in enumerate(processes) if row["pid"] == 120)
    child_index = next(i for i, row in enumerate(processes) if row["pid"] == 121)
    child = next(row for row in processes if row["pid"] == 121)
    assert child["depth"] == 1
    assert child_index == root_index + 1
    index.close()
    store.close()


def test_syscall_index_defensively_omits_buffer_payloads_and_exec_argv(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw" / "os_audit.jsonl"
    exec_row = _row(
        1,
        syscall="execve",
        category="process",
        access="execute",
    )
    exec_row["path"] = "/bin/sh"
    exec_row["arguments"] = '"/bin/sh", ["sh", "-c", "password=do-not-return"]'
    write_row = _row(2, syscall="write", access="write")
    write_row["arguments"] = '3, "private payload", 15'
    _append(raw, exec_row, write_row)

    index = SyscallIndex(tmp_path)
    items = index.query(order="asc")["items"]
    assert items[0]["arguments"] == "executable=/bin/sh; argv_omitted=true"
    assert items[1]["arguments"] == "fd=3; payload_omitted=true"
    assert "do-not-return" not in json.dumps(items)
    assert "private payload" not in json.dumps(items)
    index.close()


def test_syscall_index_behavior_view_filters_and_rolls_up_without_hiding_raw(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw" / "os_audit.jsonl"
    workspace_read = _row(1)
    routine_read = _row(2)
    routine_read.update({"path": "/usr/lib/libc.so", "path_scope": "external"})
    failed_probe = _row(
        3,
        syscall="execve",
        category="process",
        access="execute",
        success=False,
    )
    failed_probe["path"] = "/missing/tool"
    executed = _row(
        4,
        syscall="execve",
        category="process",
        access="execute",
        success=True,
    )
    network_first = _row(
        5,
        syscall="sendto",
        category="network",
        access="send",
        wall_time_ns=5_000_000_000,
    )
    network_repeat = _row(
        6,
        syscall="sendto",
        category="network",
        access="send",
        wall_time_ns=6_000_000_000,
    )
    mutation = _row(7, syscall="openat", access="write")
    _append(
        raw,
        workspace_read,
        routine_read,
        failed_probe,
        executed,
        network_first,
        network_repeat,
        mutation,
    )

    index = SyscallIndex(tmp_path)
    behavior = index.query(behavior_only=True, order="asc")
    assert [row["seq"] for row in behavior["items"]] == [1, 4, 5, 7]
    assert behavior["view"] == {
        "mode": "behavior",
        "matching_raw": 7,
        "shown": 4,
        "filtered_or_grouped": 3,
        "rollup_window_seconds": 60,
    }
    assert index.query(order="asc")["total"] == 7
    assert index.density(buckets=4, behavior_only=True)["view"] == "behavior"
    index.close()


def test_syscall_index_pages_two_hundred_thousand_events(tmp_path: Path) -> None:
    raw = tmp_path / "raw" / "os_audit.jsonl"
    raw.parent.mkdir(parents=True)
    with raw.open("w", encoding="utf-8") as output:
        for seq in range(1, 200_001):
            row = {
                "seq": seq,
                "wall_time_ns": seq * 1_000,
                "pid": 1_000 + seq % 64,
                "tid": 1_000 + seq % 64,
                "ppid": 999,
                "comm": "load-worker",
                "syscall": "openat" if seq % 5 else "connect",
                "category": "file" if seq % 5 else "network",
                "access": "read" if seq % 5 else "connect",
                "success": seq % 97 != 0,
                "duration_ns": 1_000,
                "arguments": "payload_omitted=true",
            }
            output.write(json.dumps(row, separators=(",", ":")) + "\n")
    index = SyscallIndex(tmp_path)
    status = index.status()
    assert status["summary"]["total"] == 200_000
    assert status["summary"]["pids"] == 64
    page = index.query(limit=200)
    assert len(page["items"]) == 200
    assert page["total"] == 200_000
    assert page["page"]["has_more"] is True
    next_page = index.query(limit=200, before_seq=page["page"]["next_before_seq"])
    assert next_page["items"][0]["seq"] < page["items"][-1]["seq"]
    index.close()
