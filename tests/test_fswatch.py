from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pytest

from codexscope.fswatch import (
    IN_Q_OVERFLOW,
    IN_UNMOUNT,
    InotifyWorkspaceObserver,
    SCHEMA_VERSION,
    WatchLimitError,
    WorkspaceWatcher,
    inotify_available,
    inotify_unavailable_reason,
)


requires_inotify = pytest.mark.skipif(
    not inotify_available(), reason=inotify_unavailable_reason() or "inotify unavailable"
)


def _wait_for(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for inotify events")


def _has_event(watcher: WorkspaceWatcher, kind: str, path: str) -> bool:
    return any(
        event["operation"] == kind and event["path"] == path for event in watcher.events
    )


def test_availability_probe_has_an_explanation_when_unavailable() -> None:
    assert inotify_available() is (inotify_unavailable_reason() is None)


@requires_inotify
def test_background_concurrent_writes_are_observed(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    callback_events: list[dict[str, object]] = []
    callback_lock = threading.Lock()

    def collect(event) -> None:
        with callback_lock:
            callback_events.append(dict(event))

    with WorkspaceWatcher(workspace, callback=collect) as watcher:
        barrier = threading.Barrier(5)

        def write_file(index: int) -> None:
            barrier.wait()
            (workspace / f"worker-{index}.txt").write_text(
                f"worker {index}\n", encoding="utf-8"
            )

        threads = [threading.Thread(target=write_file, args=(index,)) for index in range(4)]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join()

        _wait_for(
            lambda: all(
                _has_event(watcher, "close_write", f"worker-{index}.txt")
                for index in range(4)
            )
        )

    assert watcher.running is False
    assert watcher.stats.kernel_overflows == 0
    assert {
        event["path"]
        for event in callback_events
        if event["operation"] == "close_write"
    } >= {f"worker-{index}.txt" for index in range(4)}


@requires_inotify
def test_transient_create_delete_and_rename_have_ordered_events(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    with WorkspaceWatcher(workspace) as watcher:
        transient = workspace / "transient.txt"
        transient.write_bytes(b"short lived")
        transient.unlink()

        old = workspace / "old.txt"
        new = workspace / "new.txt"
        old.write_text("rename me", encoding="utf-8")
        os.rename(old, new)

        _wait_for(lambda: _has_event(watcher, "delete", "transient.txt"))
        _wait_for(lambda: _has_event(watcher, "move_to", "new.txt"))

        events = watcher.events

    transient_kinds = [
        event["operation"] for event in events if event["path"] == "transient.txt"
    ]
    assert "create" in transient_kinds
    assert "close_write" in transient_kinds
    assert "delete" in transient_kinds
    assert transient_kinds.index("create") < transient_kinds.index("delete")

    moved_from = next(
        event
        for event in events
        if event["operation"] == "move_from" and event["path"] == "old.txt"
    )
    moved_to = next(
        event
        for event in events
        if event["operation"] == "move_to" and event["path"] == "new.txt"
    )
    assert moved_from["cookie"] != 0
    assert moved_from["cookie"] == moved_to["cookie"]


@requires_inotify
def test_dynamic_directories_are_watched_but_excluded_and_symlink_dirs_are_not(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace / "external-link").symlink_to(outside, target_is_directory=True)
    (workspace / ".cache").mkdir()

    with WorkspaceWatcher(workspace) as watcher:
        nested = workspace / "new" / "deep"
        nested.mkdir(parents=True)
        (nested / "observed.txt").write_text("yes", encoding="utf-8")
        (workspace / ".cache" / "ignored.txt").write_text("no", encoding="utf-8")
        (outside / "outside.txt").write_text("no", encoding="utf-8")

        _wait_for(
            lambda: _has_event(watcher, "close_write", "new/deep/observed.txt")
            or _has_event(watcher, "create", "new/deep/observed.txt")
        )
        time.sleep(0.1)
        events = watcher.events

    paths = {event["path"] for event in events}
    assert "new/deep/observed.txt" in paths
    assert not any(path and path.startswith(".cache/") for path in paths)
    assert "external-link/outside.txt" not in paths


@requires_inotify
def test_jsonl_and_memory_are_bounded_and_stop_is_idempotent(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    jsonl_path = tmp_path / "events.jsonl"
    watcher = WorkspaceWatcher(
        workspace,
        jsonl_path=jsonl_path,
        max_buffered_events=3,
        max_jsonl_bytes=450,
    ).start()

    for index in range(12):
        (workspace / f"file-{index}.txt").write_text("payload", encoding="utf-8")
    _wait_for(lambda: watcher.stats.events_emitted >= 12)
    watcher.stop()
    watcher.stop()

    assert len(watcher.events) <= 3
    assert watcher.stats.buffer_dropped > 0
    assert watcher.stats.jsonl_dropped > 0
    assert jsonl_path.stat().st_size <= 450
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        assert isinstance(json.loads(line), dict)
    with pytest.raises(RuntimeError, match="only be started once"):
        watcher.start()


@requires_inotify
def test_configured_watch_limit_is_an_explicit_startup_error(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    (workspace / "nested").mkdir(parents=True)
    watcher = WorkspaceWatcher(workspace, max_watches=1)

    with pytest.raises(WatchLimitError, match="configured watch limit"):
        watcher.start()
    assert watcher.running is False
    assert watcher.stats.watch_limit_errors == 1
    assert watcher.events[-1]["operation"] == "watch_limit"


@requires_inotify
def test_stable_observer_schema_and_close_stats(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = tmp_path / "filesystem.jsonl"
    observer = InotifyWorkspaceObserver(workspace, output, max_events=20).start()
    (workspace / "row.txt").write_text("row", encoding="utf-8")
    _wait_for(lambda: _has_event(observer, "close_write", "row.txt"))

    stats = observer.close()
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    row = next(item for item in rows if item["operation"] == "close_write")
    assert stats.events_emitted >= 1
    assert row.keys() >= {
        "schema_version",
        "seq",
        "backend",
        "monotonic_ns",
        "wall_time_ns",
        "operation",
        "path",
        "is_dir",
        "mask",
        "cookie",
    }
    assert row["schema_version"] == SCHEMA_VERSION
    assert row["backend"] == "linux_inotify"
    assert output.stat().st_mode & 0o777 == 0o600


@requires_inotify
def test_on_event_is_safe_and_overflow_is_an_explicit_row(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    seen: list[dict[str, object]] = []

    def notification(row: dict[str, object]) -> None:
        seen.append(row)
        if row["operation"] == "create":
            raise RuntimeError("notification failure")

    observer = InotifyWorkspaceObserver(workspace, on_event=notification).start()
    (workspace / "event.txt").write_text("event", encoding="utf-8")
    _wait_for(lambda: _has_event(observer, "close_write", "event.txt"))
    # A real overflow is difficult to trigger deterministically in a unit
    # test; exercise the same parsed-record path used by the reader thread.
    observer._handle_record(-1, IN_Q_OVERFLOW, 0, "")
    stats = observer.close()

    assert any(row["operation"] == "queue_overflow" for row in seen)
    assert stats.kernel_overflows == 1
    assert stats.callback_errors >= 1
    assert "notification failure" in (stats.last_error or "")


@requires_inotify
def test_jsonl_inside_workspace_does_not_observe_itself_forever(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = workspace / "trace" / "filesystem.jsonl"
    observer = InotifyWorkspaceObserver(workspace, output, max_events=100).start()
    (workspace / "actual.txt").write_text("actual", encoding="utf-8")
    _wait_for(lambda: _has_event(observer, "close_write", "actual.txt"))
    first_count = observer.stats.events_emitted
    time.sleep(0.1)
    stats = observer.close()

    assert stats.events_emitted == first_count
    assert not any(row["path"] == "trace/filesystem.jsonl" for row in observer.events)


@requires_inotify
def test_observer_bounds_callbacks_and_emits_one_loss_marker(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = tmp_path / "filesystem.jsonl"
    seen: list[dict[str, object]] = []
    observer = InotifyWorkspaceObserver(
        workspace,
        output,
        max_events=3,
        on_event=seen.append,
    ).start()

    for index in range(8):
        (workspace / f"storm-{index}.txt").write_text("storm", encoding="utf-8")
    _wait_for(lambda: any(row["operation"] == "limit_reached" for row in seen))
    _wait_for(lambda: observer.stats.callback_dropped > 1)
    stats = observer.close()

    ordinary = [row for row in seen if row["operation"] != "limit_reached"]
    markers = [row for row in seen if row["operation"] == "limit_reached"]
    assert len(ordinary) == 3
    assert len(markers) == 1
    assert markers[0]["synthetic"] is True
    assert markers[0]["loss_scope"] == "callback"
    assert stats.callback_events == 3
    assert stats.callback_dropped > 0
    assert stats.callback_limit_markers == 1
    assert stats.callback_limit_reached is True

    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len([row for row in rows if row["operation"] != "limit_reached"]) == 3
    assert len([row for row in rows if row["operation"] == "limit_reached"]) == 1


@requires_inotify
def test_generic_watcher_callbacks_remain_unbounded_by_jsonl_limit(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = tmp_path / "filesystem.jsonl"
    seen: list[dict[str, object]] = []
    watcher = WorkspaceWatcher(
        workspace,
        callback=seen.append,
        jsonl_path=output,
        max_jsonl_events=1,
    ).start()
    (workspace / "one.txt").write_text("one", encoding="utf-8")
    (workspace / "two.txt").write_text("two", encoding="utf-8")
    _wait_for(lambda: len(seen) >= 4)
    stats = watcher.close()

    assert len(seen) > 1
    assert stats.callback_events == len(seen)
    assert stats.callback_dropped == 0
    assert stats.callback_limit_markers == 0
    assert stats.callback_limit_reached is False


@requires_inotify
@pytest.mark.parametrize("existing_kind", ["regular", "hardlink", "fifo"])
def test_jsonl_output_refuses_preexisting_targets_without_modifying_them(
    tmp_path: Path,
    existing_kind: str,
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = tmp_path / "filesystem.jsonl"
    victim = tmp_path / "victim.txt"
    original = b"must remain intact"

    if existing_kind == "regular":
        output.write_bytes(original)
    elif existing_kind == "hardlink":
        victim.write_bytes(original)
        os.link(victim, output)
    else:
        os.mkfifo(output)

    watcher = WorkspaceWatcher(workspace, jsonl_path=output)
    with pytest.raises(FileExistsError):
        watcher.start()
    assert watcher.running is False

    if existing_kind == "regular":
        assert output.read_bytes() == original
    elif existing_kind == "hardlink":
        assert victim.read_bytes() == original
        assert output.read_bytes() == original
        assert output.stat().st_ino == victim.stat().st_ino
    else:
        assert output.is_fifo()


@requires_inotify
def test_secure_recursive_open_rejects_an_intermediate_symlink(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside"
    deep = outside / "deep"
    deep.mkdir(parents=True)
    (deep / "secret.txt").write_text("outside", encoding="utf-8")
    (workspace / "bridge").symlink_to(outside, target_is_directory=True)

    with WorkspaceWatcher(workspace) as watcher:
        watcher._add_tree(workspace / "bridge" / "deep", emit_existing=True)
        (deep / "later.txt").write_text("outside", encoding="utf-8")
        time.sleep(0.1)
        events = watcher.events

    assert workspace / "bridge" / "deep" not in watcher._path_to_wd
    assert not any(
        row["path"] in {"bridge/deep/secret.txt", "bridge/deep/later.txt"}
        for row in events
    )
    assert any(
        row["operation"] == "watch_error" and row["path"] == "bridge/deep"
        for row in events
    )


@requires_inotify
def test_non_utf8_filename_is_escaped_and_marked(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    output = tmp_path / "filesystem.jsonl"
    observer = InotifyWorkspaceObserver(workspace, output, max_events=20).start()

    raw_name = b"invalid-\xff.txt"
    display_name = os.fsdecode(raw_name)
    raw_path = os.path.join(os.fsencode(workspace), raw_name)
    fd = os.open(raw_path, os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        os.write(fd, b"payload")
    finally:
        os.close(fd)
    _wait_for(lambda: _has_event(observer, "close_write", display_name))
    observer.close()

    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    row = next(
        item
        for item in rows
        if item["operation"] == "close_write" and item["path"] == display_name
    )
    assert row["name_encoding_error"] is True


@requires_inotify
def test_unmount_record_emits_diagnostic_before_stopping(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    watcher = WorkspaceWatcher(workspace).start()
    root_wd = watcher._path_to_wd[workspace]

    watcher._handle_record(root_wd, IN_UNMOUNT, 0, "")
    stats = watcher.close(raise_on_error=False)

    assert any(row["operation"] == "unmount" for row in watcher.events)
    assert "unmounted" in (stats.last_error or "")
