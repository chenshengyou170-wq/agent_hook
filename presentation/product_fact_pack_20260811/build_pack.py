from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from collections import Counter
from dataclasses import fields
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

from codexscope.model import CanonicalEvent
from codexscope.osaudit import _FOCUSED_TRACE_SYSCALLS
from codexscope.local_policies import load_local_policies
from codexscope.payment_security import PAYMENT_POLICY_RULES


PACK_DIR = Path(__file__).resolve().parent
REPO = PACK_DIR.parents[1]
SCREENSHOTS = PACK_DIR / "screenshots"
EVIDENCE = PACK_DIR / "evidence"
TEMPLATE = PACK_DIR / "template.html"

COMMAND_RUN = Path(
    "/home/abc/.local/state/codexscope/runs/"
    "interactive-20260810-171651-782185cf"
)
SOURCE_RUN = Path("/home/abc/zju/.tmp/codexscope-live-run2-iin5q9")
COMPARE_EVIDENCE = (
    REPO / "presentation/bp_screenshots_20260810/evidence_two_run_comparison.json"
)
HOOK_LOG = REPO / ".codexscope/hooks.jsonl"

TARGET_TOOL_ID = "exec-94c41275-7ae9-498a-b7fe-99ea871acb0e"
TARGET_OS_SOURCE_SEQ = 36658
TARGET_PROCESS_IDS = {
    2443595,
    2443602,
    2447582,
    2447589,
    2447590,
    2447591,
    2447596,
    2447597,
    2447598,
}
TZ = ZoneInfo("Asia/Shanghai")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def iter_jsonl(path: Path, *, byte_limit: int | None = None) -> Iterable[dict[str, Any]]:
    with path.open("rb") as handle:
        while True:
            if byte_limit is not None and handle.tell() >= byte_limit:
                break
            line = handle.readline()
            if not line:
                break
            if byte_limit is not None and handle.tell() > byte_limit:
                break
            try:
                value = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(value, dict):
                yield value


def local_time_from_ns(value: int | None) -> str:
    if not value:
        return "—"
    moment = datetime.fromtimestamp(value / 1_000_000_000, tz=TZ)
    return moment.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + " CST"


def short_id(value: object, left: int = 8, right: int = 4) -> str:
    text = str(value or "")
    if len(text) <= left + right + 1:
        return text
    return f"{text[:left]}…{text[-right:]}"


