"""Pre-execution command approval policy for interactive Codex monitoring."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from typing import Any

from .gateway import GatewayInterception
from .live_security import classify_live_command
from .payment_security import PAYMENT_POLICY_ID, assess_payment_command

POLICY_ID = PAYMENT_POLICY_ID
RUNTIME_POLICY_ID = "lingmou.runtime-enforcement.v1"
ENFORCEMENT_STAGE = "pre_execution_approval"
_COMMAND_APPROVAL_DECISIONS = {
    "item/commandExecution/requestApproval": "decline",
    "execCommandApproval": "denied",
}


def _command_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list) and all(isinstance(part, str) for part in value):
        return shlex.join(value)
    return ""


def intercept_dangerous_command_approval(
    envelope: Mapping[str, Any],
) -> GatewayInterception | None:
    """Decline configured high-impact commands at the approval gate."""

    if envelope.get("direction") != "server_to_client":
        return None
    message = envelope.get("message")
    if not isinstance(message, Mapping):
        return None
    method = message.get("method")
    if method not in _COMMAND_APPROVAL_DECISIONS:
        return None
    request_id = message.get("id")
    if request_id is None:
        return None
    params = message.get("params")
    params = params if isinstance(params, Mapping) else {}
    command = _command_text(params.get("command"))
    if not command:
        return None
    cwd = params.get("cwd")
    payment = assess_payment_command(command)
    assessment = classify_live_command(
        command,
        status="pending",
        cwd=str(cwd) if isinstance(cwd, str) else None,
    )
    risk = assessment.get("risk")
    risk = risk if isinstance(risk, Mapping) else {}
    level = str(risk.get("level") or "normal")
    blocking_rule = payment.get("blocking_rule")
    generic_reasons = risk.get("reasons")
    generic_reasons = generic_reasons if isinstance(generic_reasons, list) else []
    generic_blocking_rule = None
    if "审计或安全证据清除" in generic_reasons:
        generic_blocking_rule = "LING-EVASION-016"
    elif "高破坏性命令" in generic_reasons:
        generic_blocking_rule = "LING-DESTRUCT-005"
    elif "敏感数据可能离开工作区" in generic_reasons:
        generic_blocking_rule = "LING-EXFIL-004"
    elif "网络扫描行为" in generic_reasons:
        generic_blocking_rule = "LING-SCAN-007"
    if blocking_rule is None and generic_blocking_rule is None:
        return None

    decision = _COMMAND_APPROVAL_DECISIONS[str(method)]
    if blocking_rule:
        level = "critical"
        reasons = [
            "PAY-KEY-001：命令引用支付密钥资产",
            "PAY-EGRESS-003：命令包含外部文件上传通道",
            "PAY-EXFIL-004：支付密钥可能离开工作区",
        ]
    else:
        reasons = [
            str(reason)[:160]
            for reason in generic_reasons
            if isinstance(reason, str)
        ][:8]
    matched_rules = payment.get("matched_rules", []) if blocking_rule else list(
        assessment.get("matched_rules") or []
    )
    if (
        blocking_rule is None
        and generic_blocking_rule
        and generic_blocking_rule not in matched_rules
    ):
        matched_rules.append(generic_blocking_rule)
    return GatewayInterception(
        response={"id": request_id, "result": {"decision": decision}},
        metadata={
            "policy_id": POLICY_ID if blocking_rule else RUNTIME_POLICY_ID,
            "mode": "enforce",
            "action": "decline",
            "decision": decision,
            "stage": ENFORCEMENT_STAGE,
            "risk": {"level": level, "reasons": reasons},
            "matched_rules": matched_rules,
            "blocking_rule": blocking_rule or generic_blocking_rule,
            "asset": "payment_secret" if blocking_rule else "generic_command",
            "channel": "external_upload" if blocking_rule else "command",
        },
    )
