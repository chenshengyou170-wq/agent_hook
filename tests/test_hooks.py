from __future__ import annotations

import importlib.resources
import io
import json
import multiprocessing
import os
import stat
from pathlib import Path

from codexscope.hook_collector import (
    INCLUDE_SENSITIVE_ENV,
    MAX_OUTPUT_BYTES,
    collect_once,
    main,
)
from codexscope.redaction import REDACTED, RedactionLimits, redact_event
from codexscope.storage import iter_jsonl


def _append_worker(path: str, worker: int, count: int) -> None:
    for index in range(count):
        collect_once(
            Path(path),
            {
                "session_id": f"session-{worker}",
                "turn_id": f"turn-{index}",
                "hook_event_name": "PreToolUse",
                "tool_input": {"command": f"printf worker-{worker}-{index}"},
            },
        )


def test_hook_templates_suppress_runtime_tracing_of_the_collector() -> None:
    packaged = (
        importlib.resources.files("codexscope")
        .joinpath("templates/hooks.toml.example")
        .read_text(encoding="utf-8")
    )
    source = (Path(__file__).parents[1] / "config/hooks.toml.example").read_text(
        encoding="utf-8"
    )

    for template in (packaged, source):
        commands = [
            line for line in template.splitlines() if line.startswith("command = ")
        ]
        assert commands
        assert all(
            "CODEXSCOPE_FUNCTION_TRACE_SUPPRESS=1" in command
            for command in commands
        )
        assert "CODEXSCOPE_INCLUDE_SENSITIVE=1" in template


def test_recursive_redaction_and_bounds() -> None:
    # Assemble credential-shaped fixtures at runtime so repository secret
    # scanners do not mistake inert redaction samples for live credentials.
    openai_like = "sk-" + "abcdefghijklmnopqrstuvwxyz"
    github_like = "ghp_" + "abcdefghijklmnopqrstuvwxyz"
    value = {
        "session_id": "session-1",
        "authorization": "Bearer top-secret",
        "nested": {
            "apiKey": openai_like,
            "text": (
                "Authorization: Bearer abc.def-ghi\n"
                "url=https://alice:hunter2@example.test/a "
                f"token=visible-secret {github_like}"
            ),
        },
        "long": "x" * 200,
        "many": list(range(20)),
    }
    result = redact_event(
        value,
        limits=RedactionLimits(max_string_bytes=40, max_list_items=3),
    )
    serialized = json.dumps(result)

    assert result["session_id"] == "session-1"
    assert result["authorization"] == REDACTED
    assert result["nested"]["apiKey"] == REDACTED
    assert "hunter2" not in serialized
    assert "visible-secret" not in serialized
    assert github_like not in serialized
    assert len(result["many"]) == 4
    assert "TRUNCATED" in result["long"]


def test_token_usage_counters_survive_while_nested_credentials_are_redacted() -> None:
    usage = {
        "last": {
            "cachedInputTokens": 11,
            "inputTokens": 23,
            "outputTokens": 7,
            "reasoningOutputTokens": 3,
            "totalTokens": 30,
        },
        "total": {
            "cachedInputTokens": 101,
            "inputTokens": 230,
            "outputTokens": 70,
            "reasoningOutputTokens": 30,
            "totalTokens": 300,
        },
        "modelContextWindow": 200_000,
        "accessToken": "must-not-survive",
        "auth_token": "must-not-survive-either",
        "input_tokens": "not-a-counter-and-must-not-survive",
    }

    result = redact_event(
        {
            "tokenUsage": usage,
            "access_token": "outer-secret",
            "authToken": "outer-secret-too",
            # A scalar with the safe container name is not valid protocol data
            # and must not turn into a credential-smuggling escape hatch.
            "token_usage": "scalar-secret",
        }
    )

    assert result["tokenUsage"]["last"]["inputTokens"] == 23
    assert result["tokenUsage"]["last"]["cachedInputTokens"] == 11
    assert result["tokenUsage"]["last"]["reasoningOutputTokens"] == 3
    assert result["tokenUsage"]["total"]["totalTokens"] == 300
    assert result["tokenUsage"]["modelContextWindow"] == 200_000
    assert result["tokenUsage"]["accessToken"] == REDACTED
    assert result["tokenUsage"]["auth_token"] == REDACTED
    assert result["tokenUsage"]["input_tokens"] == REDACTED
    assert result["access_token"] == REDACTED
    assert result["authToken"] == REDACTED
    assert result["token_usage"] == REDACTED