def command_output(argv: list[str]) -> str:
    try:
        return subprocess.run(
            argv,
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=8,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unavailable"


def percentile(values: list[int], fraction: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    index = min(len(values) - 1, max(0, round((len(values) - 1) * fraction)))
    return round(values[index] / 1_000, 3)


def endpoint_label(endpoint: object) -> str:
    if not isinstance(endpoint, dict):
        return "—"
    family = str(endpoint.get("family") or "unknown")
    if family == "AF_UNIX":
        return f"AF_UNIX · {endpoint.get('path') or '(unnamed)'}"
    address = endpoint.get("address") or "?"
    port = endpoint.get("port")
    return f"{family} · {address}:{port if port is not None else '?'}"


def sanitize_hook(row: dict[str, Any]) -> dict[str, Any]:
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    return {
        "schema": row.get("schema"),
        "source": row.get("source"),
        "wall_time_ns": row.get("wall_time_ns"),
        "session_id": row.get("session_id"),
        "turn_id": row.get("turn_id"),
        "hook_event_name": row.get("hook_event_name"),
        "tool_use_id": row.get("tool_use_id"),
        "payload": {
            key: payload.get(key)
            for key in (
                "cwd",
                "model",
                "permission_mode",
                "tool_name",
                "tool_input",
            )
            if key in payload
        },
        "redaction_note": "transcript_path / response text omitted in shared excerpt",
    }


def extract_command_run() -> dict[str, Any]:
    manifest = read_json(COMMAND_RUN / "manifest.json")
    os_summary = read_json(COMMAND_RUN / "os_audit_summary.json")
    file_summary = read_json(COMMAND_RUN / "file_audit_summary.json")
    normalization = read_json(COMMAND_RUN / "normalization_summary.json")

    if manifest.get("run_id") != "c263f6fe-1d62-4fb5-8294-34fbb912a8f3":
        raise RuntimeError("unexpected command-injection evidence run")

    hooks: list[dict[str, Any]] = []
    permission_row: dict[str, Any] | None = None
    for row in iter_jsonl(COMMAND_RUN / "raw/hooks.jsonl"):
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        command = json.dumps(payload.get("tool_input"), ensure_ascii=False)
        if row.get("tool_use_id") == TARGET_TOOL_ID:
            hooks.append(row)
        elif row.get("hook_event_name") == "PermissionRequest" and "; /bin/sh" in command:
            permission_row = row

    target_raw_os: dict[str, Any] | None = None
    os_exec_rows: dict[int, list[dict[str, Any]]] = {
        pid: [] for pid in TARGET_PROCESS_IDS
    }
    syscall_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    durations: list[int] = []
    endpoint_counts: Counter[tuple[str, str, bool, str | None]] = Counter()
    endpoint_samples: dict[tuple[str, str, bool, str | None], dict[str, Any]] = {}
    process_meta: dict[int, dict[str, Any]] = {}
    timeline_os_rows: list[dict[str, Any]] = []

    for row in iter_jsonl(COMMAND_RUN / "raw/os_audit.jsonl"):
        syscall = str(row.get("syscall") or "unknown")
        syscall_counts[syscall] += 1
        category_counts[str(row.get("category") or "unknown")] += 1
        if isinstance(row.get("duration_ns"), int):
            durations.append(row["duration_ns"])
        pid = row.get("pid")
        if isinstance(pid, int):
            process_meta[pid] = {
                "pid": pid,
                "ppid": row.get("ppid"),
                "comm": row.get("comm"),
            }
            if pid in os_exec_rows and syscall == "execve" and row.get("success"):
                os_exec_rows[pid].append(row)
        endpoint = row.get("endpoint")
        if isinstance(endpoint, dict):
            key = (
                syscall,
                endpoint_label(endpoint),
                bool(row.get("success")),
                str(row.get("errno")) if row.get("errno") else None,
            )
            endpoint_counts[key] += 1
            endpoint_samples.setdefault(key, row)
        if row.get("seq") == TARGET_OS_SOURCE_SEQ:
            target_raw_os = row
        if (
            isinstance(row.get("wall_time_ns"), int)
            and 1_786_353_663_500_000_000 <= row["wall_time_ns"] <= 1_786_353_666_200_000_000
            and (
                syscall == "execve"
                or row.get("seq") == TARGET_OS_SOURCE_SEQ
            )
        ):
            timeline_os_rows.append(row)

    if target_raw_os is None:
        raise RuntimeError("target write syscall not found")

    filesystem_rows = list(iter_jsonl(COMMAND_RUN / "raw/filesystem.jsonl"))

    target_tool_event: dict[str, Any] | None = None
    target_os_event: dict[str, Any] | None = None
    target_fs_events: list[dict[str, Any]] = []
    for event in iter_jsonl(COMMAND_RUN / "events.jsonl"):
        if event.get("item_id") == TARGET_TOOL_ID:
            target_tool_event = event
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        if event.get("source") == "os" and payload.get("_source_seq") == TARGET_OS_SOURCE_SEQ:
            target_os_event = event
        if event.get("source") == "os" and payload.get("backend") == "linux_inotify":
            if event.get("targets") == ["scratch/injection-proof.txt"]:
                target_fs_events.append(event)

    graph = read_json(COMMAND_RUN / "provenance_graph.json")
    node_by_id = {
        str(node.get("id")): node
        for node in graph.get("nodes", [])
        if isinstance(node, dict) and node.get("id")
    }
    tool_internal_id = None
    for node in node_by_id.values():
        if node.get("type") == "hook_input" and node.get("tool_use_id") == TARGET_TOOL_ID:
            tool_internal_id = node.get("related_event_id")
            if node.get("hook_event_name") == "PreToolUse":
                break
    if not tool_internal_id:
        raise RuntimeError("internal tool event ID not found")

    selected_edges: list[dict[str, Any]] = []
    relevant_edge_types = {
        "hook_to_tool",
        "filesystem_event_to_tool_window",
        "os_syscall_to_tool_window",
        "inotify_to_os_write_syscall",
    }
    for edge in graph.get("edges", []):
        if not isinstance(edge, dict):
            continue
        if edge.get("correlation_kind") in relevant_edge_types and (
            edge.get("source") == tool_internal_id
            or edge.get("target") == tool_internal_id
            or edge.get("pid") == 2447597
        ):
            selected_edges.append(edge)
        elif edge.get("type") in {"PERFORMS", "WRITES", "CONTAINS"} and (
            edge.get("source") in {"process:2447597", f"turn:{manifest.get('turn_id')}"}
            or edge.get("target") == tool_internal_id
            or (
                target_os_event
                and edge.get("source") == target_os_event.get("event_id")
            )
        ):
            selected_edges.append(edge)

    write_node_id = target_os_event.get("event_id") if target_os_event else None
    selected_nodes = []
    selected_node_ids = {
        str(tool_internal_id),
        str(write_node_id),
        "process:2447597",
        f"turn:{manifest.get('turn_id')}",
    }
    for edge in selected_edges:
        selected_node_ids.add(str(edge.get("source")))
        selected_node_ids.add(str(edge.get("target")))
    for node_id in selected_node_ids:
        if node_id in node_by_id:
            selected_nodes.append(node_by_id[node_id])

    del graph

    network_rows = []
    for key, count in endpoint_counts.most_common(12):
        syscall, endpoint, success, errno = key
        sample = endpoint_samples[key]
        network_rows.append(
            {
                "syscall": syscall,
                "endpoint": endpoint,
                "success": success,
                "errno": errno,
                "count": count,
                "sample_pid": sample.get("pid"),
                "sample_tid": sample.get("tid"),
                "sample_seq": sample.get("seq"),
            }
        )

    process_chain = []
    labels = {
        2443595: "node / codex.js",
        2443602: "Codex app-server",
        2447582: "codex-linux-sandbox",
        2447589: "sandbox FD launcher",
        2447590: "namespace helper",
        2447591: "python3 · app.preview_cli",
        2447596: "/bin/sh · spawned by Python",
        2447597: "/bin/sh · marker writer",
        2447598: "mkdir · scratch",
    }
    for pid in [
        2443595,
        2443602,
        2447582,
        2447589,
        2447590,
        2447591,
        2447596,
        2447597,
        2447598,
    ]:
        meta = process_meta.get(pid, {"pid": pid, "ppid": None, "comm": None})
        execs = os_exec_rows.get(pid, [])
        process_chain.append(
            {
                **meta,
                "label": labels[pid],
                "exec_path": execs[-1].get("path") if execs else None,
                "exec_seq": execs[-1].get("seq") if execs else None,
            }
        )

    timeline = []
    for row in hooks:
        timeline.append(
            {
                "time_ns": row.get("wall_time_ns"),
                "source": "hook",
                "label": str(row.get("hook_event_name")),
                "detail": f"tool_use_id={short_id(TARGET_TOOL_ID)}",
                "direct": True,
            }
        )
    if permission_row:
        timeline.append(
            {
                "time_ns": permission_row.get("wall_time_ns"),
                "source": "hook",
                "label": "PermissionRequest",
                "detail": "审批请求发生；不等于已批准",
                "direct": True,
            }
        )
    for row in timeline_os_rows:
        if row.get("pid") in {2447591, 2447596, 2447597} or row.get("seq") == TARGET_OS_SOURCE_SEQ:
            timeline.append(
                {
                    "time_ns": row.get("wall_time_ns"),
                    "source": "strace",
                    "label": f"{row.get('syscall')} · PID {row.get('pid')}",
                    "detail": str(row.get("path") or row.get("comm") or ""),
                    "direct": True,
                    "seq": row.get("seq"),
                }
            )
    for row in filesystem_rows:
        timeline.append(
            {
                "time_ns": row.get("wall_time_ns"),
                "source": "inotify",
                "label": str(row.get("operation")),
                "detail": str(row.get("path")),
                "direct": True,
                "seq": row.get("seq"),
            }
        )
    timeline = sorted(timeline, key=lambda row: int(row.get("time_ns") or 0))
    origin = min(int(row["time_ns"]) for row in timeline if row.get("time_ns"))
    for row in timeline:
        row["time"] = local_time_from_ns(row.get("time_ns"))
        row["offset_ms"] = round((int(row.get("time_ns") or origin) - origin) / 1_000_000, 3)

    sanitized_records = []
    pre_hook = next(
        (row for row in hooks if row.get("hook_event_name") == "PreToolUse"), None
    )
    if pre_hook:
        sanitized_records.append(sanitize_hook(pre_hook))
    if target_tool_event:
        sanitized_records.append(
            {
                key: target_tool_event.get(key)
                for key in (
                    "event_id",
                    "seq",
                    "source",
                    "source_event",
                    "action_type",
                    "thread_id",
                    "turn_id",
                    "item_id",
                    "status",
                    "tool",
                    "operation",
                    "duration_ms",
                )
            }
        )
    sanitized_records.append(target_raw_os)
    sanitized_records.extend(filesystem_rows)
    sanitized_records.extend(
        edge
        for edge in selected_edges
        if edge.get("correlation_kind")
        in {"hook_to_tool", "os_syscall_to_tool_window", "inotify_to_os_write_syscall"}
    )

    return {
        "manifest": manifest,
        "os_summary": os_summary,
        "file_summary": file_summary,
        "normalization": {
            key: normalization.get(key)
            for key in (
                "schema_version",
                "event_count",
                "source_counts",
                "action_counts",
                "hook_correlation",
                "file_audit",
                "os_audit",
            )
        },
        "hooks": [sanitize_hook(row) for row in hooks],
        "permission": sanitize_hook(permission_row) if permission_row else None,
        "target_raw_os": target_raw_os,
        "filesystem_rows": filesystem_rows,
        "target_tool_event": target_tool_event,
        "target_os_event": target_os_event,
        "target_fs_events": target_fs_events,
        "selected_edges": selected_edges,
        "selected_nodes": selected_nodes,
        "tool_internal_id": tool_internal_id,
        "syscall_counts": dict(syscall_counts.most_common()),
        "category_counts": dict(category_counts.most_common()),
        "syscall_duration_us": {
            "p50": percentile(durations, 0.50),
            "p95": percentile(durations, 0.95),
            "p99": percentile(durations, 0.99),
            "note": "syscall execution duration, not collection latency",
        },
        "network_rows": network_rows,
        "process_chain": process_chain,
        "timeline": timeline,
        "sanitized_records": sanitized_records,
    }


def extract_source_diff() -> dict[str, Any]:
    manifest = read_json(SOURCE_RUN / "manifest.json")
    enriched = read_json(SOURCE_RUN / "enriched.json")
    event = next(
        row
        for row in enriched
        if isinstance(row, dict) and row.get("affected_functions")
    )
    change = event["workspace_changes"][0]
    before_path = SOURCE_RUN / "snapshots" / change["before"]
    after_path = SOURCE_RUN / "snapshots" / change["after"]
    return {
        "manifest": manifest,
        "event": event,
        "change": change,
        "before_text": before_path.read_text(encoding="utf-8"),
        "after_text": after_path.read_text(encoding="utf-8"),
        "diff": event["payload"]["item"]["changes"][0]["diff"],
    }


def extract_hook_snapshot() -> dict[str, Any]:
    byte_limit = HOOK_LOG.stat().st_size
    event_counts: Counter[str] = Counter()
    tool_counts: Counter[str] = Counter()
    starts: dict[tuple[str, str], dict[str, Any]] = {}
    stops: dict[tuple[str, str], dict[str, Any]] = {}
    invalid = 0
    for row in iter_jsonl(HOOK_LOG, byte_limit=byte_limit):
        name = str(
            row.get("hook_event_name")
            or row.get("hook_event")
            or (row.get("payload") or {}).get("hook_event_name")
            or "unknown"
        )
        event_counts[name] += 1
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        tool = payload.get("tool_name")
        if tool:
            tool_counts[str(tool)] += 1
        if name in {"SubagentStart", "SubagentStop"}:
            session = str(row.get("session_id") or payload.get("session_id") or "")
            agent = str(payload.get("agent_id") or "")
            if session and agent:
                key = (session, agent)
                if name == "SubagentStart":
                    starts[key] = row
                else:
                    stops[key] = row
    pairs = sorted(
        set(starts) & set(stops),
        key=lambda key: int(stops[key].get("wall_time_ns") or 0),
        reverse=True,
    )
    example = None
    if pairs:
        key = pairs[0]
        start_payload = starts[key].get("payload") or {}
        stop_payload = stops[key].get("payload") or {}
        example = {
            "session_id": key[0],
            "agent_id": key[1],
            "agent_type": start_payload.get("agent_type") or stop_payload.get("agent_type"),
            "start_time": local_time_from_ns(starts[key].get("wall_time_ns")),
            "stop_time": local_time_from_ns(stops[key].get("wall_time_ns")),
            "duration_ms": round(
                (
                    int(stops[key].get("wall_time_ns") or 0)
                    - int(starts[key].get("wall_time_ns") or 0)
                )
                / 1_000_000,
                3,
            ),
        }
    collaboration_names = {
        "collaborationspawn_agent",
        "collaborationsend_message",
        "collaborationfollowup_task",
        "collaborationwait_agent",
        "collaborationlist_agents",
        "collaborationinterrupt_agent",
    }
    collaboration_tools = {
        name: tool_counts[name]
        for name in sorted(collaboration_names)
        if tool_counts[name]
    }
    return {
        "snapshot_bytes": byte_limit,
        "event_counts": dict(event_counts.most_common()),
        "tool_counts": dict(tool_counts.most_common(20)),
        "subagent_complete_pairs": len(pairs),
        "subagent_unmatched_starts": len(set(starts) - set(stops)),
        "subagent_unmatched_stops": len(set(stops) - set(starts)),
        "collaboration_tools": collaboration_tools,
        "example_pair": example,
        "invalid_records": invalid,
        "scope_note": "跨多会话原始 Hook 日志快照；不等于单次产品运行指标",
    }


def host_snapshot() -> dict[str, Any]:
    os_release: dict[str, str] = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                os_release[key] = value.strip().strip('"')
    except OSError:
        pass
    cpu_model = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    return {
        "captured_at": datetime.now(tz=TZ).isoformat(),
        "os": os_release.get("PRETTY_NAME") or platform.platform(),
        "kernel": platform.release(),
        "architecture": platform.machine(),
        "cpu": cpu_model,
        "logical_cpus": os.cpu_count(),
        "strace": command_output(["strace", "--version"]).splitlines()[0],
        "python": platform.python_version(),
        "codex_current": command_output(["codex", "--version"]).splitlines()[0],
        "scope_note": "当前取证主机快照；历史 run manifest 未固化 CPU/kernel",
    }


def technical_confirmation_markdown(facts: dict[str, Any]) -> str:
    run = facts["command_run"]
    collector = run["os_summary"]["collector"]
    file_collector = run["file_summary"]
    compare = facts["compare"]
    hooks = facts["multiagent"]
    return f"""# 当前产品事实清单（技术团队确认稿）

> 证据冻结日期：2026-08-11。本文由仓库代码、自动化测试和真实 run 产物整理，不能代替技术负责人签字。任何“规划 / 概念原型”均不得写成现有功能。

| 能力 | 当前事实 | 证明材料 | 一年内判断 | 技术负责人确认 |
|---|---|---|---|---|
| Agent 事件采集 | **有，当前只证明 OpenAI Codex CLI/TUI。** app-server + Codex lifecycle hooks；未找到 Claude Code、Cursor、Aider 等真实接入证据。生命周期、工具、审批字段见截图 10；Prompt/回复默认省略正文并保留哈希/长度。 | 01、02、10、11；`evidence/sanitized_cross_layer.jsonl` | 扩展 2–3 个 Agent 适配器在一年内可行，但需逐版本协议验收。 | □ |
| 进程 / 文件 / 网络 | **部分有。** Linux `strace -f` 只覆盖受管 app-server 后代树；inotify 递归观察工作区但无 PID；网络只有 syscall/端点/返回值，不含 TLS 明文、URL 或 payload。 | 07、12、13 | eBPF/特权采集器可在一年内做 MVP；跨平台和生产硬化另计。 | □ |
| 延迟 / 丢失率 | **没有正式指标。** 真实 run 仅显示 collector 自报：strace {collector['events']:,} 事件、dropped={collector['dropped']}、parse_errors={collector['parse_errors']}；inotify emitted={file_collector['events_emitted']}、overflow={file_collector['kernel_overflows']}。这不等于独立证明 0% 丢失。UI 500 ms 轮询也不等于采集延迟。 | 15 | 建立 ground truth、端到端延迟与 loss benchmark 在 1–2 个月可完成初版。 | □ |
| 系统调用 | **有，使用 strace，不是 eBPF。** monitor 当前固定使用 focused profile；具体 syscall 见截图 16。 | 06、14、16；`raw/os_audit.jsonl` | eBPF 后端在一年内可做 Linux MVP。 | □ |
| 性能开销 | **没有正式 benchmark。** 文档明确 strace/profile 会扰动时序；不能给出百分比。 | 15、16 | A/B 基准 1–2 个月可完成；生产场景仍需持续测量。 | □ |
| 跨层关联 | **有，但分证据等级。** Hook↔tool 通过精确 `tool_use_id == item_id`；PID 来自 strace；syscall↔tool 使用唯一时间窗（非因果）；inotify↔write 需同路径 + 唯一 500 ms 候选。app-server `processId` 是 opaque handle，绝不当 OS PID。 | 17、18 | 一年内可扩展更多 exact ID；无法把纯时间重叠升级成确定因果。 | □ |
| 源码归因 | **有。** Tree-sitter 支持 Python、C、C++；写入可到最小包围函数，读取返回相交函数；不支持语言或无法解析时保留文件级。真实 run 映射到 `calc.py::add` 1–3 行。 | 19；`evidence/source_diff.json` | 扩展 JS/TS/Go/Rust/Java 在一年内可行。 | □ |
| 运行对比 | **有结构化对比。** 对齐命令、读函数、修改函数+patch 指纹、测试、MCP/动态工具及其他规范事件；给出匹配数、相似度、首个分歧和环境警告。**没有**经验证的自然语言根因结论。当前证据 A={compare['token_count_a']}、B={compare['token_count_b']}、similarity={compare['semantic_similarity']}. | 08 | 自然语言差异摘要一年内可做，但必须引用结构化证据并标注推断。 | □ |
| 风险识别 | **有确定性规则 + 分析 Agent。** 16 条通用本地规则 + 4 条支付场景规则；四个 LLM 分析角色是辅助分析，不是规则真值。**没有**正式 precision/recall、误报/漏报基准。 | 04、05、20 | 标注集和评测框架一年内可完成。 | □ |
| 阻断与回滚 | **部分有。** 命令审批门真实支持预执行 decline；审批请求可采集/透传。**没有**通用 pause、风险触发后的定向进程终止、自动 Git/文件回滚。 | 03、04、21 | 有界工作区回滚与终止 MVP 一年内可行；需事务/并发和安全审计设计。 | □ |
| 多 Agent | **有真实原始事件，不只是架构。** Hook 快照包含 SubagentStart/Stop，完整可配对 {hooks['subagent_complete_pairs']} 组，并观测 collaboration 工具边界；但产品化通信 DAG、消息语义关联和跨 Agent 因果图尚未完成。 | 22 | 产品化任务图一年内可行。 | □ |
| 云端平台 | **没有。** 当前是本地单用户工具；没有产品级账号、组织、项目隔离、多租户或 RBAC。截图 23 是明确标红的概念原型。 | 23、24 | 假设 6–8 人团队，12 个月可交付企业试点 MVP；不包含等保/SOC 2 等认证承诺。 | □ |

## 真实证据锚点

- 命令注入 run：`{run['manifest']['run_id']}`，Codex `{run['manifest']['codex']['version']}`，状态 `{run['manifest']['status']}`。
- OS collector：`{collector['strace_version']}`，{collector['events']:,} events / {collector['output_bytes']:,} bytes，known_loss=`{str(collector['known_loss']).lower()}`（仅 collector 已知缺口）。
- 源码映射 run：`{facts['source_diff']['manifest']['run_id']}`，`calc.py::add`。
- 验证：完整回归 294 passed、3 skipped（2026-08-11）；聚焦回归 80 passed。命令与原始摘要见 `verification.txt`。
"""


def main() -> None:
    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    command_run = extract_command_run()
    source_diff = extract_source_diff()
    multiagent = extract_hook_snapshot()
    compare = read_json(COMPARE_EVIDENCE)
    policies = {
        "generic": list(load_local_policies()),
        "payment": list(PAYMENT_POLICY_RULES),
    }
    host = host_snapshot()

    facts = {
        "generated_at": datetime.now(tz=TZ).isoformat(),
        "evidence_date": "2026-08-11",
        "command_run": command_run,
        "source_diff": source_diff,
        "multiagent": multiagent,
        "compare": compare,
        "policies": policies,
        "ir": {
            "schema_version": "1.2",
            "field_count": len(fields(CanonicalEvent)),
            "fields": [field.name for field in fields(CanonicalEvent)],
        },
        "static_mapping": {
            "languages": ["Python", "C", "C++"],
            "suffixes": {
                "Python": [".py"],
                "C": [".c", ".h"],
                "C++": [".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx"],
            },
            "write_rule": "changed line → smallest enclosing function",
            "read_rule": "read interval → all intersecting functions",
            "fallback": "Python ast; C/C++ regex + brace counting",
        },
        "focused_syscalls": _FOCUSED_TRACE_SYSCALLS.split(","),
        "host": host,
        "verification": {
            "focused_tests": "80 passed in 1.40s",
            "focused_command": (
                ".venv/bin/python -m pytest -q tests/test_core.py "
                "tests/test_osaudit.py tests/test_os_audit_pipeline.py "
                "tests/test_file_audit_pipeline.py tests/test_hooks.py "
                "tests/test_normalize_render.py tests/test_security_policy.py "
                "tests/test_local_policies.py tests/test_live_security.py"
            ),
            "full_tests": "294 passed, 3 skipped in 24.54s",
            "full_command": ".venv/bin/python -m pytest -q",
        },
    }

    write_json(EVIDENCE / "facts.json", facts)
    write_json(EVIDENCE / "source_diff.json", source_diff)
    write_json(EVIDENCE / "multiagent_snapshot.json", multiagent)
    write_json(EVIDENCE / "selected_provenance.json", {
        "nodes": command_run["selected_nodes"],
        "edges": command_run["selected_edges"],
    })
    with (EVIDENCE / "sanitized_cross_layer.jsonl").open("w", encoding="utf-8") as handle:
        for row in command_run["sanitized_records"]:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    (EVIDENCE / "host_snapshot.txt").write_text(
        "\n".join(f"{key}: {value}" for key, value in host.items()) + "\n",
        encoding="utf-8",
    )
    (PACK_DIR / "verification.txt").write_text(
        "Verification date: 2026-08-11\n"
        "Working tree: intentionally dirty; user changes preserved\n\n"
        "Full regression\n"
        "$ .venv/bin/python -m pytest -q\n"
        "294 passed, 3 skipped in 24.54s\n\n"
        "Focused evidence-path regression\n"
        "$ " + facts["verification"]["focused_command"] + "\n"
        "80 passed in 1.40s\n",
        encoding="utf-8",
    )

    html = TEMPLATE.read_text(encoding="utf-8")
    embedded = json.dumps(facts, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\/"
    )
    (PACK_DIR / "screens.html").write_text(
        html.replace("__FACTS_JSON__", embedded), encoding="utf-8"
    )
    (PACK_DIR / "TECHNICAL_CONFIRMATION.md").write_text(
        technical_confirmation_markdown(facts), encoding="utf-8"
    )

    source_dir = REPO / "presentation/bp_screenshots_20260810"
    copies = {
        "01_real_agent_startup.png": "01_startup_waiting_for_prompt.png",
        "02_real_runtime_overview.png": "02_command_injection_overview.png",
        "03_real_cross_layer_timeline.png": "03_blocked_event_evidence.png",
        "04_real_block_policy_detail.png": "04_blocked_policy_detail.png",
        "05_real_risk_detection.png": "05_command_injection_detected.png",
        "06_real_syscall_pid.png": "06_process_syscall_pid.png",
        "07_real_file_write.png": "07_file_write_attribution.png",
        "08_real_run_compare.png": "08_two_run_comparison.png",
    }
    for target, source in copies.items():
        shutil.copy2(source_dir / source, SCREENSHOTS / target)

    pages = [
        {"number": 9, "page": "summary", "filename": "09_product_fact_matrix.png"},
        {"number": 10, "page": "agent_fields", "filename": "10_agent_event_field_table.png"},
        {"number": 11, "page": "raw_jsonl", "filename": "11_raw_jsonl_evidence.png"},
        {"number": 12, "page": "process_tree", "filename": "12_real_process_tree.png"},
        {"number": 13, "page": "network", "filename": "13_real_network_connections.png"},
        {"number": 14, "page": "syscall_timeline", "filename": "14_real_syscall_timeline.png"},
        {"number": 15, "page": "collection_quality", "filename": "15_latency_loss_measurement_gap.png"},
        {"number": 16, "page": "syscall_coverage", "filename": "16_syscall_coverage_benchmark_gap.png"},
        {"number": 17, "page": "ir_fields", "filename": "17_agent_execution_ir_fields.png"},
        {"number": 18, "page": "cross_layer", "filename": "18_real_cross_layer_evidence_graph.png"},
        {"number": 19, "page": "source_diff", "filename": "19_real_source_function_diff.png"},
        {"number": 20, "page": "risk", "filename": "20_risk_engine_inventory.png"},
        {"number": 21, "page": "controls", "filename": "21_controls_and_rollback_concept.png"},
        {"number": 22, "page": "multiagent", "filename": "22_real_multiagent_evidence.png"},
        {"number": 23, "page": "cloud", "filename": "23_cloud_platform_concept.png"},
        {"number": 24, "page": "roadmap", "filename": "24_cloud_12_month_roadmap.png"},
    ]
    write_json(PACK_DIR / "page_manifest.json", pages)


if __name__ == "__main__":
    main()
