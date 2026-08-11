#!/usr/bin/env python3
"""Build a sanitized, representative showcase from the global Hook spool."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import statistics
import sys
from collections import Counter, defaultdict, deque
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo


SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parents[2]
DEFAULT_SOURCE = PROJECT_ROOT / ".codexscope" / "hooks.jsonl"
DEFAULT_OUTPUT = SCRIPT_DIR / "run"
LOCAL_ZONE = ZoneInfo("Asia/Shanghai")


class ShowcaseError(RuntimeError):
    """Raised when the source cannot produce a trustworthy summary."""


def _arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a sanitized Codex lifecycle Hook summary and HTML showcase."
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args(argv)


def _read_snapshot(path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read only bytes that existed at open time, even while hooks keep appending."""

    try:
        initial = path.stat()
    except OSError as exc:
        raise ShowcaseError(f"cannot stat Hook spool {path}: {exc}") from exc
    if not path.is_file():
        raise ShowcaseError(f"Hook spool is not a regular file: {path}")

    limit = initial.st_size
    rows: list[dict[str, Any]] = []
    invalid = 0
    consumed = 0
    line_number = 0
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while stream.tell() < limit:
                line = stream.readline()
                if not line or stream.tell() > limit:
                    break
                line_number += 1
                consumed += len(line)
                digest.update(line)
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError):
                    invalid += 1
                    continue
                if isinstance(value, dict):
                    value["_source_order"] = len(rows)
                    value["_source_line_number"] = line_number
                    rows.append(value)
                else:
                    invalid += 1
    except OSError as exc:
        raise ShowcaseError(f"cannot read Hook spool {path}: {exc}") from exc

    try:
        final_size = path.stat().st_size
    except OSError:
        final_size = limit
    if not rows:
        raise ShowcaseError(f"Hook spool has no valid JSON records: {path}")
    return rows, {
        "source_name": path.name,
        "snapshot_bytes": limit,
        "consumed_bytes": consumed,
        "size_after_read": final_size,
        "grew_during_read": final_size > limit,
        "sha256": digest.hexdigest(),
        "valid_records": len(rows),
        "invalid_records": invalid,
        "mtime": datetime.fromtimestamp(initial.st_mtime, LOCAL_ZONE).isoformat(),
    }


def _payload(row: dict[str, Any]) -> dict[str, Any]:
    value = row.get("payload")
    return value if isinstance(value, dict) else {}


def _name(row: dict[str, Any]) -> str:
    return str(row.get("hook_event_name") or _payload(row).get("hook_event_name") or "unknown")


def _ns(row: dict[str, Any]) -> int:
    value = row.get("wall_time_ns")
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _time(value: int) -> str:
    if value <= 0:
        return "unknown"
    return datetime.fromtimestamp(value / 1_000_000_000, LOCAL_ZONE).isoformat(
        timespec="milliseconds"
    )


def _day(value: int) -> str:
    if value <= 0:
        return "unknown"
    return datetime.fromtimestamp(value / 1_000_000_000, LOCAL_ZONE).date().isoformat()


def _token(kind: str, value: object) -> str:
    if value in (None, ""):
        return "-"
    digest = hashlib.sha256(f"{kind}:{value}".encode("utf-8", "backslashreplace")).hexdigest()
    return f"{kind}-{digest[:10]}"


def _short(value: object, limit: int = 80) -> str:
    text = "" if value is None else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _shape(value: Any) -> dict[str, Any]:
    """Describe structure without retaining any value content."""

    if isinstance(value, dict):
        return {
            "type": "object",
            "field_count": len(value),
            "fields": sorted(_short(key, 60) for key in value)[:30],
        }
    if isinstance(value, list):
        return {"type": "array", "item_count": len(value)}
    if isinstance(value, str):
        return {"type": "string", "character_count": len(value)}
    if value is None:
        return {"type": "null"}
    return {"type": type(value).__name__}


def _safe_event(row: dict[str, Any]) -> dict[str, Any]:
    payload = _payload(row)
    cwd = payload.get("cwd")
    workspace = Path(str(cwd)).name if cwd else "-"
    return {
        "event": _name(row),
        "time": _time(_ns(row)),
        "session": _token("session", payload.get("session_id") or row.get("session_id")),
        "turn": _token("turn", payload.get("turn_id")),
        "tool_use": _token("tool", payload.get("tool_use_id")),
        "agent": _token("agent", payload.get("agent_id")),
        "agent_type": _short(payload.get("agent_type"), 80) or "-",
        "tool": _short(payload.get("tool_name"), 120) or "-",
        "permission_mode": _short(payload.get("permission_mode"), 80) or "-",
        "workspace_name": _short(workspace, 120),
        "trigger": _short(payload.get("trigger"), 80) or "-",
        "input_shape": _shape(payload.get("tool_input")),
        "response_shape": _shape(payload.get("tool_response")),
        "payload_fields": sorted(_short(key, 60) for key in payload)[:40],
    }


