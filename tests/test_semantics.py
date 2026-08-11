from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from codexscope.align import align_tokens, tokens_from_actions
from codexscope.commands import classify_command
from codexscope.enrich import _test_outcome, enrich_run
from codexscope.snapshots import SnapshotManager
from codexscope.storage import write_jsonl
from codexscope.symbols import SymbolIndex


def _git_repo(path: Path, files: dict[str, str]) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "codexscope@example.test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "CodexScope Test"], cwd=path, check=True)
    for relative, content in files.items():
        target = path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "baseline"], cwd=path, check=True)
    return path


def test_command_actions_take_priority_and_ranges_use_cwd() -> None:
    info = classify_command(
        "cat misleading.py",
        command_actions=[
            {
                "type": "read",
                "command": "tail -n 4 src/demo.py",
                "name": "demo.py",
                "path": "src/demo.py",
            }
        ],
        cwd="/repo/subdir",
    )
    assert info.actions_source == "command_actions"
    assert len(info.reads) == 1
    assert info.reads[0].path == "/repo/subdir/src/demo.py"
    assert info.reads[0].tail_lines == 4
    assert info.reads[0].confidence == 0.98

    cat = classify_command("cat one.py two.py")
    assert [(spec.path, spec.start_line, spec.end_line) for spec in cat.reads] == [
        ("one.py", None, None),
        ("two.py", None, None),
    ]

    assert classify_command(".venv/bin/pytest -q tests/test_demo.py").is_test
    assert classify_command("/opt/venv/bin/python3.11 -m pytest -q").is_test
    assert not classify_command("python3.11 scripts/test_data_generator.py").is_test

    wrapped = classify_command(
        "/usr/bin/zsh -lc \"sed -n '1,40p' calc.py && "
        "python3.11 -m unittest -v test_calc.AddTests.test_add\"",
        command_actions=[
            {
                "type": "unknown",
                "command": "sed -n '1,40p' calc.py && "
                "python3.11 -m unittest -v test_calc.AddTests.test_add",
            }
        ],
        cwd="/repo",
    )
    assert wrapped.is_test
    assert wrapped.test_key == "python -m unittest test_calc.AddTests.test_add"
    assert [(spec.path, spec.start_line, spec.end_line) for spec in wrapped.reads] == [
        ("/repo/calc.py", 1, 40)
    ]


def test_c_and_cpp_declarators_map_function_names_not_parameters(tmp_path: Path) -> None:
    c_file = tmp_path / "sample.c"
    c_file.write_text("int add(int left, int right) { return left + right; }\n", encoding="utf-8")
    cpp_file = tmp_path / "sample.cpp"
    cpp_file.write_text(
        "int ns::Widget::run(int value) const { return value; }\n"
        "Widget::~Widget() {}\n",
        encoding="utf-8",
    )

    assert [symbol.name for symbol in SymbolIndex.from_file(c_file).symbols] == ["add"]
    assert [symbol.name for symbol in SymbolIndex.from_file(cpp_file).symbols] == [
        "ns::Widget::run",
        "Widget::~Widget",
    ]


