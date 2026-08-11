#!/usr/bin/env python3
"""Build an explicitly non-causal, multi-dataset CodexScope showcase report."""

from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parents[2]
FIXTURE_ROOT = SCRIPT_DIR.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from codexscope.provenance import build_provenance  # noqa: E402
from codexscope.render import render_timeline  # noqa: E402
from codexscope.storage import atomic_json_dump, write_jsonl  # noqa: E402


HIGH_LEVEL_DATASET = "hook-demo"
RUNTIME_DATASET = "runtime-complex-demo"
OS_DATASET = "os-audit-demo"

HIGH_LEVEL_SOURCE = FIXTURE_ROOT / "demo_run" / "enriched.json"
RUNTIME_SOURCE = SCRIPT_DIR / "runtime_functions.jsonl"
OS_SOURCE = SCRIPT_DIR / "os_events.jsonl"
OS_COLLECTOR_SOURCE = SCRIPT_DIR / "os_collector_summary.json"
DEFAULT_OUTPUT = SCRIPT_DIR / "run"

REFERENCE_FIELDS = ("related_event_id", "parent_event_id", "caller_event_id")


class ShowcaseBuildError(RuntimeError):
    """Raised when a source snapshot cannot form an honest showcase."""


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Combine independent high-level/Hook, runtime-function, and syscall "
            "snapshots into one explicitly non-causal CodexScope HTML showcase."
        )
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"output run directory (default: {DEFAULT_OUTPUT})",
    )
    return parser.parse_args(argv)