def _source_line(row: dict[str, Any]) -> int:
    try:
        return int(row.get("_source_line_number") or 0)
    except (TypeError, ValueError):
        return 0


def _percentile(values: Iterable[float], quantile: float) -> float | None:
    ordered = sorted(float(value) for value in values if math.isfinite(float(value)))
    if not ordered:
        return None
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _latency(values: Iterable[float]) -> dict[str, Any]:
    valid = [round(float(value), 6) for value in values if float(value) >= 0]
    return {
        "count": len(valid),
        "p50_ms": _percentile(valid, 0.50),
        "p95_ms": _percentile(valid, 0.95),
        "p99_ms": _percentile(valid, 0.99),
        "max_ms": max(valid) if valid else None,
    }


def _tool_key(row: dict[str, Any]) -> tuple[str, str] | None:
    payload = _payload(row)
    session = str(payload.get("session_id") or row.get("session_id") or "")
    tool_use = str(payload.get("tool_use_id") or "")
    return (session, tool_use) if session and tool_use else None


def _pair_tools(rows: list[dict[str, Any]]) -> dict[str, Any]:
    pending: dict[tuple[str, str], deque[dict[str, Any]]] = defaultdict(deque)
    pairs: list[dict[str, Any]] = []
    missing_pre: list[dict[str, Any]] = []
    unpairable_pre = 0
    unpairable_post = 0

    for row in rows:
        name = _name(row)
        if name not in {"PreToolUse", "PostToolUse"}:
            continue
        key = _tool_key(row)
        if key is None:
            if name == "PreToolUse":
                unpairable_pre += 1
            else:
                unpairable_post += 1
            continue
        if name == "PreToolUse":
            pending[key].append(row)
            continue
        if not pending[key]:
            missing_pre.append(row)
            continue
        pre = pending[key].popleft()
        duration_ms = (_ns(row) - _ns(pre)) / 1_000_000
        pairs.append(
            {
                "tool": str(_payload(pre).get("tool_name") or _payload(row).get("tool_name") or "unknown"),
                "duration_ms": duration_ms,
                "pre": pre,
                "post": row,
            }
        )

    missing_post = [row for values in pending.values() for row in values]
    return {
        "pairs": pairs,
        "missing_pre": missing_pre,
        "missing_post": missing_post,
        "unpairable_pre": unpairable_pre,
        "unpairable_post": unpairable_post,
    }


