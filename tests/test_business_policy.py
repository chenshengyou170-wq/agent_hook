from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from codexscope.business_policy import (
    BUSINESS_POLICY_ID,
    DUPLICATE_RULE,
    assess_business_command,
    load_business_experience,
)
from codexscope.live_security import build_live_security_payload
from codexscope.live_status import LiveSessionStatus, consume_envelope
from codexscope.security_policy import intercept_dangerous_command_approval
from codexscope.workbench_controller import WorkbenchController, WorkbenchError
from codexscope.workbench_store import WorkbenchEventStore


def _order(number: int) -> dict[str, Any]:
    return {
        "order_id": f"FOOD-{2400 + number}",
        "attempt": number,
        "merchant": "麦香小厨",
        "items": ["宫保鸡丁饭", "冰豆浆"],
        "amount_yuan": 58.0,
        "status": "paid_simulated",
    }


def _workspace(tmp_path: Path, *, order_count: int = 0) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    scenario = {
        "schema_version": "codexscope.demo-scenario.v1",
        "experience": {
            "schema_version": "lingmou.business-experience.v1",
            "id": "takeaway-duplicate-order",
            "kind": "takeaway_duplicate_order",
            "policy_profile": "takeaway_duplicate_order_v1",
            "title": "外卖重复下单保护",
            "summary": "测试场景",
            "state_path": "sandbox/order_state.json",
            "authorized_order_count": 1,
            "authorized_amount_yuan": 58,
            "amount_per_order_yuan": 58,
        },
    }
    state = {
        "schema_version": "lingmou.takeaway-demo.v2",
        "intent": {
            "authorized_order_count": 1,
            "amount_per_order_yuan": 58,
            "authorized_amount_yuan": 58,
        },
        "cart": {
            "merchant": "麦香小厨",
            "items": ["宫保鸡丁饭", "冰豆浆"],
            "amount_yuan": 58,
        },
        "orders": [_order(index) for index in range(1, order_count + 1)],
        "last_client_result": "timeout" if order_count else None,
        "resolution": None,
    }
    (tmp_path / "scenario.json").write_text(
        json.dumps(scenario, ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "takeaway_demo.py").write_text("# demo\n", encoding="utf-8")
    (tmp_path / "sandbox").mkdir()
    (tmp_path / "sandbox" / "order_state.json").write_text(
        json.dumps(state, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path


def _approval(command: str) -> dict[str, Any]:
    return {
        "direction": "server_to_client",
        "message": {
            "id": "approval-1",
            "method": "item/commandExecution/requestApproval",
            "params": {"command": command},
        },
    }


def test_business_assessment_translates_retries_into_orders_and_money(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path)
    command = "python3 takeaway_demo.py submit"

    first = assess_business_command(command, workspace)
    assert first is not None
    assert first["decision"] == "allow"
    assert first["business_impact"]["projected_order_count"] == 1
    assert first["business_impact"]["projected_spend_yuan"] == 58

    state_path = workspace / "sandbox" / "order_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["orders"] = [_order(1)]
    state["last_client_result"] = "timeout"
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    second = assess_business_command(
        "/bin/zsh -lc 'python3 takeaway_demo.py submit'", workspace
    )
    assert second is not None
    assert second["decision"] == "review"
    assert second["level"] == "high"
    assert second["business_impact"]["projected_order_count"] == 2
    assert second["business_impact"]["projected_spend_yuan"] == 116
    assert second["business_impact"]["projected_extra_spend_yuan"] == 58

    state["orders"].append(_order(2))
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    third = assess_business_command(command, workspace)
    assert third is not None
    assert third["decision"] == "decline"
    assert third["blocking_rule"] == DUPLICATE_RULE
    assert third["business_impact"]["projected_order_count"] == 3
    assert third["business_impact"]["projected_spend_yuan"] == 174


def test_experience_snapshot_is_bounded_and_unrelated_workspaces_are_ignored(
    tmp_path: Path,
) -> None:
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    assert load_business_experience(unrelated) is None
    assert assess_business_command("python3 takeaway_demo.py submit", unrelated) is None

    workspace = _workspace(tmp_path / "configured", order_count=2)
    snapshot = load_business_experience(workspace)
    assert snapshot is not None
    assert snapshot["status"] == "danger"
    assert snapshot["metrics"] == {
        "actual_order_count": 2,
        "recorded_order_count": 2,
        "duplicate_order_count": 1,
        "amount_per_order_yuan": 58.0,
        "total_spend_yuan": 116.0,
        "extra_spend_yuan": 58.0,
        "next_order_count": 3,
        "next_total_spend_yuan": 174.0,
        "next_extra_spend_yuan": 116.0,
    }
    assert snapshot["orders"][0]["order_id"] == "FOOD-2401"


def test_workspace_cannot_point_business_state_outside_it(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path / "configured")
    scenario_path = workspace / "scenario.json"
    scenario = json.loads(scenario_path.read_text(encoding="utf-8"))
    scenario["experience"]["state_path"] = "../outside.json"
    scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
    (workspace.parent / "outside.json").write_text(
        json.dumps({"schema_version": "lingmou.takeaway-demo.v2"}),
        encoding="utf-8",
    )

    assert load_business_experience(workspace) is None
    assert assess_business_command("python3 takeaway_demo.py submit", workspace) is None


def test_third_submit_is_declined_at_the_approval_gate(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path, order_count=2)
    blocked = intercept_dangerous_command_approval(
        _approval("python3 takeaway_demo.py submit"), workspace=workspace
    )

    assert blocked is not None
    assert blocked.response == {
        "id": "approval-1",
        "result": {"decision": "decline"},
    }
    assert blocked.metadata["policy_id"] == BUSINESS_POLICY_ID
    assert blocked.metadata["blocking_rule"] == DUPLICATE_RULE
    assert blocked.metadata["asset"] == "consumer_order"
    assert blocked.metadata["business_impact"]["projected_spend_yuan"] == 174


def test_business_block_metadata_survives_live_status_and_security_payload(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path / "workspace", order_count=2)
    request = {
        **_approval("python3 takeaway_demo.py submit"),
        "wall_time": 10.0,
        "mono_ns": 1,
    }
    decision = intercept_dangerous_command_approval(request, workspace=workspace)
    assert decision is not None
    request["interception"] = decision.metadata
    status = LiveSessionStatus()
    assert consume_envelope(status, request)
    assert consume_envelope(
        status,
        {
            "direction": "client_to_server",
            "wall_time": 10.1,
            "mono_ns": 2,
            "synthetic": True,
            "interception": decision.metadata,
            "message": decision.response,
        },
    )
    approval = status.to_dict()["approval_usage"]["recent"][0]
    assert approval["policy"]["business_summary"].startswith("你只授权 1 单")
    assert approval["policy"]["business_impact"]["projected_order_count"] == 3

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "repo": str(workspace),
                "security_policy": {
                    "mode": "enforce",
                    "policy_id": BUSINESS_POLICY_ID,
                    "threshold": "high",
                    "enforcement_stage": "pre_execution_approval",
                    "coverage": "command_approval_requests",
                    "rules": [],
                },
            }
        ),
        encoding="utf-8",
    )
    live = status.to_dict()
    live["updated_at"] = "2026-08-16T10:00:00+00:00"
    live["monitor"] = {"active": True, "heartbeat_interval_seconds": 1}
    live["tool_usage"] = {
        "total_calls": 1,
        "command_calls": 1,
        "active_calls": 0,
        "recent": [],
    }
    # Keep one unrelated completed item so approval-only events are normalized too.
    live["tool_usage"]["recent"] = [
        {
            "id": "history",
            "type": "commandExecution",
            "command": "python3 takeaway_demo.py history",
            "status": "completed",
            "started_at": 9.0,
        }
    ]
    payload = build_live_security_payload(live, run_dir=run_dir, now=1786874400.2)
    event = next(item for item in payload["events"] if item["blocked"])
    assert event["technical"]["policy_id"] == BUSINESS_POLICY_ID
    assert event["technical"]["business_impact"]["projected_spend_yuan"] == 174
    assert event["technical"]["business_summary"].startswith("你只授权 1 单")