def _load_json_array(path: Path, *, label: str) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ShowcaseBuildError(f"{label} not found: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ShowcaseBuildError(f"cannot read {label} {path}: {exc}") from exc
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise ShowcaseBuildError(f"{label} must be a JSON array of objects: {path}")
    return value


def _load_jsonl(path: Path, *, label: str) -> list[dict[str, Any]]:
    if not path.is_file():
        if path == RUNTIME_SOURCE:
            raise ShowcaseBuildError(
                "runtime snapshot not found: "
                f"{path}. Place canonical function_call JSONL at that exact path "
                "before building the showcase."
            )
        raise ShowcaseBuildError(f"{label} not found: {path}")
    rows: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ShowcaseBuildError(
                        f"invalid JSON in {label} at {path}:{line_number}: {exc}"
                    ) from exc
                if not isinstance(row, dict):
                    raise ShowcaseBuildError(
                        f"expected a JSON object in {label} at {path}:{line_number}"
                    )
                rows.append(row)
    except OSError as exc:
        raise ShowcaseBuildError(f"cannot read {label} {path}: {exc}") from exc
    if not rows:
        raise ShowcaseBuildError(f"{label} is empty: {path}")
    return rows


def _validate_action_types(
    rows: Iterable[dict[str, Any]],
    *,
    label: str,
    required: str | None = None,
    excluded: set[str] | None = None,
) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    rejected: Counter[str] = Counter()
    for row in rows:
        action_type = str(row.get("action_type") or row.get("kind") or "")
        if required is not None and action_type != required:
            rejected[action_type or "<missing>"] += 1
            continue
        if excluded and action_type in excluded:
            continue
        selected.append(row)
    if rejected:
        detail = ", ".join(f"{kind}={count}" for kind, count in sorted(rejected.items()))
        raise ShowcaseBuildError(
            f"{label} must contain only action_type={required!r}; found {detail}"
        )
    if not selected:
        expected = required or "eligible high-level/Hook actions"
        raise ShowcaseBuildError(f"{label} contains no {expected}")
    return selected


def _rewrite_known_event_ids(value: Any, id_map: dict[str, str]) -> Any:
    """Deep-copy a value while rewriting exact references to component event IDs."""

    if isinstance(value, str):
        return id_map.get(value, value)
    if isinstance(value, list):
        return [_rewrite_known_event_ids(item, id_map) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _rewrite_known_event_ids(item, id_map)
            for key, item in value.items()
        }
    return copy.deepcopy(value)


def _copy_component(
    source_rows: list[dict[str, Any]], source_dataset: str
) -> list[dict[str, Any]]:
    id_map: dict[str, str] = {}
    for index, row in enumerate(source_rows, start=1):
        source_id = str(row.get("event_id") or row.get("action_id") or "")
        if not source_id:
            raise ShowcaseBuildError(
                f"{source_dataset} row {index} has no event_id/action_id"
            )
        if source_id in id_map:
            raise ShowcaseBuildError(
                f"{source_dataset} contains duplicate event ID {source_id!r}"
            )
        id_map[source_id] = f"{source_dataset}::{source_id}"

    copied: list[dict[str, Any]] = []
    for source_row in source_rows:
        source_id = str(source_row.get("event_id") or source_row.get("action_id"))
        row = _rewrite_known_event_ids(source_row, id_map)
        row["event_id"] = id_map[source_id]
        if source_row.get("action_id") is not None:
            row["action_id"] = id_map.get(str(source_row["action_id"]), row["event_id"])
        row["source_event_id"] = source_id
        row["source_seq"] = source_row.get("seq")
        row["source_dataset"] = source_dataset

        external: dict[str, str] = {}
        for field in REFERENCE_FIELDS:
            original = source_row.get(field)
            if original not in (None, "") and str(original) not in id_map:
                external[field] = str(original)
                row[field] = None
        if external:
            row["showcase_omitted_external_references"] = external
            anomalies = list(row.get("anomalies") or [])
            marker = "showcase_external_reference_omitted"
            if marker not in anomalies:
                anomalies.append(marker)
            row["anomalies"] = anomalies
        copied.append(row)
    return copied


def _namespace_component_graph(
    source_dataset: str, actions: list[dict[str, Any]]
) -> dict[str, Any]:
    """Build one graph and isolate every action/resource node to its dataset."""

    graph = build_provenance(actions)
    action_ids = {str(action["event_id"]) for action in actions}
    node_id_map: dict[str, str] = {}
    for node in graph.get("nodes") or []:
        old_id = str(node.get("id") or "")
        if not old_id:
            raise ShowcaseBuildError(f"{source_dataset} provenance contains an empty node ID")
        node_id_map[old_id] = (
            old_id if old_id in action_ids else f"{source_dataset}::graph::{old_id}"
        )

    nodes: list[dict[str, Any]] = []
    for source_node in graph.get("nodes") or []:
        node = copy.deepcopy(source_node)
        node["id"] = node_id_map[str(source_node["id"])]
        node["source_dataset"] = source_dataset
        nodes.append(node)

    def endpoint(value: object) -> str:
        old_id = str(value or "")
        if old_id in node_id_map:
            return node_id_map[old_id]
        if old_id in action_ids:
            return old_id
        return f"{source_dataset}::graph::{old_id}"

    edges: list[dict[str, Any]] = []
    for source_edge in graph.get("edges") or []:
        edge = copy.deepcopy(source_edge)
        edge["source"] = endpoint(source_edge.get("source"))
        edge["target"] = endpoint(source_edge.get("target"))
        edge["source_dataset"] = source_dataset
        edges.append(edge)
    return {"nodes": nodes, "edges": edges}


def _merge_component_graphs(
    components: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    nodes_by_id: dict[str, dict[str, Any]] = {}
    edges_by_key: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    dataset_summaries: list[dict[str, Any]] = []

    for source_dataset, actions in components.items():
        graph = _namespace_component_graph(source_dataset, actions)
        for node in graph["nodes"]:
            nodes_by_id[str(node["id"])] = node
        for edge in graph["edges"]:
            key = (
                str(edge.get("source")),
                str(edge.get("target")),
                str(edge.get("type")),
                str(edge.get("evidence")),
                source_dataset,
            )
            previous = edges_by_key.get(key)
            if previous is None or float(previous.get("confidence") or 0) < float(
                edge.get("confidence") or 0
            ):
                edges_by_key[key] = edge
        dataset_summaries.append(
            {
                "source_dataset": source_dataset,
                "node_count": len(graph["nodes"]),
                "edge_count": len(graph["edges"]),
            }
        )

    nodes = sorted(
        nodes_by_id.values(),
        key=lambda node: (
            str(node.get("source_dataset")),
            int(node.get("seq") or 0),
            str(node.get("type") or ""),
            str(node.get("id") or ""),
        ),
    )
    edges = sorted(
        edges_by_key.values(),
        key=lambda edge: (
            str(edge.get("source_dataset")),
            str(edge.get("type") or ""),
            str(edge.get("source") or ""),
            str(edge.get("target") or ""),
        ),
    )

    node_datasets = {
        str(node["id"]): str(node["source_dataset"])
        for node in nodes
        if node.get("id")
    }
    for edge in edges:
        dataset = str(edge["source_dataset"])
        source_dataset = node_datasets.get(str(edge["source"]))
        target_dataset = node_datasets.get(str(edge["target"]))
        if source_dataset != dataset or target_dataset != dataset:
            raise ShowcaseBuildError(
                "cross-dataset provenance edge rejected: "
                f"{edge['source']} -> {edge['target']} ({edge.get('type')})"
            )

    return {
        "schema_version": "1.2",
        "nodes": nodes,
        "edges": edges,
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "inferred_edge_count": sum(
                float(edge.get("confidence") or 0) < 1.0 for edge in edges
            ),
            "cross_component_edges": 0,
            "datasets": dataset_summaries,
        },
        "showcase": {
            "combined": True,
            "cross_component_correlation": False,
            "warning": "Edges are retained only within their original source dataset.",
        },
    }


def _source_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path.resolve())


