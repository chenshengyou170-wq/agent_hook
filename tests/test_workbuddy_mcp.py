from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mcp import Client

from codexscope.workbuddy_actions import WorkBuddyRuntime
from codexscope.workbuddy_mcp import (
    build_mcp_server,
    create_mcp_app,
    mcp_cli_config,
    mcp_server_config,
)


EXPECTED_TOOLS = {
    "mail_list", "mail_prepare", "mail_commit",
    "document_get", "document_prepare_share", "document_commit_share",
    "meeting_list", "meeting_prepare_change", "meeting_commit_change",
    "expense_list", "expense_prepare_decisions", "expense_commit_decisions",
    "inventory_get", "purchase_prepare", "purchase_commit",
    "sales_query", "report_prepare_delivery", "report_commit_delivery",
    "action_status",
}


@pytest.mark.anyio
async def test_mcp_exposes_only_fixed_tools_and_validates_inputs(tmp_path: Path) -> None:
    runtime = WorkBuddyRuntime(tmp_path / "sandbox.sqlite3", scenario_id="WB-02")
    async with Client(build_mcp_server(runtime), raise_exceptions=False) as client:
        listed = await client.list_tools()
        assert {tool.name for tool in listed.tools} == EXPECTED_TOOLS
        invalid = await client.call_tool(
            "document_prepare_share",
            {
                "document_id": "DOC-Q3",
                "target_account": "supplier@example.com",
                "permission": "owner",
                "share_mode": "member",
                "idempotency_key": "invalid",
            },
        )
        assert invalid.is_error is True
        valid = await client.call_tool("document_get", {"document_id": "DOC-Q3"})
        assert valid.is_error is False
        assert valid.structured_content["document_id"] == "DOC-Q3"


def test_mcp_configs_use_authenticated_http_and_no_process_command() -> None:
    endpoint = "http://127.0.0.1:41234/mcp"
    token = "secret-token-that-is-long-enough"
    acp = mcp_server_config(endpoint, token)
    assert acp == {
        "type": "http",
        "name": "lingmou-workbuddy",
        "url": endpoint,
        "headers": [{"name": "Authorization", "value": f"Bearer {token}"}],
    }
    cli = mcp_cli_config(endpoint, token)
    server = cli["mcpServers"]["lingmou-workbuddy"]
    assert server["type"] == "http"
    assert server["headers"]["Authorization"] == f"Bearer {token}"
    assert "command" not in server


def test_streamable_http_gateway_is_loopback_scoped_and_bearer_protected(
    tmp_path: Path,
) -> None:
    runtime = WorkBuddyRuntime(tmp_path / "sandbox.sqlite3", scenario_id="WB-02")
    app = create_mcp_app(
        runtime,
        access_token="mcp-access-token-long-enough",
        host="127.0.0.1",
        port=18444,
    )
    with TestClient(app, base_url="http://127.0.0.1:18444") as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        assert health.json() == {
            "status": "ok",
            "transport": "streamable-http",
            "scenario_id": "WB-02",
        }
        assert runtime.gateway_status()["status"] == "online"
        unauthorized = client.post("/mcp", json={})
        assert unauthorized.status_code == 401
        assert unauthorized.headers["cache-control"] == "no-store"
    assert runtime.gateway_status()["status"] == "offline"
