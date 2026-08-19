from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILDER = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "lifecycle_hook_showcase"
    / "build_hook_showcase.py"
)


def _event(name: str, timestamp: int, **payload: object) -> dict[str, object]:
    return {
        "schema": "codexscope.hook.v1",
        "source": "hook",
        "hook_event_name": name,
        "session_id": "raw-session-id-must-not-leak",
        "wall_time_ns": timestamp,
        "payload": {
            "hook_event_name": name,
            "session_id": "raw-session-id-must-not-leak",
            "turn_id": "raw-turn-id-must-not-leak",
            "cwd": "/private/absolute/workspace",
            **payload,
        },
    }


def test_hook_showcase_summarizes_pairs_without_leaking_payload_values(
    tmp_path: Path,
) -> None:
    source = tmp_path / "hooks.jsonl"
    rows = [
        _event("SessionStart", 1_000_000_000, source="startup"),
        _event("UserPromptSubmit", 2_000_000_000, prompt="PROMPT_SUPERSECRET"),
        _event(
            "PreToolUse",
            3_000_000_000,
            tool_name="Bash",
            tool_use_id="raw-tool-id-must-not-leak",
            tool_input={"command": "COMMAND_SUPERSECRET"},
        ),
        _event(
            "PostToolUse",
            3_250_000_000,
            tool_name="Bash",
            tool_use_id="raw-tool-id-must-not-leak",
            tool_input={"command": "COMMAND_SUPERSECRET"},
            tool_response="RESPONSE_SUPERSECRET",
        ),
        _event(
            "PermissionRequest",
            4_000_000_000,
            tool_name="Bash",
            tool_input={"command": "PERMISSION_SUPERSECRET"},
            permission_mode="default",
        ),
        _event(
            "SubagentStart",
            5_000_000_000,
            agent_id="raw-agent-id-must-not-leak",
            agent_type="default",
        ),
        _event(
            "SubagentStop",
            6_000_000_000,
            agent_id="raw-agent-id-must-not-leak",
            agent_type="default",
            last_assistant_message="ASSISTANT_SUPERSECRET",
        ),
        _event("PreCompact", 7_000_000_000, trigger="auto"),
        _event("PostCompact", 8_000_000_000, trigger="auto"),
        _event("Stop", 9_000_000_000, last_assistant_message="STOP_SUPERSECRET"),
    ]
    source.write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    output = tmp_path / "run"

    completed = subprocess.run(
        [
            sys.executable,
            str(BUILDER),
            "--source",
            str(source),
            "--out",
            str(output),
        ],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    cases = json.loads(
        (output / "typical_cases.json").read_text(encoding="utf-8")
    )
    assert summary["overview"]["events"] == len(rows)
    assert summary["tool_pairing"]["complete_pairs"] == 1
    assert summary["tool_pairing"]["complete_ratio_of_pre"] == 1
    assert summary["subagent_pairing"]["complete_pairs"] == 1
    assert summary["compact_pairing"]["complete_pairs"] == 1
    assert summary["privacy"]["payload_content_included"] is False
    assert {case["category"] for case in cases} >= {
        "tool_round_trip",
        "subagent_lifecycle",
        "context_compaction",
        "permission_request",
        "session_lifecycle",
    }
    assert all(case["raw_log"]["contains_full_payload"] is True for case in cases)
    assert all((output / case["raw_log"]["file"]).is_file() for case in cases)

    rendered = "\n".join(
        (output / name).read_text(encoding="utf-8")
        for name in ("summary.json", "typical_cases.json", "summary.md", "timeline.html")
    )
    for secret in (
        "PROMPT_SUPERSECRET",
        "COMMAND_SUPERSECRET",
        "RESPONSE_SUPERSECRET",
        "PERMISSION_SUPERSECRET",
        "ASSISTANT_SUPERSECRET",
        "STOP_SUPERSECRET",
        "raw-session-id-must-not-leak",
        "raw-turn-id-must-not-leak",
        "raw-tool-id-must-not-leak",
        "raw-agent-id-must-not-leak",
        "/private/absolute/workspace",
    ):
        assert secret not in rendered

    raw_rendered = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((output / "raw_cases").glob("*.jsonl"))
    )
    for expected_raw_value in (
        "PROMPT_SUPERSECRET",
        "COMMAND_SUPERSECRET",
        "RESPONSE_SUPERSECRET",
        "PERMISSION_SUPERSECRET",
        "ASSISTANT_SUPERSECRET",
        "STOP_SUPERSECRET",
        "raw-session-id-must-not-leak",
        "raw-turn-id-must-not-leak",
        "raw-tool-id-must-not-leak",
        "raw-agent-id-must-not-leak",
        "/private/absolute/workspace",
    ):
        assert expected_raw_value in raw_rendered

    raw_index = json.loads(
        (output / "raw_cases" / "index.json").read_text(encoding="utf-8")
    )
    assert len(raw_index["cases"]) == len(cases)
    assert all(item["source_line_numbers"] for item in raw_index["cases"])
    source_lines = source.read_bytes().splitlines(keepends=True)
    for item in raw_index["cases"]:
        expected = b"".join(
            source_lines[line_number - 1]
            for line_number in item["source_line_numbers"]
        )
        assert (output / "raw_cases" / item["file"]).read_bytes() == expected