def test_git_blob_baseline_does_not_follow_symlink_and_hash_scan_finds_writes(tmp_path: Path) -> None:
    outside = tmp_path / "outside-secret.py"
    outside.write_text("SECRET_OUTSIDE_REPOSITORY\n", encoding="utf-8")
    repo = _git_repo(tmp_path / "repo", {"src/main.py": "def old():\n    return 1\n"})
    os.symlink(outside, repo / "linked.py")
    subprocess.run(["git", "add", "linked.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "track safe symlink"], cwd=repo, check=True)
    (repo / ".gitignore").write_text(".pytest_cache/\n", encoding="utf-8")
    subprocess.run(["git", "add", ".gitignore"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "ignore test cache"], cwd=repo, check=True)

    run_dir = tmp_path / "trace"
    manager = SnapshotManager(repo, run_dir)
    manager.capture_baseline()
    assert not (run_dir / "snapshots" / "baseline" / "linked.py").exists()
    baseline_manifest = json.loads((run_dir / "snapshots" / "baseline_manifest.json").read_text())
    linked = next(row for row in baseline_manifest["files"] if row["path"] == "linked.py")
    assert linked["kind"] == "symlink"

    (repo / "src/main.py").write_text("def new():\n    return 2\n", encoding="utf-8")
    (repo / ".pytest_cache").mkdir()
    (repo / ".pytest_cache/cache.py").write_text("ignored = True\n", encoding="utf-8")
    rows = manager.capture_after(
        12,
        {"id": "shell-1", "type": "commandExecution", "command": "python rewrite.py"},
    )
    hashed_after_change = manager.scan_stats["hashed_files"]
    manager.capture_after(13, {"id": "mcp-unchanged", "type": "mcpToolCall"})
    assert manager.scan_stats["hashed_files"] == hashed_after_change
    assert manager.scan_stats["stat_cache_hits"] >= 2
    (repo / "src/main.py").write_text("def old():\n    return 1\n", encoding="utf-8")
    rollback_rows = manager.capture_after(
        14,
        {"id": "shell-rollback", "type": "commandExecution", "command": "git checkout -- src/main.py"},
    )
    manager.close()
    row = next(value for value in rows if value["path"] == "src/main.py")
    rollback = next(value for value in rollback_rows if value["path"] == "src/main.py")
    assert all(value["path"] != ".pytest_cache/cache.py" for value in rows)
    assert row["capture_source"] == "workspace_hash_scan"
    assert row["reported_by_app_server"] is False
    assert row["before_sha256"] != row["after_sha256"]
    assert rollback["after_sha256"] == row["before_sha256"]


def test_enriches_canonical_events_with_reads_hash_writes_transition_and_graph(tmp_path: Path) -> None:
    repo = _git_repo(
        tmp_path / "repo",
        {
            "module.py": (
                "def alpha(value):\n"
                "    return value + 1\n\n"
                "def omega(value):\n"
                "    return value - 1\n"
            )
        },
    )
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    manager = SnapshotManager(repo, run_dir)
    manager.capture_baseline()
    manager.capture_after(10, {"id": "read-1", "type": "commandExecution"})
    manager.capture_after(20, {"id": "test-1", "type": "commandExecution"})
    (repo / "module.py").write_text(
        "def alpha(value):\n"
        "    return value + 2\n\n"
        "def omega(value):\n"
        "    return value - 1\n",
        encoding="utf-8",
    )
    manager.capture_after(30, {"id": "mcp-1", "type": "mcpToolCall"})
    manager.capture_after(40, {"id": "test-2", "type": "commandExecution"})
    manager.close()

    (run_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0", "repo": str(repo), "status": "completed"}),
        encoding="utf-8",
    )
    events = [
        {
            "event_id": "read-event",
            "seq": 1,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "command_execution",
            "status": "completed",
            "cwd": str(repo),
            "item_id": "read-1",
            "thread_id": "thread",
            "turn_id": "turn",
            "operation": "cat module.py",
            "payload": {
                "_source_seq": 10,
                "item": {
                    "id": "read-1",
                    "type": "commandExecution",
                    "command": "cat module.py",
                    "cwd": str(repo),
                    "commandActions": [
                        {"type": "read", "command": "cat module.py", "name": "module.py", "path": str(repo / "module.py")}
                    ],
                },
            },
        },
        {
            "event_id": "test-before",
            "seq": 2,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "command_execution",
            "status": "failed",
            "exit_code": 1,
            "cwd": str(repo),
            "item_id": "test-1",
            "thread_id": "thread",
            "turn_id": "turn",
            "operation": "pytest tests/test_module.py::test_alpha",
            "payload": {
                "_source_seq": 20,
                "item": {
                    "id": "test-1",
                    "type": "commandExecution",
                    "command": "pytest tests/test_module.py::test_alpha",
                    "cwd": str(repo),
                    "aggregatedOutput": f"{repo / 'module.py'}:2: assertion failed",
                    "commandActions": [],
                },
            },
        },
        {
            "event_id": "mcp-write",
            "seq": 3,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "mcp_tool_call",
            "status": "completed",
            "item_id": "mcp-1",
            "thread_id": "thread",
            "turn_id": "turn",
            "tool": "editor::write",
            "payload": {
                "_source_seq": 30,
                "item": {"id": "mcp-1", "type": "mcpToolCall", "server": "editor", "tool": "write", "arguments": {}},
            },
        },
        {
            "event_id": "test-after",
            "seq": 5,
            "source": "app_server",
            "source_event": "item/completed",
            "action_type": "command_execution",
            "status": "completed",
            "exit_code": 0,
            "cwd": str(repo),
            "item_id": "test-2",
            "thread_id": "thread",
            "turn_id": "turn",
            "operation": "pytest tests/test_module.py::test_alpha",
            "payload": {
                "_source_seq": 40,
                "item": {
                    "id": "test-2",
                    "type": "commandExecution",
                    "command": "pytest tests/test_module.py::test_alpha",
                    "cwd": str(repo),
                    "aggregatedOutput": "1 passed",
                    "commandActions": [],
                },
            },
        },
    ]
    events.insert(
        3,
        {
            "event_id": "post-hook",
            "seq": 4,
            "source": "hook",
            "source_event": "PostToolUse",
            "action_type": "hook_input",
            "status": "completed",
            # Legacy/imported traces may reuse the tool id as item_id.  Such
            # evidence must never steal snapshot rows from the real tool.
            "item_id": "mcp-1",
            "tool_use_id": "mcp-1",
            "thread_id": "thread",
            "turn_id": "turn",
            "hook_event_name": "PostToolUse",
            "payload": {"hook_input": {"tool_use_id": "mcp-1"}},
        },
    )
    write_jsonl(run_dir / "events.jsonl", events)

    enriched = enrich_run(run_dir)
    read = next(action for action in enriched if action["event_id"] == "read-event")
    assert {function["name"] for function in read["read_functions"]} == {"alpha", "omega"}
    write = next(action for action in enriched if action["event_id"] == "mcp-write")
    assert write["affected_files"] == ["module.py"]
    assert {function["name"] for function in write["affected_functions"]} == {"alpha"}
    assert write["workspace_changes"][0]["capture_source"] == "workspace_hash_scan"
    hook = next(action for action in enriched if action["event_id"] == "post-hook")
    assert hook["workspace_changes"] == []
    assert hook["affected_functions"] == []
    after = next(action for action in enriched if action["event_id"] == "test-after")
    assert after["test_transition"]["from"] == "failed"
    assert after["test_transition"]["to"] == "passed"
    assert after["test_transition"]["candidate_changes"][0]["action_id"] == "mcp-write"
    graph = json.loads((run_dir / "provenance_graph.json").read_text())
    assert any(edge["type"] == "FIXES" and edge["source"] == "mcp-write" for edge in graph["edges"])
    assert any(
        edge["type"] == "TRIGGERS"
        and edge["source"] == "test-before"
        and edge["target"] == "mcp-write"
        for edge in graph["edges"]
    )


def test_failed_declared_patch_is_an_attempt_not_a_workspace_write(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path / "repo", {"module.py": "def value():\n    return 1\n"})
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    manager = SnapshotManager(repo, run_dir)
    manager.capture_baseline()
    failed_item = {
        "id": "patch-failed",
        "type": "fileChange",
        "status": "failed",
        "changes": [
            {
                "path": str(repo / "module.py"),
                "kind": {"type": "update"},
                "diff": "@@ -2 +2 @@\n-    return 1\n+    return 2\n",
            }
        ],
    }
    assert manager.capture_after(10, failed_item) == []
    manager.close()
    (run_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0", "repo": str(repo), "status": "failed"}),
        encoding="utf-8",
    )
    write_jsonl(
        run_dir / "events.jsonl",
        [
            {
                "event_id": "patch-failed",
                "seq": 1,
                "source": "app_server",
                "source_event": "item/completed",
                "action_type": "file_change",
                "status": "failed",
                "cwd": str(repo),
                "item_id": "patch-failed",
                "affected_files": [str(repo / "module.py")],
                "payload": {"_source_seq": 10, "item": failed_item},
            }
        ],
    )

    action = enrich_run(run_dir)[0]
    assert action["attempted_files"] == ["module.py"]
    assert action["affected_files"] == []
    assert action["workspace_changes"] == []
    assert action["affected_functions"] == []
    graph = json.loads((run_dir / "provenance_graph.json").read_text())
    assert any(edge["type"] == "ATTEMPTS_WRITE" for edge in graph["edges"])
    assert not any(edge["type"] in {"WRITES", "MODIFIES"} for edge in graph["edges"])
    assert tokens_from_actions([action])[0].label == "ATTEMPT_MODIFY:module.py"


def test_collab_snapshot_is_attributed_to_the_collaboration_item(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path / "repo", {"module.py": "value = 1\n"})
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    manager = SnapshotManager(repo, run_dir)
    manager.capture_baseline()
    (repo / "module.py").write_text("value = 2\n", encoding="utf-8")
    item = {
        "id": "collab-1",
        "type": "collabAgentToolCall",
        "status": "completed",
        "senderThreadId": "main",
        "receiverThreadIds": ["subagent"],
    }
    manager.capture_after(10, item)
    manager.close()
    (run_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "1.2", "repo": str(repo)}),
        encoding="utf-8",
    )
    write_jsonl(
        run_dir / "events.jsonl",
        [
            {
                "event_id": "collab-event",
                "seq": 1,
                "source": "app_server",
                "source_event": "item/completed",
                "action_type": "collab_agent_tool_call",
                "status": "completed",
                "item_id": "collab-1",
                "thread_id": "thread-1",
                "turn_id": "turn-1",
                "payload": {"_source_seq": 10, "item": item},
            }
        ],
    )

    actions = enrich_run(run_dir)
    collab = next(action for action in actions if action["event_id"] == "collab-event")
    assert collab["affected_files"] == ["module.py"]
    assert len(collab["workspace_changes"]) == 1
    assert not any(action["action_type"] == "workspace_reconcile" for action in actions)