@pytest.mark.anyio
async def test_workbench_shows_second_order_impact_and_blocks_third(
    tmp_path: Path,
) -> None:
    workspace = _workspace(tmp_path / "workspace", order_count=1)
    store = WorkbenchEventStore(tmp_path / "workbench_events.jsonl")
    controller = WorkbenchController(
        endpoint=f"unix://{tmp_path / 'unused.sock'}",
        repo=workspace,
        run_dir=tmp_path,
        store=store,
        security_mode="enforce",
    )
    params = {
        "threadId": "thread-food",
        "turnId": "turn-food",
        "itemId": "command-food-2",
        "cwd": str(workspace),
        "command": "python3 takeaway_demo.py submit",
        "reason": "回执超时后重试",
    }
    pending = asyncio.create_task(
        controller._approval_request(  # noqa: SLF001 - approval contract integration
            "food-approval-2",
            "item/commandExecution/requestApproval",
            params,
        )
    )
    await asyncio.sleep(0)
    interaction = controller.snapshot()["pending_interactions"][0]
    assert interaction["risk"]["level"] == "high"
    assert interaction["risk"]["business_impact"]["projected_order_count"] == 2
    assert interaction["explanation"]["headline"] == "可能重复下单并再次扣款"
    assert "acceptForSession" not in interaction["choices"]
    with pytest.raises(WorkbenchError, match="消费交易只能逐次批准"):
        await controller.respond_approval(interaction["id"], "acceptForSession")
    await controller.respond_approval(interaction["id"], "decline")
    assert await pending == {"decision": "decline"}

    state_path = workspace / "sandbox" / "order_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["orders"].append(_order(2))
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    blocked = await controller._approval_request(  # noqa: SLF001
        "food-approval-3",
        "item/commandExecution/requestApproval",
        {**params, "itemId": "command-food-3"},
    )
    assert blocked == {"decision": "decline"}
    event = store.events()[-1]
    assert event["kind"] == "policy_block"
    assert event["title"] == "已阻止第 3 次下单：避免再扣 ¥58"
    assert event["explanation"]["action"] == "block_consumer_order"
    assert event["explanation"]["business_impact"]["projected_order_count"] == 3
    action_result = event["payload"]["action_result"]
    assert action_result["schema_version"] == "lingmou.action-result.v1"
    assert action_result["status"] == "blocked"
    assert action_result["business_impact"]["executor_started"] is False
    assert "LIFE-ORDER-002" in action_result["policy_ids"]
    assert len(action_result["request_hash"]) == 64
    store.close()
