from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from codexscope.function_trace import (
    FunctionTraceCollector,
    FunctionTraceConfig,
    correlate_function_events,
    copy_c_runtime_files,
    normalize_function_rows,
    read_function_rows,
)
from codexscope.model import CanonicalEvent, EventSource
from codexscope.normalize import normalize_run
from codexscope.provenance import build_provenance
from codexscope.storage import RunLayout, atomic_json_dump, json_load, write_jsonl


def _run_with_collector(
    repo: Path,
    raw: Path,
    mode: str,
    command: list[str],
    *,
    max_calls: int = 1000,
    timeout: float = 30,
    extra_pythonpath: tuple[Path, ...] = (),
    environment_overrides: dict[str, str | None] | None = None,
) -> tuple[subprocess.CompletedProcess[str], dict, list[dict]]:
    config = FunctionTraceConfig(
        mode=mode,
        max_calls_per_process=max_calls,
        max_records_per_run=20_000,
    )
    collector = FunctionTraceCollector.start(raw, config)
    environment = os.environ.copy()
    environment.update(collector.child_environment(repo, run_id="test-run"))
    if extra_pythonpath:
        pythonpath = environment.get("PYTHONPATH", "").split(os.pathsep)
        environment["PYTHONPATH"] = os.pathsep.join(
            (
                pythonpath[0],
                *(os.fspath(path) for path in extra_pythonpath),
                *pythonpath[1:],
            )
        )
    for name, value in (environment_overrides or {}).items():
        if value is None:
            environment.pop(name, None)
        else:
            environment[name] = value
    try:
        result = subprocess.run(
            command,
            cwd=repo,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    finally:
        stats = collector.close()
    rows, parse_stats = read_function_rows(raw)
    assert parse_stats["invalid_records"] == 0
    return result, stats, rows


def _compile_instrumented_c(
    tmp_path: Path,
    source_text: str,
    *,
    name: str,
    extra_flags: tuple[str, ...] = (),
) -> tuple[Path, Path]:
    compiler = shutil.which("gcc") or shutil.which("cc")
    if compiler is None:
        pytest.skip("C compiler is required")
    repo = tmp_path / "repo"
    repo.mkdir()
    source = repo / f"{name}.c"
    binary = repo / name
    source.write_text(source_text.lstrip(), encoding="utf-8")
    runtime_source = copy_c_runtime_files(tmp_path / "runtime")[1]
    result = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-g",
            "-O0",
            "-fno-inline",
            "-finstrument-functions",
            *extra_flags,
            os.fspath(source),
            os.fspath(runtime_source),
            "-ldl",
            "-pthread",
            "-o",
            os.fspath(binary),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return repo, binary


def test_python_profile_captures_real_enter_exit_and_nearest_stack(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    script = repo / "sample.py"
    script.write_text(
        """
SECRET = "must-not-appear-in-runtime-trace"

def inner(value):
    local_secret = SECRET
    return value + len(local_secret)

def outer():
    return inner(2)

print(outer())
""".lstrip(),
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, stats, rows = _run_with_collector(
        repo, raw, "python", [sys.executable, os.fspath(script)]
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().isdigit()
    assert stats["peer_credentials"] is hasattr(socket, "SO_PASSCRED")
    assert stats["written_records"] >= 8
    serialized = raw.read_text(encoding="utf-8")
    assert "must-not-appear-in-runtime-trace" not in serialized
    events = normalize_function_rows(rows, repo)
    by_name = {
        event.executed_functions[0].name: event
        for event in events
        if event.executed_functions
        and event.executed_functions[0].name in {"inner", "outer"}
    }
    assert set(by_name) == {"inner", "outer"}
    assert by_name["inner"].caller_event_id == by_name["outer"].event_id
    assert by_name["inner"].status.value == "completed"
    assert by_name["inner"].duration_ms is not None
    assert by_name["inner"].executed_functions[0].path == "sample.py"
    assert by_name["inner"].process_id is not None
    assert by_name["inner"].runtime_thread_id is not None


@pytest.mark.skipif(not hasattr(os, "fork"), reason="requires os.fork")
def test_python_profile_fork_exec_uses_unique_process_generations(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    second = repo / "after_exec.py"
    second.write_text(
        "def post_exec():\n    return 2\n\npost_exec()\n",
        encoding="utf-8",
    )
    first = repo / "before_exec.py"
    first.write_text(
        f"""
import os
import sys

def pre_exec():
    return 1

pid = os.fork()
if pid == 0:
    pre_exec()
    os.execv(sys.executable, [sys.executable, {os.fspath(second)!r}])
os.waitpid(pid, 0)
""".lstrip(),
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(
        repo, raw, "python", [sys.executable, os.fspath(first)]
    )

    assert result.returncode == 0, result.stderr
    fork_starts = [
        row
        for row in rows
        if row.get("kind") == "process_start" and row.get("fork_child") is True
    ]
    assert len(fork_starts) == 1
    child_pid = fork_starts[0]["peer_pid"]
    exec_starts = [
        row
        for row in rows
        if row.get("kind") == "process_start"
        and row.get("peer_pid") == child_pid
        and row.get("fork_child") is not True
    ]
    assert len(exec_starts) == 1
    assert fork_starts[0]["process_instance_id"] != exec_starts[0][
        "process_instance_id"
    ]

    enter_keys = [
        (
            row.get("process_instance_id"),
            row.get("runtime_thread_id"),
            row.get("activation_id"),
        )
        for row in rows
        if row.get("kind") == "frame_enter"
    ]
    assert len(enter_keys) == len(set(enter_keys))
    events = normalize_function_rows(rows, repo)
    assert len({event.event_id for event in events}) == len(events)
    names = {
        event.executed_functions[0].name
        for event in events
        if event.executed_functions
    }
    assert {"pre_exec", "post_exec"}.issubset(names)


@pytest.mark.parametrize("profile_slot", ["sys", "threading"])
def test_python_profile_preserves_existing_profilers_and_sitecustomize_identity(
    tmp_path: Path, profile_slot: str
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    custom = tmp_path / "custom"
    custom.mkdir()
    installation = (
        "sys.setprofile(existing)"
        if profile_slot == "sys"
        else "threading.setprofile(existing)"
    )
    (custom / "sitecustomize.py").write_text(
        f"""
import sys
import threading

def existing(frame, event, arg):
    return None

{installation}
MODULE_NAME = __name__
MODULE_REGISTERED = sys.modules.get(__name__) is sys.modules.get("sitecustomize")
""".lstrip(),
        encoding="utf-8",
    )
    script = repo / "check_profiles.py"
    script.write_text(
        """
import json
import sitecustomize
import sys
import threading

print(json.dumps({
    "module_name": sitecustomize.MODULE_NAME,
    "module_registered": sitecustomize.MODULE_REGISTERED,
    "sys_existing": sys.getprofile() is sitecustomize.existing,
    "thread_existing": threading.getprofile() is sitecustomize.existing,
}))
""".lstrip(),
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, stats, rows = _run_with_collector(
        repo,
        raw,
        "python",
        [sys.executable, os.fspath(script)],
        extra_pythonpath=(custom,),
    )

    assert result.returncode == 0, result.stderr
    state = json.loads(result.stdout)
    assert state["module_name"] == "sitecustomize"
    assert state["module_registered"] is True
    expected_key = "sys_existing" if profile_slot == "sys" else "thread_existing"
    assert state[expected_key] is True
    assert rows == []
    assert stats["written_records"] == 0


def test_python_profile_install_failure_rolls_back_both_profile_slots(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "sitecustomize.py").write_text(
        """
import sys

_original_setprofile = sys.setprofile

def reject_profile(callback):
    if callback is not None:
        raise RuntimeError("profile installation rejected")
    return _original_setprofile(callback)

sys.setprofile = reject_profile
""".lstrip(),
        encoding="utf-8",
    )
    script = repo / "install_failure.py"
    script.write_text(
        """
import json
import sys
import threading

print(json.dumps({
    "sys_profile": sys.getprofile() is None,
    "thread_profile": threading.getprofile() is None,
}))
""".lstrip(),
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(
        repo,
        raw,
        "python",
        [sys.executable, os.fspath(script)],
        extra_pythonpath=(custom,),
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"sys_profile": True, "thread_profile": True}
    assert [row["kind"] for row in rows] == [
        "process_start",
        "backend_error",
        "process_end",
    ]
    assert rows[1]["stage"] == "profile_install_failed"
    assert rows[1]["error_type"] == "RuntimeError"


def test_python_profile_callback_failure_is_fail_open_and_fully_uninstalls(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    script = repo / "callback_failure.py"
    script.write_text(
        """
import json
import sys
import threading
import _codexscope_function_trace_runtime as runtime

def explode(_code):
    raise ArithmeticError("private detail must not be recorded")

runtime._relative_code = explode

def target_still_runs():
    return 42

value = target_still_runs()
print(json.dumps({
    "value": value,
    "sys_profile": sys.getprofile() is None,
    "thread_profile": threading.getprofile() is None,
}))
""".lstrip(),
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(
        repo, raw, "python", [sys.executable, os.fspath(script)]
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "value": 42,
        "sys_profile": True,
        "thread_profile": True,
    }
    assert sum(row.get("kind") == "backend_error" for row in rows) == 1
    assert sum(row.get("kind") == "process_end" for row in rows) == 1
    error = next(row for row in rows if row.get("kind") == "backend_error")
    assert error["stage"] == "profile_callback_failed"
    assert error["error_type"] == "ArithmeticError"
    assert "private detail" not in raw.read_text(encoding="utf-8")


def test_python_profile_uses_explicit_suppression_not_target_basename(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    script = repo / "hook_collector.py"
    script.write_text(
        "def visible_target():\n    return 7\n\nprint(visible_target())\n",
        encoding="utf-8",
    )

    raw = tmp_path / "raw-visible" / "functions.jsonl"
    result, _stats, rows = _run_with_collector(
        repo,
        raw,
        "python",
        [sys.executable, os.fspath(script)],
        environment_overrides={"CODEXSCOPE_FUNCTION_TRACE_SUPPRESS": None},
    )
    assert result.returncode == 0, result.stderr
    assert any(
        row.get("kind") == "frame_enter" and row.get("qualname") == "visible_target"
        for row in rows
    )

    suppressed_raw = tmp_path / "raw-suppressed" / "functions.jsonl"
    suppressed, stats, suppressed_rows = _run_with_collector(
        repo,
        suppressed_raw,
        "python",
        [sys.executable, os.fspath(script)],
        environment_overrides={"CODEXSCOPE_FUNCTION_TRACE_SUPPRESS": "1"},
    )
    assert suppressed.returncode == 0, suppressed.stderr
    assert suppressed_rows == []
    assert stats["written_records"] == 0


def test_python_profile_resolves_relative_code_against_startup_cwd(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    script = repo / "changes_directory.py"
    script.write_text(
        """
import os

namespace = {}
exec(compile("def late():\\n    return 9\\n", "late.py", "exec"), namespace)
os.chdir(os.path.dirname(os.getcwd()))
print(namespace["late"]())
""".lstrip(),
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(
        repo, raw, "python", [sys.executable, os.fspath(script)]
    )

    assert result.returncode == 0, result.stderr
    late_enter = next(
        row
        for row in rows
        if row.get("kind") == "frame_enter" and row.get("qualname") == "late"
    )
    assert late_enter["path"] == "late.py"


def test_chained_sitecustomize_exception_keeps_standard_error_behavior(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "sitecustomize.py").write_text(
        'raise RuntimeError("sitecustomize-visible-marker")\n',
        encoding="utf-8",
    )
    script = repo / "after_site_error.py"
    script.write_text(
        "def work():\n    return 3\n\nprint(work())\n",
        encoding="utf-8",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(
        repo,
        raw,
        "python",
        [sys.executable, os.fspath(script)],
        extra_pythonpath=(custom,),
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "3"
    assert "sitecustomize-visible-marker" in result.stderr
    assert any(
        row.get("kind") == "frame_enter" and row.get("qualname") == "work"
        for row in rows
    )


def test_chained_sitecustomize_system_exit_is_not_swallowed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    custom = tmp_path / "custom"
    custom.mkdir()
    (custom / "sitecustomize.py").write_text(
        'raise SystemExit("sitecustomize-system-exit")\n',
        encoding="utf-8",
    )
    script = repo / "must_not_run.py"
    script.write_text('print("TARGET_RAN")\n', encoding="utf-8")
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, _rows = _run_with_collector(
        repo,
        raw,
        "python",
        [sys.executable, os.fspath(script)],
        extra_pythonpath=(custom,),
    )

    assert result.returncode != 0
    assert "TARGET_RAN" not in result.stdout
    assert "sitecustomize-system-exit" in result.stderr


def test_c_finstrument_runtime_captures_and_symbolizes_nested_calls(tmp_path: Path) -> None:
    compiler = shutil.which("gcc") or shutil.which("cc")
    if compiler is None or shutil.which("addr2line") is None:
        pytest.skip("C compiler and addr2line are required")
    repo = tmp_path / "repo"
    repo.mkdir()
    runtime_dir = tmp_path / "runtime"
    runtime_source = copy_c_runtime_files(runtime_dir)[1]
    source = repo / "sample.c"
    binary = repo / "sample"
    source.write_text(
        """
#include <stdio.h>

__attribute__((noinline)) static int inner(int value) { return value + 1; }
__attribute__((noinline)) static int outer(int value) { return inner(value) * 2; }
int main(void) { printf("%d\\n", outer(20)); return 0; }
""".lstrip(),
        encoding="utf-8",
    )
    compile_result = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-g",
            "-O0",
            "-fno-inline",
            "-finstrument-functions",
            os.fspath(source),
            os.fspath(runtime_source),
            "-ldl",
            "-pthread",
            "-o",
            os.fspath(binary),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert compile_result.returncode == 0, compile_result.stderr

    raw = tmp_path / "raw" / "functions.jsonl"
    result, _stats, rows = _run_with_collector(repo, raw, "c", [os.fspath(binary)])

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "42"
    events = normalize_function_rows(rows, repo)
    by_name = {
        event.executed_functions[0].name: event
        for event in events
        if event.executed_functions
    }
    assert {"main", "outer", "inner"}.issubset(by_name)
    assert by_name["inner"].caller_event_id == by_name["outer"].event_id
    assert by_name["outer"].caller_event_id == by_name["main"].event_id
    assert by_name["inner"].executed_functions[0].path == "sample.c"
    assert by_name["inner"].executed_functions[0].evidence == "addr2line"

    inner_call_id = by_name["inner"].call_id
    observed_enter = next(
        row
        for row in rows
        if row.get("kind") == "frame_enter"
        and row.get("activation_id") == inner_call_id
    )
    observed_exit = next(
        row
        for row in rows
        if row.get("kind") == "frame_exit"
        and row.get("activation_id") == inner_call_id
    )
    stale_enter = dict(
        observed_enter,
        activation_id="stale-build",
        caller_activation_id=None,
        collector_seq=1,
        module_inode=int(observed_enter["module_inode"]) + 1,
    )
    stale_exit = dict(
        observed_exit,
        activation_id="stale-build",
        caller_activation_id=None,
        collector_seq=2,
        module_inode=int(observed_exit["module_inode"]) + 1,
    )
    current_enter = dict(
        observed_enter,
        activation_id="current-build",
        caller_activation_id=None,
        collector_seq=3,
    )
    current_exit = dict(
        observed_exit,
        activation_id="current-build",
        caller_activation_id=None,
        collector_seq=4,
    )
    identity_events = normalize_function_rows(
        [stale_enter, stale_exit, current_enter, current_exit], repo
    )
    by_call_id = {event.call_id: event for event in identity_events}
    assert "runtime_module_identity_mismatch" in by_call_id["stale-build"].anomalies
    assert by_call_id["stale-build"].executed_functions[0].evidence != "addr2line"
    assert by_call_id["current-build"].executed_functions[0].evidence == "addr2line"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF-specific")
def test_c_non_pie_symbolization_uses_the_executable_address(tmp_path: Path) -> None:
    if shutil.which("addr2line") is None:
        pytest.skip("addr2line is required")
    repo, binary = _compile_instrumented_c(
        tmp_path,
        """
__attribute__((noinline)) static int leaf(void) { return 7; }
int main(void) { return leaf() == 7 ? 0 : 1; }
""",
        name="non_pie_probe",
        extra_flags=("-no-pie",),
    )
    header = binary.read_bytes()[:20]
    assert header[:4] == b"\x7fELF"
    byteorder = "little" if header[5] == 1 else "big"
    assert int.from_bytes(header[16:18], byteorder) == 2  # ET_EXEC
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(repo, raw, "c", [os.fspath(binary)])

    assert result.returncode == 0, result.stderr
    events = normalize_function_rows(rows, repo)
    leaf = next(
        event
        for event in events
        if event.executed_functions and event.executed_functions[0].name == "leaf"
    )
    assert leaf.executed_functions[0].evidence == "addr2line"


def test_c_runtime_preserves_errno_when_trace_socket_is_backpressured(
    tmp_path: Path,
) -> None:
    repo, binary = _compile_instrumented_c(
        tmp_path,
        """
#include <errno.h>
#include <stdio.h>

__attribute__((noinline)) static int leaf(int value) { return value + 1; }

int main(void) {
    for (int index = 0; index < 5000; ++index) {
        errno = EDOM;
        (void)leaf(index);
        if (errno != EDOM) {
            printf("changed:%d\\n", errno);
            return 9;
        }
    }
    puts("preserved");
    return 0;
}
""",
        name="errno_probe",
    )
    socket_path = tmp_path / "backpressure.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
        receiver.bind(os.fspath(socket_path))
        environment = os.environ.copy()
        environment.update(
            {
                "CODEXSCOPE_FUNCTION_TRACE": "c",
                "CODEXSCOPE_FUNCTION_SOCKET": os.fspath(socket_path),
                "CODEXSCOPE_FUNCTION_ROOT": os.fspath(repo),
                "CODEXSCOPE_FUNCTION_MAX_CALLS": "20000",
            }
        )
        result = subprocess.run(
            [os.fspath(binary)],
            cwd=repo,
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
        )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == "preserved"


def test_c_runtime_guard_prevents_instrumented_libc_interposition_reentry(
    tmp_path: Path,
) -> None:
    if not sys.platform.startswith("linux"):
        pytest.skip("clock_gettime syscall interposition probe is Linux-specific")
    repo, binary = _compile_instrumented_c(
        tmp_path,
        """
#define _GNU_SOURCE 1
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

int clock_gettime(clockid_t clock_id, struct timespec *value) {
    return (int)syscall(SYS_clock_gettime, clock_id, value);
}

int main(void) { return 0; }
""",
        name="reentry_probe",
    )
    raw = tmp_path / "raw" / "functions.jsonl"

    result, _stats, rows = _run_with_collector(
        repo,
        raw,
        "c",
        [os.fspath(binary)],
        max_calls=100,
        timeout=3,
    )

    assert result.returncode == 0, result.stderr
    events = normalize_function_rows(rows, repo)
    assert any(
        event.executed_functions and event.executed_functions[0].name == "main"
        for event in events
    )


def test_runtime_reader_quarantines_bad_lines_without_losing_valid_records(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "functions.jsonl"
    valid = {
        "schema": "codexscope.function_trace.v1",
        "kind": "process_start",
    }
    raw.write_text(
        json.dumps(valid)
        + "\n{truncated\n"
        + json.dumps({"schema": "future.v2", "kind": "process_start"})
        + "\n",
        encoding="utf-8",
    )

    rows, stats = read_function_rows(raw)

    assert rows == [valid]
    assert stats["valid_records"] == 1
    assert stats["invalid_records"] == 1
    assert stats["unsupported_schema_records"] == 1


def test_duplicate_runtime_activation_identity_keeps_unique_event_ids(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("def work():\n    return 1\n", encoding="utf-8")
    common = {
        "schema": "codexscope.function_trace.v1",
        "backend": "python_profile",
        "language": "python",
        "process_instance_id": "instance",
        "runtime_thread_id": 7,
        "activation_id": "duplicate",
        "path": "a.py",
        "qualname": "work",
        "first_line": 1,
    }
    rows = [
        {**common, "kind": "frame_enter", "collector_seq": 1, "monotonic_ns": 1},
        {**common, "kind": "frame_enter", "collector_seq": 2, "monotonic_ns": 2},
        {**common, "kind": "frame_exit", "collector_seq": 3, "monotonic_ns": 3},
    ]

    events = normalize_function_rows(rows, repo)

    assert len(events) == 2
    assert len({event.event_id for event in events}) == 2
    assert any(
        "runtime_activation_identity_duplicate" in event.anomalies
        for event in events
    )


def test_function_trace_config_rejects_values_the_runtime_cannot_honor() -> None:
    with pytest.raises(ValueError, match="cannot exceed"):
        FunctionTraceConfig(mode="python", max_calls_per_process=10_000_001)
    with pytest.raises(TypeError, match="must be an integer"):
        FunctionTraceConfig(mode="python", max_calls_per_process=1.5)  # type: ignore[arg-type]


def test_collector_close_is_bounded_while_a_sender_keeps_writing(
    tmp_path: Path,
) -> None:
    raw = tmp_path / "raw" / "functions.jsonl"
    collector = FunctionTraceCollector.start(
        raw,
        FunctionTraceConfig(
            mode="python", max_records_per_run=10, max_bytes_per_run=64 * 1024
        ),
    )
    stop_sender = threading.Event()
    sender_ready = threading.Event()
    payload = json.dumps(
        {
            "schema": "codexscope.function_trace.v1",
            "kind": "process_start",
            "pid": os.getpid(),
            "process_instance_id": "sender-controlled-instance",
        }
    ).encode()

    def send_until_closed() -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
            sender.setblocking(False)
            sender.connect(os.fspath(collector.socket_path))
            sender_ready.set()
            while not stop_sender.is_set():
                try:
                    sender.send(payload)
                except (BlockingIOError, OSError):
                    break

    sender_thread = threading.Thread(target=send_until_closed)
    sender_thread.start()
    assert sender_ready.wait(timeout=2)
    time.sleep(0.02)
    started = time.monotonic()
    stats = collector.close()
    elapsed = time.monotonic() - started
    stop_sender.set()
    sender_thread.join(timeout=2)

    assert elapsed < 2.0
    assert not sender_thread.is_alive()
    assert not any(
        "did not stop" in str(error.get("message"))
        for error in stats["receiver_errors"]
    )


def test_runtime_graph_uses_executes_calls_and_correlation_not_modifies() -> None:
    command = CanonicalEvent(
        event_id="item:command",
        seq=1,
        source=EventSource.APP_SERVER,
        source_event="item/completed",
        action_type="command_execution",
        process_handle="opaque-command-handle",
        timestamp_start_ns=100,
        timestamp_end_ns=1000,
    )
    rows = [
        {
            "schema": "codexscope.function_trace.v1",
            "kind": "frame_enter",
            "backend": "python_profile",
            "language": "python",
            "peer_pid": 321,
            "process_instance_id": "321:1",
            "runtime_thread_id": 10,
            "activation_id": "outer",
            "path": "a.py",
            "qualname": "outer",
            "first_line": 1,
            "monotonic_ns": 200,
            "wall_time_ns": 200,
            "collector_seq": 1,
        },
        {
            "schema": "codexscope.function_trace.v1",
            "kind": "frame_enter",
            "backend": "python_profile",
            "language": "python",
            "peer_pid": 321,
            "process_instance_id": "321:1",
            "runtime_thread_id": 10,
            "activation_id": "inner",
            "caller_activation_id": "outer",
            "path": "a.py",
            "qualname": "inner",
            "first_line": 2,
            "monotonic_ns": 300,
            "wall_time_ns": 300,
            "collector_seq": 2,
        },
        {
            "schema": "codexscope.function_trace.v1",
            "kind": "frame_exit",
            "backend": "python_profile",
            "language": "python",
            "peer_pid": 321,
            "process_instance_id": "321:1",
            "runtime_thread_id": 10,
            "activation_id": "inner",
            "path": "a.py",
            "qualname": "inner",
            "first_line": 2,
            "monotonic_ns": 400,
            "wall_time_ns": 400,
            "collector_seq": 3,
        },
        {
            "schema": "codexscope.function_trace.v1",
            "kind": "frame_exit",
            "backend": "python_profile",
            "language": "python",
            "peer_pid": 321,
            "process_instance_id": "321:1",
            "runtime_thread_id": 10,
            "activation_id": "outer",
            "path": "a.py",
            "qualname": "outer",
            "first_line": 1,
            "monotonic_ns": 500,
            "wall_time_ns": 500,
            "collector_seq": 4,
        },
    ]
    functions = normalize_function_rows(rows, Path.cwd())
    correlation = correlate_function_events([command, *functions])
    graph = build_provenance([command.as_dict(), *(event.as_dict() for event in functions)])
    edge_types = {edge["type"] for edge in graph["edges"]}

    assert correlation["matched_to_commands"] == 2
    assert {"EXECUTES", "CALLS", "CORRELATES_WITH"}.issubset(edge_types)
    assert "RESOLVES_TO" not in edge_types
    assert "MODIFIES" not in edge_types


def test_normalize_run_merges_runtime_calls_by_unique_time_window(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("def work():\n    return 1\n", encoding="utf-8")
    layout = RunLayout.create(tmp_path / "run", repo=repo)
    atomic_json_dump(
        layout.manifest,
        {"schema_version": "1.0", "repo": str(repo), "status": "completed"},
    )
    write_jsonl(
        layout.appserver_raw,
        [
            {
                "seq": 1,
                "direction": "server_to_client",
                "mono_ns": 100,
                "wall_time_ns": 100,
                "message": {
                    "method": "item/started",
                    "params": {
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "item": {
                            "id": "command-1",
                            "type": "commandExecution",
                            "command": "python a.py",
                            "processId": "connection-7",
                            "status": "inProgress",
                        },
                    },
                },
            },
            {
                "seq": 2,
                "direction": "server_to_client",
                "mono_ns": 900,
                "wall_time_ns": 900,
                "message": {
                    "method": "item/completed",
                    "params": {
                        "threadId": "thread-1",
                        "turnId": "turn-1",
                        "item": {
                            "id": "command-1",
                            "type": "commandExecution",
                            "command": "python a.py",
                            "processId": "connection-7",
                            "status": "completed",
                            "exitCode": 0,
                        },
                    },
                },
            },
        ],
    )
    function_rows = [
        {
            "schema": "codexscope.function_trace.v1",
            "kind": kind,
            "backend": "python_profile",
            "language": "python",
            "peer_pid": 444,
            "peer_credentials_verified": True,
            "process_instance_id": "444:1",
            "runtime_thread_id": 445,
            "activation_id": "call-1",
            "path": "a.py",
            "qualname": "work",
            "first_line": 1,
            "monotonic_ns": timestamp,
            "wall_time_ns": timestamp,
            "collector_seq": index,
        }
        for index, (kind, timestamp) in enumerate(
            (("frame_enter", 200), ("frame_exit", 800)), start=1
        )
    ]
    write_jsonl(layout.functions_raw, function_rows)

    rows = normalize_run(layout.root)

    command = next(row for row in rows if row["action_type"] == "command_execution")
    function = next(row for row in rows if row["action_type"] == "function_call")
    assert command["process_handle"] == "connection-7"
    assert function["related_event_id"] == command["event_id"]
    assert function["correlation_confidence"] == 0.75
    assert function["correlation_kind"] == "runtime_to_command_temporal"
    assert function["thread_id"] == "thread-1"
    summary = json_load(layout.root / "normalization_summary.json")
    assert summary["schema_version"] == "1.2"
    assert summary["function_trace"]["correlation"]["matched_to_commands"] == 1


def test_runtime_command_correlation_never_treats_process_handle_as_pid() -> None:
    command = CanonicalEvent(
        event_id="command",
        seq=1,
        source=EventSource.APP_SERVER,
        source_event="item/completed",
        action_type="command_execution",
        process_handle="321",
        timestamp_start_ns=100,
        timestamp_end_ns=200,
    )
    function = CanonicalEvent(
        event_id="function",
        seq=2,
        source=EventSource.RUNTIME,
        source_event="python_profile",
        action_type="function_call",
        process_id=321,
        process_id_verified=True,
        timestamp_start_ns=1_000_000_000,
        timestamp_end_ns=1_000_000_100,
    )

    summary = correlate_function_events([command, function])

    assert summary["matched_to_commands"] == 0
    assert function.related_event_id is None


def test_runtime_command_correlation_leaves_overlapping_windows_ambiguous() -> None:
    commands = [
        CanonicalEvent(
            event_id=f"command-{index}",
            seq=index,
            source=EventSource.APP_SERVER,
            source_event="item/completed",
            action_type="command_execution",
            timestamp_start_ns=100,
            timestamp_end_ns=500,
        )
        for index in (1, 2)
    ]
    function = CanonicalEvent(
        event_id="function",
        seq=3,
        source=EventSource.RUNTIME,
        source_event="python_profile",
        action_type="function_call",
        timestamp_start_ns=200,
        timestamp_end_ns=300,
    )

    summary = correlate_function_events([*commands, function])

    assert summary["ambiguous_command_matches"] == 1
    assert function.related_event_id is None
    assert "runtime_command_correlation_ambiguous" in function.anomalies


def test_runtime_command_correlation_rejects_invalid_clock_ranges() -> None:
    command = CanonicalEvent(
        event_id="command",
        seq=1,
        source=EventSource.APP_SERVER,
        source_event="item/completed",
        action_type="command_execution",
        timestamp_start_ns=100,
        timestamp_end_ns=500,
    )
    function = CanonicalEvent(
        event_id="function",
        seq=2,
        source=EventSource.RUNTIME,
        source_event="python_profile",
        action_type="function_call",
        timestamp_start_ns=300,
        timestamp_end_ns=200,
    )

    summary = correlate_function_events([command, function])

    assert summary["matched_to_commands"] == 0
    assert function.related_event_id is None


def test_unverified_runtime_rows_cannot_assert_kernel_ancestry(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("def work():\n    return 1\n", encoding="utf-8")
    common = {
        "schema": "codexscope.function_trace.v1",
        "backend": "python_profile",
        "language": "python",
        "pid": "bad-pid",
        "ppid": 41,
        "peer_pid": 999,
        "peer_ppid": 998,
        "peer_ancestor_pids": [997, 996],
        "peer_credentials_verified": False,
        "process_instance_id": "instance",
        "runtime_thread_id": "7",
        "activation_id": "activation",
        "path": "a.py",
        "qualname": "work",
        "first_line": "not-a-line",
        "monotonic_ns": "not-a-clock",
        "collector_seq": "not-a-sequence",
    }

    events = normalize_function_rows(
        [
            {**common, "kind": "frame_enter"},
            {**common, "kind": "frame_exit"},
        ],
        repo,
    )

    assert len(events) == 1
    event = events[0]
    assert event.process_id is None
    assert event.process_id_verified is False
    assert event.parent_process_id == 41
    assert event.ancestor_process_ids == []
    assert event.timestamp_start_ns == 0