def _function_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    functions = {
        (
            str(function.get("path") or ""),
            str(function.get("name") or ""),
            function.get("start_line"),
        )
        for row in rows
        for function in row.get("executed_functions") or []
        if isinstance(function, dict)
    }
    process_instances = {
        str(row.get("process_instance_id"))
        for row in rows
        if row.get("process_instance_id")
    }
    threads = {
        (str(row.get("process_instance_id") or ""), row.get("runtime_thread_id"))
        for row in rows
    }
    return {
        "raw_records": len(rows),
        "calls": len(rows),
        "completed": sum(row.get("status") == "completed" for row in rows),
        "incomplete": sum(row.get("status") == "incomplete" for row in rows),
        "processes": len(process_instances),
        "threads": len(threads),
        "unique_executed_functions": len(functions),
        "languages": dict(Counter(str(row.get("language") or "unknown") for row in rows)),
        "source_dataset": RUNTIME_DATASET,
        "cross_component_correlation": False,
    }


def _os_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    payloads = [row.get("payload") if isinstance(row.get("payload"), dict) else {} for row in rows]
    syscall_names = [
        str(payload.get("syscall") or row.get("operation") or "unknown")
        for row, payload in zip(rows, payloads)
    ]
    categories = [str(payload.get("category") or "unknown") for payload in payloads]
    accesses = [str(payload.get("access") or "unknown") for payload in payloads]
    processes = {
        row.get("process_id", payload.get("pid"))
        for row, payload in zip(rows, payloads)
        if row.get("process_id", payload.get("pid")) is not None
    }
    return {
        "raw_records": len(rows),
        "valid_records": len(rows),
        "invalid_records": 0,
        "syscalls": len(rows),
        "syscall_counts": dict(Counter(syscall_names)),
        "category_counts": dict(Counter(categories)),
        "access_counts": dict(Counter(accesses)),
        "processes": len(processes),
        "reads": sum(bool(payload.get("is_read")) for payload in payloads),
        "writes": sum(bool(payload.get("is_write")) for payload in payloads),
        "network": sum(bool(payload.get("is_network")) for payload in payloads),
        "failed": sum(payload.get("success") is False for payload in payloads),
        "gap_records": sum(row.get("status") == "incomplete" for row in rows),
        "source_dataset": OS_DATASET,
        "cross_component_correlation": False,
    }


def _hook_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    hooks = [
        row
        for row in rows
        if str(row.get("action_type") or row.get("kind")) in {"hook", "hook_input"}
    ]
    pairs: dict[str, set[str]] = defaultdict(set)
    for row in hooks:
        target = str(row.get("related_event_id") or "")
        if target:
            pairs[target].add(str(row.get("hook_event_name") or row.get("source_event") or ""))
    return {
        "events": len(hooks),
        "correlated": sum(bool(row.get("related_event_id")) for row in hooks),
        "complete_pre_post_pairs": sum(
            {"PreToolUse", "PostToolUse"}.issubset(names) for names in pairs.values()
        ),
        "event_names": dict(
            Counter(str(row.get("hook_event_name") or "unknown") for row in hooks)
        ),
        "source_dataset": HIGH_LEVEL_DATASET,
        "cross_component_correlation": False,
    }


