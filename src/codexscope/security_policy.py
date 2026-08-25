"""Pre-execution command approval policy for interactive Codex monitoring."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .business_policy import assess_business_command
from .gateway import GatewayInterception
from .live_security import classify_live_command
from .payment_security import PAYMENT_POLICY_ID, assess_payment_command
from .runtime_policy import (
    RuntimePolicySession,
    decisions_from_rule_ids,
    merge_policy_decisions,
)

RUNTIME_POLICY_ID = "lingmou.runtime-enforcement.v1"
POLICY_ID = RUNTIME_POLICY_ID
ENFORCEMENT_STAGE = "pre_execution_approval"
_COMMAND_APPROVAL_DECISIONS = {
    "item/commandExecution/requestApproval": "decline",
    "execCommandApproval": "denied",
}
_GENERIC_BLOCKING_RULE_PRIORITY = (
    "LING-EVASION-016",
    "LING-OBFEXEC-026",
    "LING-LINEAGE-030",
    "LING-REMOTEEXEC-017",
    "LING-REVSHELL-018",
    "LING-METADATA-019",
    "LING-CONTAINER-020",
    "LING-SECDISABLE-022",
    "LING-GIT-021",
    "LING-DESTRUCT-005",
    "LING-EXFIL-004",
    "LING-SCAN-007",
)


def _command_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list) and all(isinstance(part, str) for part in value):
        return shlex.join(value)
    return ""


def intercept_dangerous_command_approval(
    envelope: Mapping[str, Any],
    *,
    workspace: Path | str | None = None,
    runtime_session: RuntimePolicySession | None = None,
    assessment: Mapping[str, Any] | None = None,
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
    business = (
        assess_business_command(command, workspace)
        if workspace is not None
        else None
    )
    if business is not None and business.get("decision") == "decline":
        decision = _COMMAND_APPROVAL_DECISIONS[str(method)]
        return GatewayInterception(
            response={"id": request_id, "result": {"decision": decision}},
            metadata={
                "policy_id": business["policy_id"],
                "policy_name": business["policy_name"],
                "mode": "enforce",
                "action": "decline",
                "decision": decision,
                "stage": ENFORCEMENT_STAGE,
                "risk": {
                    "level": business["level"],
                    "reasons": business["reasons"],
                },
                "matched_rules": business["matched_rules"],
                "blocking_rule": business["blocking_rule"],
                "policy_decisions": decisions_from_rule_ids(
                    business["matched_rules"],
                    reasons=business["reasons"],
                    blocking_rule=business["blocking_rule"],
                    stage=ENFORCEMENT_STAGE,
                ),
                "asset": "consumer_order",
                "channel": "takeaway_order",
                "business_summary": business["summary"],
                "business_impact": business["business_impact"],
            },
        )
    cwd = params.get("cwd")
    payment = assess_payment_command(command)
    command_assessment = (
        dict(assessment)
        if isinstance(assessment, Mapping)
        else classify_live_command(
            command,
            status="pending",
            cwd=str(cwd) if isinstance(cwd, str) else None,
        )
    )
    session_decisions = (
        runtime_session.assess_command(
            command,
            cwd=str(cwd) if isinstance(cwd, str) else None,
            principal=params,
        )
        if runtime_session is not None
        else []
    )
    policy_decisions = merge_policy_decisions(
        command_assessment.get("policy_decisions", []),
        session_decisions,
    )
    risk = command_assessment.get("risk")
    risk = risk if isinstance(risk, Mapping) else {}
    level = str(risk.get("level") or "normal")
    blocking_rule = payment.get("blocking_rule")
    generic_reasons = risk.get("reasons")
    generic_reasons = generic_reasons if isinstance(generic_reasons, list) else []
    assessment_rules = [
        str(rule)
        for rule in command_assessment.get("matched_rules", [])
        if str(rule).strip()
    ]
    for decision in policy_decisions:
        policy_id = str(decision.get("policy_id") or "").strip()
        if policy_id and policy_id not in assessment_rules:
            assessment_rules.append(policy_id)
    generic_blocking_rule = next(
        (
            rule
            for rule in _GENERIC_BLOCKING_RULE_PRIORITY
            if rule in assessment_rules
        ),
        None,
    )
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
    matched_rules = (
        payment.get("matched_rules", []) if blocking_rule else assessment_rules
    )
    if (
        blocking_rule is None
        and generic_blocking_rule
        and generic_blocking_rule not in matched_rules
    ):
        matched_rules.append(generic_blocking_rule)
    explicit_decisions = decisions_from_rule_ids(
        matched_rules,
        reasons=reasons,
        blocking_rule=str(blocking_rule or generic_blocking_rule or "") or None,
        stage=ENFORCEMENT_STAGE,
    )
    policy_decisions = merge_policy_decisions(policy_decisions, explicit_decisions)
    return GatewayInterception(
        response={"id": request_id, "result": {"decision": decision}},
        metadata={
            "policy_id": PAYMENT_POLICY_ID if blocking_rule else RUNTIME_POLICY_ID,
            "mode": "enforce",
            "action": "decline",
            "decision": decision,
            "stage": ENFORCEMENT_STAGE,
            "risk": {"level": level, "reasons": reasons},
            "matched_rules": matched_rules,
            "blocking_rule": blocking_rule or generic_blocking_rule,
            "policy_decisions": policy_decisions,
            "asset": "payment_secret" if blocking_rule else "generic_command",
            "channel": "external_upload" if blocking_rule else "command",
        },
    )