def test_collector_is_quiet_preserves_ids_and_secures_spool(tmp_path: Path, capsys) -> None:
    spool = tmp_path / "private" / "hooks.jsonl"
    payload = {
        "session_id": "session-1",
        "turn_id": "turn-2",
        "hook_event_name": "PostToolUse",
        "tool_use_id": "tool-7",
        "source": "startup",
        "tool_response": {"password": "never-write-this"},
    }
    status = main(["--out", str(spool)], stdin=io.StringIO(json.dumps(payload)))

    assert status == 0
    assert capsys.readouterr().out == ""
    rows = list(iter_jsonl(spool))
    assert len(rows) == 1
    assert rows[0]["schema"] == "codexscope.hook.v1"
    assert rows[0]["source"] == "hook"
    assert rows[0]["session_id"] == "session-1"
    assert rows[0]["turn_id"] == "turn-2"
    assert rows[0]["hook_event_name"] == "PostToolUse"
    assert rows[0]["tool_use_id"] == "tool-7"
    assert rows[0]["payload"]["source"] == "startup"
    assert rows[0]["payload"]["tool_response"]["password"] == REDACTED
    assert isinstance(rows[0]["wall_time_ns"], int)
    assert isinstance(rows[0]["monotonic_ns"], int)
    assert stat.S_IMODE(spool.stat().st_mode) == 0o600
    assert stat.S_IMODE(spool.parent.stat().st_mode) == 0o700
    assert spool.stat().st_size <= MAX_OUTPUT_BYTES


def test_hook_conversation_text_is_omitted_unless_environment_opts_in(
    tmp_path: Path, monkeypatch
) -> None:
    payload = {
        "session_id": "session-private",
        "hook_event_name": "UserPromptSubmit",
        "prompt": "private user prompt",
        "nested": {
            "last_assistant_message": "private assistant message",
            "systemMessage": "private system message",
        },
        "structured_prompt": {
            "role": "user",
            "content": [{"type": "text", "text": "private structured text"}],
        },
        "tool_input": {"command": "printf retained-tool-command"},
    }
    default_spool = tmp_path / "default.jsonl"
    monkeypatch.delenv(INCLUDE_SENSITIVE_ENV, raising=False)

    assert (
        main(
            ["--out", str(default_spool)],
            stdin=io.StringIO(json.dumps(payload)),
        )
        == 0
    )
    default_payload = next(iter_jsonl(default_spool))["payload"]
    serialized = json.dumps(default_payload, ensure_ascii=False)
    for text in (
        "private user prompt",
        "private assistant message",
        "private system message",
        "private structured text",
    ):
        assert text not in serialized
    assert default_payload["prompt"] == "[OMITTED]"
    assert len(default_payload["prompt_sha256"]) == 64
    assert default_payload["prompt_length"] == len("private user prompt")
    assert default_payload["nested"]["last_assistant_message"] == "[OMITTED]"
    assert default_payload["structured_prompt"]["content"][0]["text"] == "[OMITTED]"
    assert default_payload["tool_input"]["command"] == "printf retained-tool-command"

    opted_in_spool = tmp_path / "opted-in.jsonl"
    monkeypatch.setenv(INCLUDE_SENSITIVE_ENV, "1")
    assert (
        main(
            ["--out", str(opted_in_spool)],
            stdin=io.StringIO(json.dumps(payload)),
        )
        == 0
    )
    opted_in = next(iter_jsonl(opted_in_spool))["payload"]
    assert opted_in["prompt"] == "private user prompt"
    assert opted_in["nested"]["last_assistant_message"] == "private assistant message"
    assert opted_in["structured_prompt"]["content"][0]["text"] == "private structured text"


def test_tool_use_id_survives_a_tight_top_level_redaction_budget() -> None:
    payload = {f"noise_{index}": index for index in range(20)}
    payload["tool_use_id"] = "tool-correlation-id"

    result = redact_event(
        payload,
        limits=RedactionLimits(max_fields=2, max_nodes=8),
    )

    assert result["tool_use_id"] == "tool-correlation-id"
    assert result["_truncated_fields"] > 0

    camel_payload = {f"noise_{index}": index for index in range(20)}
    camel_payload["toolUseId"] = "tool-camel-correlation-id"
    camel_result = redact_event(
        camel_payload,
        limits=RedactionLimits(max_fields=2, max_nodes=8),
    )
    assert camel_result["toolUseId"] == "tool-camel-correlation-id"