def test_final_reconcile_is_not_attributed_to_the_previous_tool(tmp_path: Path) -> None:
    repo = _git_repo(tmp_path / "repo", {"module.py": "value = 1\n"})
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    manager = SnapshotManager(repo, run_dir)
    manager.capture_baseline()
    command_item = {
        "id": "command-1",
        "type": "commandExecution",
        "status": "completed",
        "command": "true",
        "exitCode": 0,
    }
    assert manager.capture_after(10, command_item) == []
    # This edit occurs after the observed command boundary. The final scan can
    # prove that bytes changed, but it cannot claim which actor caused it.
    (repo / "module.py").write_text("value = 2\n", encoding="utf-8")
    manager.close()
    (run_dir / "manifest.json").write_text(
        json.dumps({"schema_version": "1.2", "repo": str(repo)}),
        encoding="utf-8",
    )
    write_jsonl(
        run_dir / "events.jsonl",
        [
            {
                "event_id": "command-event",
                "seq": 1,
                "source": "app_server",
                "source_event": "item/completed",
                "action_type": "command_execution",
                "status": "completed",
                "item_id": "command-1",
                "operation": "true",
                "payload": {"_source_seq": 10, "item": command_item},
            }
        ],
    )

    actions = enrich_run(run_dir)
    command = next(action for action in actions if action["event_id"] == "command-event")
    reconcile = next(
        action for action in actions if action["action_type"] == "workspace_reconcile"
    )
    assert command["affected_files"] == []
    assert command["workspace_changes"] == []
    assert reconcile["actor"] == "workspace_observer"
    assert reconcile["affected_files"] == ["module.py"]
    assert reconcile["anomalies"] == [
        "workspace_change_detected_at_final_reconcile"
    ]
    graph = json.loads((run_dir / "provenance_graph.json").read_text())
    assert any(
        edge["type"] == "OBSERVES_CHANGE"
        and edge["source"] == reconcile["event_id"]
        for edge in graph["edges"]
    )
    assert not any(
        edge["type"] == "WRITES" and edge["source"] == reconcile["event_id"]
        for edge in graph["edges"]
    )


