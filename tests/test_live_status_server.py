from __future__ import annotations

import http.client
import json
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

import codexscope.live_status_server as live_server
from codexscope.live_status_server import (
    LiveStatusServerError,
    create_live_status_server,
)
from codexscope.status_cmd import main as status_main


@contextmanager
def _running_server(
    status_path: Path, *, frontend: str = "token"
) -> Iterator[tuple[str, int]]:
    server = create_live_status_server(
        status_path,
        host="127.0.0.1",
        port=0,
        frontend=frontend,
        analysis_backend="local",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield str(host), int(port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(
    endpoint: tuple[str, int], method: str, path: str
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(*endpoint, timeout=2)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def _payload(total: int = 140) -> dict:
    return {
        "run_id": "run-live",
        "activity": "streaming",
        "model": "gpt-5.4",
        "turn_id": "turn-1",
        "status_line": "tokens: ~140-150 live",
        "token_usage": None,
        "tool_usage": {
            "total_calls": 1,
            "command_calls": 1,
            "active_calls": 1,
            "completed_calls": 0,
            "failed_calls": 0,
            "recent": [
                {
                    "id": "command-1",
                    "type": "commandExecution",
                    "status": "inProgress",
                    "command": "python -m pytest -q",
                }
            ],
        },
        "inflight_token_estimate": {
            "active": True,
            "quality": "estimated",
            "session_tokens_lower_bound": total - 10,
            "session_tokens_likely_p50": total,
            "session_tokens_likely_p90": total + 10,
            "output_tokens_observed": 12,
            "output_text_tokens_observed": 8,
            "output_tool_argument_tokens_observed": 4,
            "input_request_component_tokens": {
                "instructions": 18,
                "input": 42,
                "tools": 11,
            },
            "input_request_context_complete": True,
            "input_quality": "provider_exact_preflight",
            "input_preflight_tokens_raw": 1_200,
            "input_modality_counts": {"pdf": 1, "image": 2},
            "input_text_tokens_exact": 200,
            "input_multimodal_tokens_derived": 1_000,
            "input_provider_count_latency_ms": 37.25,
            "input_provider_count_status": "exact_with_breakdown",
            "estimate_not_billable": True,
        },
    }


def test_token_server_exposes_only_token_dashboard_and_status_api(
    tmp_path: Path,
) -> None:
    status_path = tmp_path / "live_status.json"
    status_path.write_text(json.dumps(_payload()), encoding="utf-8")
    (tmp_path / "secret.json").write_text('{"secret":true}', encoding="utf-8")

    with _running_server(status_path) as endpoint:
        status, headers, body = _request(endpoint, "GET", "/")
        assert status == 302
        assert headers["Location"] == "/live"
        assert body == b""

        status, headers, body = _request(endpoint, "GET", "/live")
        assert status == 200
        assert headers["Content-Type"] == "text/html; charset=utf-8"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert "connect-src 'self'" in headers["Content-Security-Policy"]
        html = body.decode("utf-8")
        assert "CodexScope 实时监控" in html
        assert "工具与命令" in html
        assert "renderTools(payload)" in html
        assert 'id="tool-agent"' in html
        assert "payload.token_trend" in html
        assert "payload.context_used_tokens" in html
        assert "缓存输入" in html
        assert "output_tool_argument_tokens_observed" in html
        assert "工具参数" in html
        assert "input_request_component_tokens" in html
        assert "工具 schema" in html
        assert "PDF / 图片分析任务 Token" in html
        assert "media_token_task" in html
        assert 'id="multimodal-panel"' in html
        assert "media_input_tokens_derived" in html
        assert "provider_exact_preflight" in html
        assert "provider_exact_plus_local_estimate" in html
        assert "预检不可用" not in html
        assert 'const API = "/api/live-status"' in html
        assert "const POLL_MS = 250" in html
        assert "run-live" not in html

        assert _request(endpoint, "GET", "/showcase")[0] == 404
        assert _request(endpoint, "GET", "/api/live-security")[0] == 404

        status, headers, body = _request(endpoint, "GET", "/api/live-status")
        assert status == 200
        assert headers["Content-Type"] == "application/json; charset=utf-8"
        assert json.loads(body)["run_id"] == "run-live"

        status, headers, body = _request(endpoint, "HEAD", "/api/live-status")
        assert status == 200
        assert int(headers["Content-Length"]) > 0
        assert body == b""

        for private_path in (
            "/secret.json",
            "/live_status.json",
            "/../secret.json",
            "/%2e%2e/secret.json",
        ):
            status, _, _ = _request(endpoint, "GET", private_path)
            assert status == 404, private_path


def test_lingmou_server_exposes_only_behavior_dashboard_and_security_api(
    tmp_path: Path,
) -> None:
    status_path = tmp_path / "live_status.json"
    status_path.write_text(json.dumps(_payload()), encoding="utf-8")

    with _running_server(status_path, frontend="lingmou") as endpoint:
        status, headers, body = _request(endpoint, "GET", "/")
        assert status == 302
        assert headers["Location"] == "/showcase"
        assert body == b""

        status, headers, body = _request(endpoint, "GET", "/showcase")
        assert status == 200
        assert headers["Content-Type"] == "text/html; charset=utf-8"
        html = body.decode("utf-8")
        assert "灵眸 · Agent 实时行为监控" in html
        assert "Agent 正在做什么" in html
        assert "实时分析 Agent" in html
        assert "漏洞行为识别" in html
        assert "危险行为识别" in html
        assert 'id="analysis-grid"' in html
        assert html.count('<article class="analysis-agent-card"') == 4
        assert "analysis-tabs" not in html
        assert "触发的风控策略" in html
        assert "当前行为未触发风控策略" in html
        assert "策略中心" not in html
        assert "24 条可解释行为策略" not in html
        assert "跨 Agent 关联与攻击链" not in html
        assert "payload.policy?.rules" not in html
        assert 'const API = "/api/live-security"' in html

        status, _, body = _request(endpoint, "GET", "/api/live-security")
        assert status == 200
        security = json.loads(body)
        assert security["analysis"]["schema_version"] == "lingmou.live-analysis.v1"
        assert security["analysis"]["runtime"]["status"] == "running"

        assert _request(endpoint, "GET", "/live")[0] == 404
        assert _request(endpoint, "GET", "/api/live-status")[0] == 404


def test_live_api_reads_each_atomic_status_update(tmp_path: Path) -> None:
    status_path = tmp_path / "live_status.json"
    status_path.write_text(json.dumps(_payload(140)), encoding="utf-8")

    with _running_server(status_path) as endpoint:
        assert json.loads(_request(endpoint, "GET", "/api/live-status")[2])[
            "inflight_token_estimate"
        ]["session_tokens_likely_p50"] == 140
        replacement = tmp_path / ".replacement.json"
        replacement.write_text(json.dumps(_payload(220)), encoding="utf-8")
        replacement.replace(status_path)
        assert json.loads(_request(endpoint, "GET", "/api/live-status")[2])[
            "inflight_token_estimate"
        ]["session_tokens_likely_p50"] == 220


def test_live_dashboard_starts_before_status_file_exists(tmp_path: Path) -> None:
    status_path = tmp_path / "live_status.json"
    with _running_server(status_path) as endpoint:
        assert _request(endpoint, "GET", "/live")[0] == 200
        status, _, body = _request(endpoint, "GET", "/api/live-status")
        assert status == 503
        payload = json.loads(body)
        assert payload["retryable"] is True
        assert "not available" in payload["error"]


def test_live_api_refuses_symlink_and_missing_parent(tmp_path: Path) -> None:
    missing = tmp_path / "missing" / "live_status.json"
    with pytest.raises(LiveStatusServerError, match="directory does not exist"):
        create_live_status_server(missing, port=0)

    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(_payload()), encoding="utf-8")
    status_path = tmp_path / "live_status.json"
    status_path.symlink_to(outside)
    with _running_server(status_path) as endpoint:
        assert _request(endpoint, "GET", "/api/live-status")[0] == 503


def test_status_web_cli_dispatches_to_dashboard_server(
    monkeypatch, tmp_path: Path
) -> None:
    status_path = tmp_path / "live_status.json"
    calls: list[tuple[Path, dict]] = []
    monkeypatch.setattr(
        live_server,
        "serve_live_status",
        lambda path, **kwargs: calls.append((path, kwargs)),
    )

    assert status_main(
        [
            "--status-file",
            str(status_path),
            "--web",
            "--host",
            "0.0.0.0",
            "--port",
            "9123",
            "--open-browser",
            "--frontend",
            "token",
        ]
    ) == 0
    assert calls == [
        (
            status_path.resolve(),
            {
                "host": "0.0.0.0",
                "port": 9123,
                "open_browser": True,
                "frontend": "token",
                "analysis_backend": "codex",
                "analysis_codex_bin": "codex",
                "analysis_model": None,
                "analysis_timeout_seconds": 90.0,
                "analysis_min_interval_seconds": 1.5,
            },
        )
    ]


@pytest.mark.parametrize("arguments", [["--port", "65536"], ["--port", "bad"]])
def test_status_web_cli_rejects_invalid_port(arguments: list[str]) -> None:
    with pytest.raises(SystemExit):
        status_main(["--web", *arguments])


def test_status_web_and_watch_are_mutually_exclusive() -> None:
    with pytest.raises(SystemExit):
        status_main(["--web", "--watch"])