def test_camel_case_tool_use_id_is_lifted_by_collector(tmp_path: Path) -> None:
    spool = tmp_path / "hooks.jsonl"

    collect_once(
        spool,
        {
            "hook_event_name": "PreToolUse",
            "toolUseId": "tool-camel-case",
        },
    )

    row = next(iter_jsonl(spool))
    assert row["toolUseId"] == "tool-camel-case"
    assert row["payload"]["toolUseId"] == "tool-camel-case"


def test_concurrent_append_produces_complete_json_lines(tmp_path: Path) -> None:
    spool = tmp_path / "spool" / "hooks.jsonl"
    workers = 4
    count = 20
    context = multiprocessing.get_context("spawn")
    processes = [
        context.Process(target=_append_worker, args=(str(spool), worker, count))
        for worker in range(workers)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=15)
        assert process.exitcode == 0

    rows = list(iter_jsonl(spool))
    assert len(rows) == workers * count
    assert len({(row["session_id"], row["turn_id"]) for row in rows}) == workers * count


def test_bad_input_is_non_blocking_unless_strict(tmp_path: Path, capsys) -> None:
    spool = tmp_path / "hooks.jsonl"

    assert main(["--out", str(spool)], stdin=io.StringIO("not json")) == 0
    assert not spool.exists()
    assert capsys.readouterr().out == ""

    assert main(["--strict", "--out", str(spool)], stdin=io.StringIO("not json")) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "invalid hook JSON" in captured.err


def test_environment_spool_and_existing_mode_are_supported(tmp_path: Path, monkeypatch) -> None:
    spool = tmp_path / "private" / "hooks.jsonl"
    spool.parent.mkdir()
    spool.write_text("", encoding="utf-8")
    spool.chmod(0o666)
    monkeypatch.setenv("CODEXSCOPE_HOOK_SPOOL", os.fspath(spool))
    payload = json.dumps({"hook_event_name": "Stop", "session_id": "s"})

    assert main([], stdin=io.StringIO(payload)) == 0
    assert stat.S_IMODE(spool.stat().st_mode) == 0o600
    assert len(list(iter_jsonl(spool))) == 1


def test_default_spool_yields_to_environment_and_explicit_output(
    tmp_path: Path, monkeypatch
) -> None:
    default_spool = tmp_path / "default" / "hooks.jsonl"
    environment_spool = tmp_path / "environment" / "hooks.jsonl"
    explicit_spool = tmp_path / "explicit" / "hooks.jsonl"
    payload = json.dumps({"hook_event_name": "Stop", "session_id": "s"})

    assert (
        main(
            ["--default-out", str(default_spool)],
            stdin=io.StringIO(payload),
        )
        == 0
    )
    assert len(list(iter_jsonl(default_spool))) == 1

    monkeypatch.setenv("CODEXSCOPE_HOOK_SPOOL", os.fspath(environment_spool))
    assert (
        main(
            ["--default-out", str(default_spool)],
            stdin=io.StringIO(payload),
        )
        == 0
    )
    assert len(list(iter_jsonl(environment_spool))) == 1
    assert len(list(iter_jsonl(default_spool))) == 1

    assert (
        main(
            [
                "--out",
                str(explicit_spool),
                "--default-out",
                str(default_spool),
            ],
            stdin=io.StringIO(payload),
        )
        == 0
    )
    assert len(list(iter_jsonl(explicit_spool))) == 1
    assert len(list(iter_jsonl(environment_spool))) == 1


def test_symlink_spool_is_refused_in_strict_mode(tmp_path: Path, capsys) -> None:
    target = tmp_path / "target.jsonl"
    target.write_text("", encoding="utf-8")
    spool = tmp_path / "hooks.jsonl"
    spool.symlink_to(target)
    payload = json.dumps({"hook_event_name": "Stop", "session_id": "s"})

    assert main(["--strict", "--out", str(spool)], stdin=io.StringIO(payload)) == 1
    assert target.read_text(encoding="utf-8") == ""
    assert "refusing symlink" in capsys.readouterr().err