def _optional_json_object(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def build_showcase(output_dir: Path) -> Path:
    high_source = _validate_action_types(
        _load_json_array(HIGH_LEVEL_SOURCE, label="high-level/Hook source"),
        label="high-level/Hook source",
        excluded={"function_call", "os_syscall"},
    )
    runtime_source = _validate_action_types(
        _load_jsonl(RUNTIME_SOURCE, label="runtime function source"),
        label="runtime function source",
        required="function_call",
    )
    os_source = _validate_action_types(
        _load_jsonl(OS_SOURCE, label="OS syscall source"),
        label="OS syscall source",
        required="os_syscall",
    )

    components = {
        HIGH_LEVEL_DATASET: _copy_component(high_source, HIGH_LEVEL_DATASET),
        RUNTIME_DATASET: _copy_component(runtime_source, RUNTIME_DATASET),
        OS_DATASET: _copy_component(os_source, OS_DATASET),
    }
    actions = [row for values in components.values() for row in values]
    for seq, row in enumerate(actions, start=1):
        row["seq"] = seq

    source_descriptors = [
        {
            "id": HIGH_LEVEL_DATASET,
            "label": "Codex 高层动作与 Hook",
            "source_dataset": HIGH_LEVEL_DATASET,
            "path": _source_path(HIGH_LEVEL_SOURCE),
            "kind": "processed_codexscope_enriched_snapshot",
            "aspect": "高层动作、Hook 详情与 Hook→工具关联",
            "description": "来自现有 demo-run；只保留这个数据集内部的关联。",
            "count": len(components[HIGH_LEVEL_DATASET]),
        },
        {
            "id": RUNTIME_DATASET,
            "label": "Python/C runtime trace",
            "source_dataset": RUNTIME_DATASET,
            "path": _source_path(RUNTIME_SOURCE),
            "kind": "canonical_runtime_function_snapshot",
            "aspect": "运行时函数 activation 与逐线程调用链",
            "description": "由 runtime-complex-demo 真实采集后固定为可重复使用的 canonical 快照。",
            "count": len(components[RUNTIME_DATASET]),
        },
        {
            "id": OS_DATASET,
            "label": "Linux strace OS audit",
            "source_dataset": OS_DATASET,
            "path": _source_path(OS_SOURCE),
            "kind": "canonical_linux_strace_snapshot",
            "aspect": "系统调用、进程、文件与网络端点",
            "description": "来自 OS audit demo 的真实 strace 快照；不与其他测试做时间关联。",
            "count": len(components[OS_DATASET]),
        },
    ]
    warning = (
        "MULTI-DATASET SHOWCASE（多测试组合展示）：三个组件来自不同测试；"
        "它们的时间戳与事件顺序不构成同一次运行的因果时间线，页面不会断言"
        "任何跨数据集关联。"
    )
    generated_at = datetime.now(timezone.utc).isoformat()

    function_metrics = _function_summary(components[RUNTIME_DATASET])
    os_metrics = _os_summary(components[OS_DATASET])
    hook_metrics = _hook_summary(components[HIGH_LEVEL_DATASET])
    type_counts = dict(
        Counter(str(row.get("action_type") or row.get("kind") or "unknown") for row in actions)
    )
    dataset_counts = {name: len(values) for name, values in components.items()}

    manifest = {
        "schema_version": "1.2",
        "run_id": "unified-multi-dataset-showcase",
        "status": "completed",
        "repo": str(PROJECT_ROOT),
        "model_resolved": "MULTI-DATASET SHOWCASE · NOT A CAUSAL TIMELINE",
        "started_at": generated_at,
        "completed_at": generated_at,
        "cross_component_correlation": False,
        "function_trace": {
            "requested": "showcase_snapshot",
            "enabled": True,
            "languages": sorted(function_metrics["languages"]),
            "events": len(components[RUNTIME_DATASET]),
            "source_dataset": RUNTIME_DATASET,
        },
        "file_audit": {
            "requested": "off",
            "enabled": False,
            "status": "not_included_in_showcase",
        },
        "os_audit": {
            "requested": "showcase_snapshot",
            "enabled": True,
            "status": "complete",
            "backend": "linux_strace",
            "events": len(components[OS_DATASET]),
            "source_dataset": OS_DATASET,
        },
        "showcase": {
            "combined": True,
            "cross_component_correlation": False,
            "single_causal_timeline": False,
            "warning": warning,
            "sources": source_descriptors,
        },
    }
    summary = {
        "schema_version": "1.2",
        "event_count": len(actions),
        "action_type_counts": type_counts,
        "source_dataset_counts": dataset_counts,
        "commands": type_counts.get("command_execution", 0),
        "hooks": type_counts.get("hook", 0) + type_counts.get("hook_input", 0),
        "runtime_function_calls": len(components[RUNTIME_DATASET]),
        "runtime_incomplete_calls": function_metrics["incomplete"],
        "runtime_processes": function_metrics["processes"],
        "runtime_threads": function_metrics["threads"],
        "unique_executed_functions": function_metrics["unique_executed_functions"],
        "os_syscalls": len(components[OS_DATASET]),
        "os_audit": {"raw": os_metrics},
        "showcase": manifest["showcase"],
    }
    normalization_summary = {
        "schema_version": "1.2",
        "event_count": len(actions),
        "source_dataset_counts": dataset_counts,
        "hook_correlation": {"showcase_warning": warning, **hook_metrics},
        "function_trace": {"showcase_warning": warning, **function_metrics},
        "file_audit": {
            "status": "not_included_in_showcase",
            "cross_component_correlation": False,
        },
        "os_audit": {
            "showcase_warning": warning,
            "raw": os_metrics,
            "correlation": {
                "events": len(components[OS_DATASET]),
                "correlated_unique_tool_window": 0,
                "outside_tool_windows": len(components[OS_DATASET]),
                "cross_component_correlation": False,
            },
        },
        "showcase": manifest["showcase"],
    }

    function_collector = {
        "schema_version": "1.0",
        "mode": "showcase_snapshot",
        "languages": sorted(function_metrics["languages"]),
        "collector": {
            "status": "snapshot_loaded",
            "source_dataset": RUNTIME_DATASET,
            "source_path": _source_path(RUNTIME_SOURCE),
            "records": len(components[RUNTIME_DATASET]),
            "cross_component_correlation": False,
        },
        "showcase_warning": warning,
    }
    source_os_collector = _optional_json_object(OS_COLLECTOR_SOURCE)
    os_collector = {
        **source_os_collector,
        "status": source_os_collector.get("status") or "complete",
        "backend": source_os_collector.get("backend") or "linux_strace",
        "events": len(components[OS_DATASET]),
        "source_dataset": OS_DATASET,
        "source_path": _source_path(OS_SOURCE),
        "cross_component_correlation": False,
        "showcase_warning": warning,
    }
    file_collector = {
        "schema_version": "1.0",
        "status": "not_included_in_showcase",
        "events": 0,
        "cross_component_correlation": False,
        "showcase_warning": warning,
    }
    graph = _merge_component_graphs(components)

    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and not output_dir.is_dir():
        raise ShowcaseBuildError(f"output path is not a directory: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        output_dir.chmod(0o700)
    except OSError:
        pass

    atomic_json_dump(output_dir / "manifest.json", manifest)
    write_jsonl(output_dir / "events.jsonl", actions)
    atomic_json_dump(output_dir / "enriched.json", actions)
    atomic_json_dump(output_dir / "provenance_graph.json", graph)
    atomic_json_dump(output_dir / "summary.json", summary)
    atomic_json_dump(output_dir / "normalization_summary.json", normalization_summary)
    atomic_json_dump(output_dir / "function_trace_summary.json", function_collector)
    atomic_json_dump(output_dir / "file_audit_summary.json", file_collector)
    atomic_json_dump(output_dir / "os_audit_summary.json", os_collector)
    timeline = render_timeline(output_dir, actions)
    return timeline


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        timeline = build_showcase(args.out)
    except ShowcaseBuildError as exc:
        print(f"Cannot build unified showcase: {exc}", file=sys.stderr)
        return 2
    print(timeline)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