def test_semantic_alignment_is_stable_and_uses_non_matrix_algorithm() -> None:
    def command(event_id: str, cwd: str, operation: str) -> dict:
        return {
            "event_id": event_id,
            "seq": 1,
            "action_type": "command_execution",
            "cwd": cwd,
            "operation": operation,
            "command_family": "cat",
            "status": "completed",
        }

    tokens_a = tokens_from_actions([command("volatile-a", "/tmp/run-a", "cat /tmp/run-a/src/a.py")])
    tokens_b = tokens_from_actions([command("volatile-b", "/tmp/run-b", "cat /tmp/run-b/src/a.py")])
    assert tokens_a[0].signature == tokens_b[0].signature
    result = align_tokens(tokens_a, tokens_b)
    assert result["algorithm"] == "sequence_matcher_v1"
    assert result["first_divergence"] is None

    git_status = tokens_from_actions([command("a", "/repo", "git status")])[0]
    git_diff = tokens_from_actions([command("b", "/repo", "git diff")])[0]
    assert git_status.signature != git_diff.signature


def test_test_outcome_distinguishes_runner_errors_from_test_failures() -> None:
    assert _test_outcome({"exit_code": 0, "output": "OK"}) == "passed"
    assert _test_outcome({"exit_code": 1, "output": "1 failed"}) == "failed"
    assert (
        _test_outcome({"exit_code": 127, "output": "zsh: command not found: python"})
        == "execution_error"
    )