def _pair_named(
    rows: list[dict[str, Any]],
    start_name: str,
    stop_name: str,
    key_fields: tuple[str, ...],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    pending: dict[tuple[str, ...], deque[dict[str, Any]]] = defaultdict(deque)
    pairs: list[dict[str, Any]] = []
    missing_start: list[dict[str, Any]] = []
    for row in rows:
        name = _name(row)
        if name not in {start_name, stop_name}:
            continue
        payload = _payload(row)
        key = tuple(str(payload.get(field) or "") for field in key_fields)
        if name == start_name:
            pending[key].append(row)
        elif pending[key]:
            start = pending[key].popleft()
            pairs.append(
                {
                    "start": start,
                    "stop": row,
                    "duration_ms": (_ns(row) - _ns(start)) / 1_000_000,
                }
            )
        else:
            missing_start.append(row)
    missing_stop = [row for values in pending.values() for row in values]
    return pairs, missing_start, missing_stop


def _closest_to_median(items: list[dict[str, Any]]) -> dict[str, Any] | None:
    valid = [item for item in items if float(item.get("duration_ms") or 0) >= 0]
    if not valid:
        return items[0] if items else None
    median = statistics.median(float(item["duration_ms"]) for item in valid)
    return min(
        valid,
        key=lambda item: (
            abs(float(item["duration_ms"]) - median),
            _ns(item.get("start") or item.get("pre") or {}),
        ),
    )


def _tool_case(pair: dict[str, Any], title: str, why: str) -> dict[str, Any]:
    pre = _safe_event(pair["pre"])
    post = _safe_event(pair["post"])
    return {
        "category": "tool_round_trip",
        "title": title,
        "why_typical": why,
        "metrics": {
            "tool": pair["tool"],
            "duration_ms": round(float(pair["duration_ms"]), 4),
            "join": "exact session_id + tool_use_id",
        },
        "steps": [
            {
                "label": "PreToolUse",
                "time": pre["time"],
                "detail": f"{pre['tool']} · input {pre['input_shape']['type']} · fields/items {pre['input_shape'].get('field_count', pre['input_shape'].get('item_count', '-'))}",
            },
            {
                "label": "PostToolUse",
                "time": post["time"],
                "detail": f"response {post['response_shape']['type']} · content omitted",
            },
        ],
        "evidence": {
            "session": pre["session"],
            "turn": pre["turn"],
            "tool_use": pre["tool_use"],
            "agent": pre["agent"],
            "workspace_name": pre["workspace_name"],
        },
        "_raw_line_numbers": [_source_line(pair["pre"]), _source_line(pair["post"])],
    }


def _build_cases(
    rows: list[dict[str, Any]],
    tool_pairing: dict[str, Any],
    agent_pairs: list[dict[str, Any]],
    compact_pairs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    pairs_by_tool: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pair in tool_pairing["pairs"]:
        pairs_by_tool[pair["tool"]].append(pair)

    requested_tools = [
        ("Bash", "命令执行的完整 Hook 往返", "最高频工具，适合说明 Pre/Post 精确配对与耗时。"),
        ("apply_patch", "代码修改的完整 Hook 往返", "展示文件修改工具的输入/响应结构，但不暴露补丁正文。"),
        ("collaborationspawn_agent", "协作代理创建工具调用", "展示工具层的多代理调度请求。"),
        ("view_image", "视觉检查工具调用", "展示数组型响应与普通字符串响应的差异。"),
        ("webrun", "网络检索工具调用", "展示网络类工具事件，同时省略查询和返回内容。"),
    ]
    for tool, title, why in requested_tools:
        selected = _closest_to_median(pairs_by_tool.get(tool, []))
        if selected is not None:
            cases.append(_tool_case(selected, title, why))

    selected_agent = _closest_to_median(agent_pairs)
    if selected_agent is not None:
        start = _safe_event(selected_agent["start"])
        stop = _safe_event(selected_agent["stop"])
        cases.append(
            {
                "category": "subagent_lifecycle",
                "title": "子代理生命周期",
                "why_typical": "通过 agent_id 在同一 session 内精确连接 SubagentStart 与 SubagentStop。",
                "metrics": {
                    "duration_ms": round(float(selected_agent["duration_ms"]), 4),
                    "join": "exact session_id + agent_id",
                    "agent_type": start["agent_type"],
                },
                "steps": [
                    {"label": "SubagentStart", "time": start["time"], "detail": f"agent {start['agent']}"},
                    {"label": "SubagentStop", "time": stop["time"], "detail": "assistant message omitted"},
                ],
                "evidence": {"session": start["session"], "turn": start["turn"], "agent": start["agent"]},
                "_raw_line_numbers": [
                    _source_line(selected_agent["start"]),
                    _source_line(selected_agent["stop"]),
                ],
            }
        )

    selected_compact = _closest_to_median(compact_pairs)
    if selected_compact is not None:
        start = _safe_event(selected_compact["start"])
        stop = _safe_event(selected_compact["stop"])
        cases.append(
            {
                "category": "context_compaction",
                "title": "上下文压缩边界",
                "why_typical": "展示 PreCompact/PostCompact 成对出现，不能把压缩误判为工具调用。",
                "metrics": {
                    "duration_ms": round(float(selected_compact["duration_ms"]), 4),
                    "join": "same session + turn + agent",
                    "trigger": start["trigger"],
                },
                "steps": [
                    {"label": "PreCompact", "time": start["time"], "detail": f"trigger {start['trigger']}"},
                    {"label": "PostCompact", "time": stop["time"], "detail": "compaction boundary completed"},
                ],
                "evidence": {"session": start["session"], "turn": start["turn"], "agent": start["agent"]},
                "_raw_line_numbers": [
                    _source_line(selected_compact["start"]),
                    _source_line(selected_compact["stop"]),
                ],
            }
        )

    permission = next((row for row in rows if _name(row) == "PermissionRequest"), None)
    if permission is not None:
        event = _safe_event(permission)
        cases.append(
            {
                "category": "permission_request",
                "title": "权限升级请求",
                "why_typical": "该 Hook 证明权限请求发生过，但自身不包含最终批准/拒绝结果。",
                "metrics": {"tool": event["tool"], "permission_mode": event["permission_mode"]},
                "steps": [
                    {
                        "label": "PermissionRequest",
                        "time": event["time"],
                        "detail": f"{event['tool']} · input {event['input_shape']['type']} · decision not asserted",
                    }
                ],
                "evidence": {"session": event["session"], "turn": event["turn"], "agent": event["agent"]},
                "_raw_line_numbers": [_source_line(permission)],
            }
        )

    sessions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        payload = _payload(row)
        session = str(payload.get("session_id") or row.get("session_id") or "")
        if session:
            sessions[session].append(row)
    lifecycle_candidates = []
    for session_rows in sessions.values():
        names = {_name(row) for row in session_rows}
        if {"SessionStart", "UserPromptSubmit", "Stop"} <= names:
            lifecycle_candidates.append(session_rows)
    if lifecycle_candidates:
        selected_rows = min(lifecycle_candidates, key=lambda values: (abs(len(values) - 100), len(values)))
        selected_rows.sort(key=lambda row: (_ns(row), int(row.get("_source_order") or 0)))
        start_row = next(row for row in selected_rows if _name(row) == "SessionStart")
        prompt_row = next(row for row in selected_rows if _name(row) == "UserPromptSubmit")
        stop_row = next(row for row in reversed(selected_rows) if _name(row) == "Stop")
        start, prompt, stop = map(_safe_event, (start_row, prompt_row, stop_row))
        cases.append(
            {
                "category": "session_lifecycle",
                "title": "完整会话边界",
                "why_typical": "用 SessionStart、UserPromptSubmit、Stop 展示会话级边界；不展示 prompt 或最终回复。",
                "metrics": {
                    "events_in_session": len(selected_rows),
                    "duration_ms": round((_ns(stop_row) - _ns(start_row)) / 1_000_000, 4),
                },
                "steps": [
                    {"label": "SessionStart", "time": start["time"], "detail": f"workspace {start['workspace_name']}"},
                    {"label": "UserPromptSubmit", "time": prompt["time"], "detail": "prompt content omitted"},
                    {"label": "Stop", "time": stop["time"], "detail": "assistant message omitted"},
                ],
                "evidence": {"session": start["session"]},
                "_raw_line_numbers": [
                    _source_line(start_row),
                    _source_line(prompt_row),
                    _source_line(stop_row),
                ],
            }
        )

    if tool_pairing["missing_post"]:
        event = _safe_event(tool_pairing["missing_post"][0])
        cases.append(
            {
                "category": "observation_gap",
                "title": "只有 Pre、缺少 Post 的观测缺口",
                "why_typical": "缺失 PostToolUse 只能说明未观察到配对事件，不能直接证明工具失败。",
                "metrics": {"tool": event["tool"], "join_attempt": "session_id + tool_use_id"},
                "steps": [
                    {"label": "PreToolUse", "time": event["time"], "detail": f"{event['tool']} · no matching Post in snapshot"}
                ],
                "evidence": {"session": event["session"], "turn": event["turn"], "tool_use": event["tool_use"]},
                "_raw_line_numbers": [_source_line(tool_pairing["missing_post"][0])],
            }
        )
    return cases


def _summary(rows: list[dict[str, Any]], source: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rows.sort(key=lambda row: (_ns(row), int(row.get("_source_order") or 0)))
    hook_counts = Counter(_name(row) for row in rows)
    tool_pre = Counter()
    tool_post = Counter()
    permissions = Counter()
    day_counts = Counter()
    sessions: set[str] = set()
    agents: set[tuple[str, str]] = set()
    for row in rows:
        payload = _payload(row)
        name = _name(row)
        tool = str(payload.get("tool_name") or "unknown")
        session = str(payload.get("session_id") or row.get("session_id") or "")
        if session:
            sessions.add(session)
        if payload.get("agent_id"):
            agents.add((session, str(payload["agent_id"])))
        day_counts[_day(_ns(row))] += 1
        if name == "PreToolUse":
            tool_pre[tool] += 1
        elif name == "PostToolUse":
            tool_post[tool] += 1
        elif name == "PermissionRequest":
            permissions[tool] += 1

    pairing = _pair_tools(rows)
    pair_tool_counts = Counter(pair["tool"] for pair in pairing["pairs"])
    latency_by_tool: dict[str, list[float]] = defaultdict(list)
    for pair in pairing["pairs"]:
        latency_by_tool[pair["tool"]].append(float(pair["duration_ms"]))
    tool_names = sorted(set(tool_pre) | set(tool_post) | set(permissions))
    tools = []
    for tool in tool_names:
        tools.append(
            {
                "tool": tool,
                "pre": tool_pre[tool],
                "post": tool_post[tool],
                "paired": pair_tool_counts[tool],
                "permission_requests": permissions[tool],
                "latency": _latency(latency_by_tool[tool]),
            }
        )
    tools.sort(key=lambda item: (-item["pre"], item["tool"]))

    agent_pairs, agent_missing_start, agent_missing_stop = _pair_named(
        rows, "SubagentStart", "SubagentStop", ("session_id", "agent_id")
    )
    compact_pairs, compact_missing_start, compact_missing_stop = _pair_named(
        rows, "PreCompact", "PostCompact", ("session_id", "turn_id", "agent_id")
    )
    complete = len(pairing["pairs"])
    total_pre = hook_counts["PreToolUse"]
    summary = {
        "schema_version": "codexscope.lifecycle-hook-showcase.v1",
        "generated_at": datetime.now(LOCAL_ZONE).isoformat(),
        "source": source,
        "overview": {
            "events": len(rows),
            "sessions": len(sessions),
            "agents": len(agents),
            "hook_types": len(hook_counts),
            "tool_types": len(tool_names),
            "first_event": _time(_ns(rows[0])),
            "last_event": _time(_ns(rows[-1])),
        },
        "hook_counts": dict(hook_counts.most_common()),
        "daily_counts": dict(sorted(day_counts.items())),
        "tools": tools,
        "tool_pairing": {
            "pre": total_pre,
            "post": hook_counts["PostToolUse"],
            "complete_pairs": complete,
            "complete_ratio_of_pre": complete / total_pre if total_pre else 0,
            "missing_post": len(pairing["missing_post"]),
            "missing_pre": len(pairing["missing_pre"]),
            "unpairable_pre": pairing["unpairable_pre"],
            "unpairable_post": pairing["unpairable_post"],
            "latency": _latency(pair["duration_ms"] for pair in pairing["pairs"]),
        },
        "subagent_pairing": {
            "starts": hook_counts["SubagentStart"],
            "stops": hook_counts["SubagentStop"],
            "complete_pairs": len(agent_pairs),
            "missing_start": len(agent_missing_start),
            "missing_stop": len(agent_missing_stop),
            "latency": _latency(pair["duration_ms"] for pair in agent_pairs),
        },
        "compact_pairing": {
            "starts": hook_counts["PreCompact"],
            "stops": hook_counts["PostCompact"],
            "complete_pairs": len(compact_pairs),
            "missing_start": len(compact_missing_start),
            "missing_stop": len(compact_missing_stop),
            "latency": _latency(pair["duration_ms"] for pair in compact_pairs),
        },
        "privacy": {
            "payload_content_included": False,
            "prompt_content_included": False,
            "tool_input_values_included": False,
            "tool_response_values_included": False,
            "assistant_message_included": False,
            "transcript_paths_included": False,
            "raw_ids_included": False,
            "retained": [
                "aggregate counts",
                "tool and Hook names",
                "timestamps and durations",
                "anonymous stable IDs",
                "payload field names and value shapes",
            ],
        },
    }
    cases = _build_cases(rows, pairing, agent_pairs, compact_pairs)
    summary["overview"]["typical_cases"] = len(cases)
    return summary, cases


def _safe_json(value: Any) -> str:
    return (
        json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _render_html(summary: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    payload = _safe_json({"summary": summary, "cases": cases})
    template = r'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'">
<title>Codex Lifecycle Hook 典型案例</title><style>
:root{--bg:#f3f6fb;--panel:#fff;--text:#172033;--muted:#64748b;--line:#dce3ed;--brand:#2256d8;--soft:#eaf0ff;--green:#087443;--amber:#8a4b08;--warn:#fff6df;--red:#b42318}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 Inter,system-ui,sans-serif}.shell{max-width:1500px;margin:auto;padding:20px}.hero{padding:24px 28px;border-radius:15px;color:white;background:linear-gradient(125deg,#142b5f,#2256d8 65%,#527cf0);box-shadow:0 8px 28px #192a4614}.hero h1{margin:0;font-size:26px}.hero p{margin:5px 0 0;color:#dbe6ff}.warning,.section{margin-top:14px;border:1px solid var(--line);border-radius:13px;background:var(--panel)}.warning{padding:12px 15px;border-color:#efcc83;color:#68400b;background:var(--warn)}.section{padding:20px;box-shadow:0 3px 16px #192a460b}.section h2{margin:0 0 5px;font-size:19px}.help{color:var(--muted);margin-bottom:13px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:10px}.card{padding:14px;border:1px solid var(--line);border-radius:11px;background:linear-gradient(#fff,#f9fbff)}.value{font-size:25px;font-weight:750}.label{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.barrow{display:grid;grid-template-columns:minmax(120px,1fr) auto;gap:8px;margin:8px 0}.bar{height:7px;margin-top:4px;border-radius:9px;background:#e9eef6;overflow:hidden}.bar span{display:block;height:100%;background:var(--brand)}.table-wrap{overflow:auto;border:1px solid var(--line);border-radius:10px}table{width:100%;border-collapse:collapse}th,td{padding:9px 10px;border-bottom:1px solid #e8edf4;text-align:left;vertical-align:top}th{background:#f7f9fc;color:#4b5b72;font-size:12px}.badge{display:inline-block;margin:1px 3px;padding:2px 7px;border:1px solid #d7deea;border-radius:999px;background:#f5f7fa;font-size:11px}.badge.ok{color:var(--green);background:#e7f8ef;border-color:#b7e2ca}.badge.warn{color:var(--amber);background:var(--warn);border-color:#efd69a}.cases{display:grid;grid-template-columns:repeat(auto-fit,minmax(390px,1fr));gap:12px}.case{padding:16px;border:1px solid var(--line);border-radius:12px;background:#fff}.case h3{margin:0 0 4px}.why{color:var(--muted)}.steps{margin-top:12px;border-left:2px solid #cbd8fa}.step{position:relative;margin:0 0 12px 14px}.step:before{content:"";position:absolute;left:-20px;top:5px;width:10px;height:10px;border-radius:50%;background:var(--brand)}.mono,code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;overflow-wrap:anywhere}.foot{color:var(--muted);font-size:12px}@media(max-width:850px){.shell{padding:10px}.grid{grid-template-columns:1fr}.cases{grid-template-columns:1fr}.section{padding:14px}}
</style></head><body><div class="shell"><header class="hero"><h1>Codex Lifecycle Hook 典型案例</h1><p>全量统计 · 脱敏案例 · 配对质量 · 工具与会话覆盖</p></header><div class="warning">HTML 展示不包含 prompt、命令/补丁正文、工具响应正文、assistant 消息、transcript 路径或原始 ID。对应的完整原始 JSONL 已单独保存在本地 <code>raw_cases/</code>，包含敏感 payload，报告服务器不会对外提供这些文件。缺失配对只代表“未观察到”，不证明执行失败。</div>
<section class="section"><h2>全局概览</h2><div class="help" id="range"></div><div class="cards" id="cards"></div></section>
<div class="grid"><section class="section"><h2>Hook 类型</h2><div id="hook-bars"></div></section><section class="section"><h2>按日覆盖</h2><div id="day-bars"></div></section></div>
<section class="section"><h2>工具调用与配对质量</h2><div class="help">Pre/Post 通过精确 session_id + tool_use_id 配对；延迟是 Hook 墙钟差，不等于纯工具执行时间。</div><div class="table-wrap"><table><thead><tr><th>工具</th><th>Pre / Post</th><th>完整配对</th><th>权限请求</th><th>P50 / P95</th></tr></thead><tbody id="tools"></tbody></table></div></section>
<section class="section"><h2>代表案例</h2><div class="help">案例取自真实记录，但只展示匿名标识和结构摘要。</div><div class="cases" id="cases"></div></section>
<section class="section"><h2>数据质量与隐私边界</h2><div class="grid"><div id="quality"></div><div id="privacy"></div></div></section><p class="foot" id="source"></p></div>
<script id="data" type="application/json">__DATA__</script><script>'use strict';const d=JSON.parse(document.getElementById('data').textContent),s=d.summary,o=s.overview;const e=v=>String(v??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');const n=v=>Number(v||0).toLocaleString('zh-CN');const ms=v=>v==null?'-':`${Number(v).toLocaleString('zh-CN',{maximumFractionDigits:2})} ms`;document.getElementById('range').textContent=`${o.first_event} → ${o.last_event}`;const cardData=[['Hook 事件',o.events],['Session',o.sessions],['Hook 类型',o.hook_types],['工具类型',o.tool_types],['完整工具配对',s.tool_pairing.complete_pairs],['配对率',`${(100*s.tool_pairing.complete_ratio_of_pre).toFixed(2)}%`],['子代理配对',s.subagent_pairing.complete_pairs],['典型案例',o.typical_cases]];document.getElementById('cards').innerHTML=cardData.map(x=>`<div class="card"><div class="value">${e(typeof x[1]==='number'?n(x[1]):x[1])}</div><div class="label">${e(x[0])}</div></div>`).join('');function bars(id,entries){const m=Math.max(1,...entries.map(x=>Number(x[1])));document.getElementById(id).innerHTML=entries.map(([k,v])=>`<div class="barrow"><div><span class="mono">${e(k)}</span><div class="bar"><span style="width:${Math.max(1,100*v/m)}%"></span></div></div><div>${e(n(v))}</div></div>`).join('')}bars('hook-bars',Object.entries(s.hook_counts));bars('day-bars',Object.entries(s.daily_counts));document.getElementById('tools').innerHTML=s.tools.map(t=>`<tr><td><code>${e(t.tool)}</code></td><td>${n(t.pre)} / ${n(t.post)}</td><td>${n(t.paired)}</td><td>${n(t.permission_requests)}</td><td>${e(ms(t.latency.p50_ms))} / ${e(ms(t.latency.p95_ms))}</td></tr>`).join('');document.getElementById('cases').innerHTML=d.cases.map(c=>`<article class="case"><div><span class="badge">${e(c.category)}</span></div><h3>${e(c.title)}</h3><div class="why">${e(c.why_typical)}</div><div>${Object.entries(c.metrics||{}).map(([k,v])=>`<span class="badge ${k.includes('duration')?'ok':''}">${e(k)}: ${e(v)}</span>`).join('')}</div><div class="mono">原始日志：${e(c.raw_log?.file||'-')} · 源行 ${e((c.raw_log?.source_line_numbers||[]).join(', '))}</div><div class="steps">${(c.steps||[]).map(x=>`<div class="step"><strong>${e(x.label)}</strong><div class="mono">${e(x.time)}</div><div>${e(x.detail)}</div></div>`).join('')}</div><details><summary>匿名关联证据</summary><pre>${e(JSON.stringify(c.evidence||{},null,2))}</pre></details></article>`).join('');const q=[['工具缺 Post',s.tool_pairing.missing_post],['工具缺 Pre',s.tool_pairing.missing_pre],['子代理缺 Start',s.subagent_pairing.missing_start],['子代理缺 Stop',s.subagent_pairing.missing_stop],['压缩缺 Pre',s.compact_pairing.missing_start],['压缩缺 Post',s.compact_pairing.missing_stop],['无效 JSON',s.source.invalid_records]];document.getElementById('quality').innerHTML=`<h3>观测完整性</h3>${q.map(x=>`<div>${e(x[0])}: <strong>${n(x[1])}</strong></div>`).join('')}`;document.getElementById('privacy').innerHTML=`<h3>展示保留字段</h3>${(s.privacy.retained||[]).map(x=>`<span class="badge ok">${e(x)}</span>`).join('')}<p>HTML payload content: <strong>${e(s.privacy.payload_content_included)}</strong></p><p>本地原始案例：<strong>${e(s.raw_case_archive?.case_files||0)}</strong> 份（含完整 payload）</p>`;document.getElementById('source').textContent=`source snapshot: ${s.source.snapshot_bytes} bytes · sha256 ${s.source.sha256} · generated ${s.generated_at}${s.source.grew_during_read?' · source continued growing during read':''}`;</script></body></html>'''
    return template.replace("__DATA__", payload)


def _render_markdown(summary: dict[str, Any], cases: list[dict[str, Any]]) -> str:
    overview = summary["overview"]
    pairing = summary["tool_pairing"]
    lines = [
        "# Codex Lifecycle Hook 典型案例摘要",
        "",
        "> 此摘要不包含 prompt、工具输入/响应正文、assistant 消息、transcript 路径或原始 ID。",
        "",
        f"- Hook 事件：{overview['events']:,}",
        f"- Session：{overview['sessions']}",
        f"- 时间范围：{overview['first_event']} → {overview['last_event']}",
        f"- 完整 Pre/Post 工具配对：{pairing['complete_pairs']:,}（{pairing['complete_ratio_of_pre']:.2%}）",
        f"- 缺少 Post：{pairing['missing_post']:,}；缺少 Pre：{pairing['missing_pre']:,}",
        "",
        "## Hook 类型",
        "",
        "| Hook | 数量 |",
        "|---|---:|",
    ]
    lines.extend(f"| `{name}` | {count:,} |" for name, count in summary["hook_counts"].items())
    lines.extend(["", "## 高频工具", "", "| 工具 | Pre | Post | 配对 | 权限请求 | P50 | P95 |", "|---|---:|---:|---:|---:|---:|---:|"])
    for tool in summary["tools"][:15]:
        latency = tool["latency"]
        lines.append(
            f"| `{tool['tool']}` | {tool['pre']:,} | {tool['post']:,} | {tool['paired']:,} | "
            f"{tool['permission_requests']:,} | {latency['p50_ms'] or 0:.2f} ms | {latency['p95_ms'] or 0:.2f} ms |"
        )
    lines.extend(["", "## 代表案例", ""])
    for index, case in enumerate(cases, start=1):
        lines.extend(
            [
                f"### {index}. {case['title']}",
                "",
                case["why_typical"],
                "",
                f"- 原始日志：`{case['raw_log']['file']}`",
                "- 源日志行："
                + ", ".join(str(value) for value in case["raw_log"]["source_line_numbers"]),
                *[
                    f"- `{step['label']}` · {step['time']} · {step['detail']}"
                    for step in case.get("steps") or []
                ],
                "",
            ]
        )
    lines.extend(
        [
            "## 解释边界",
            "",
            "- Pre/Post 的精确配对使用同一 `session_id + tool_use_id`。",
            "- PermissionRequest 只证明请求发生，不表示最终批准或拒绝。",
            "- 缺失 Post/Stop 只表示当前快照未观察到配对事件，不能直接判定失败。",
            "- 工具耗时是两个 Hook 墙钟时间之差，包含 Hook 调度开销。",
            "",
        ]
    )
    return "\n".join(lines)


def _write_private(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _case_filename(index: int, case: dict[str, Any]) -> str:
    tool = str((case.get("metrics") or {}).get("tool") or "")
    raw = "_".join(value for value in (str(case.get("category") or "case"), tool) if value)
    slug = "".join(
        character.lower() if character.isascii() and character.isalnum() else "_"
        for character in raw
    )
    slug = "_".join(part for part in slug.split("_") if part) or "case"
    return f"{index:02d}_{slug}.jsonl"


def _write_raw_cases(
    source_path: Path,
    source_summary: dict[str, Any],
    cases: list[dict[str, Any]],
    output_dir: Path,
) -> list[dict[str, Any]]:
    """Copy exact source JSONL lines for each selected case into a private folder."""

    specs: list[dict[str, Any]] = []
    selected_lines: set[int] = set()
    public_cases: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        line_numbers = [
            int(value)
            for value in case.get("_raw_line_numbers") or []
            if int(value) > 0
        ]
        filename = _case_filename(index, case)
        public = {key: value for key, value in case.items() if not key.startswith("_")}
        public["raw_log"] = {
            "file": f"raw_cases/{filename}",
            "source_line_numbers": line_numbers,
            "event_count": len(line_numbers),
            "contains_full_payload": True,
        }
        public_cases.append(public)
        specs.append(
            {
                "title": public.get("title"),
                "category": public.get("category"),
                "file": filename,
                "source_line_numbers": line_numbers,
            }
        )
        selected_lines.update(line_numbers)

    by_line: dict[int, bytes] = {}
    limit = int(source_summary["snapshot_bytes"])
    with source_path.open("rb") as stream:
        line_number = 0
        while stream.tell() < limit and selected_lines - by_line.keys():
            line = stream.readline()
            if not line or stream.tell() > limit:
                break
            line_number += 1
            if line_number in selected_lines:
                by_line[line_number] = line
    missing = selected_lines - by_line.keys()
    if missing:
        raise ShowcaseError(
            "cannot recover selected raw source lines: "
            + ", ".join(str(value) for value in sorted(missing))
        )

    raw_dir = output_dir / "raw_cases"
    raw_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        raw_dir.chmod(0o700)
    except OSError:
        pass
    for stale in raw_dir.glob("[0-9][0-9]_*.jsonl"):
        if stale.is_file():
            stale.unlink()
    for spec in specs:
        destination = raw_dir / spec["file"]
        destination.write_bytes(
            b"".join(by_line[number] for number in spec["source_line_numbers"])
        )
        try:
            destination.chmod(0o600)
        except OSError:
            pass

    index = {
        "schema_version": "codexscope.lifecycle-hook-raw-cases.v1",
        "warning": (
            "这些 JSONL 是从全局 Hook spool 原样摘出的敏感记录，包含完整 payload；"
            "不要通过 HTTP 暴露或发送到非可信环境。"
        ),
        "source_snapshot_sha256": source_summary["sha256"],
        "source_snapshot_bytes": source_summary["snapshot_bytes"],
        "cases": specs,
    }
    _write_private(raw_dir / "index.json", json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    return public_cases


def build(source_path: Path, output_dir: Path) -> Path:
    source_path = source_path.expanduser().resolve()
    rows, source = _read_snapshot(source_path)
    summary, cases = _summary(rows, source)
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and not output_dir.is_dir():
        raise ShowcaseError(f"output path is not a directory: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        output_dir.chmod(0o700)
    except OSError:
        pass
    cases = _write_raw_cases(source_path, source, cases, output_dir)
    summary["raw_case_archive"] = {
        "directory": "raw_cases",
        "case_files": len(cases),
        "contains_full_payloads": True,
        "served_by_codexscope_report_server": False,
    }
    _write_private(output_dir / "summary.json", json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    _write_private(output_dir / "typical_cases.json", json.dumps(cases, ensure_ascii=False, indent=2) + "\n")
    _write_private(output_dir / "summary.md", _render_markdown(summary, cases))
    timeline = output_dir / "timeline.html"
    _write_private(timeline, _render_html(summary, cases))
    return timeline


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        timeline = build(args.source, args.out)
    except ShowcaseError as exc:
        print(f"Cannot build Hook showcase: {exc}", file=sys.stderr)
        return 2
    print(timeline)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
