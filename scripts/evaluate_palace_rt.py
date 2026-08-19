#!/usr/bin/env python3
"""Train and evaluate causal PALACE-RT reasoning-token checkpoints."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPOSITORY_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from codexscope.hidden_token_estimator import (  # noqa: E402
    load_rollout_samples,
    load_stats_dict,
)
from codexscope.palace_rt import (  # noqa: E402
    evaluate_palace_rt,
    load_temporal_traces,
    temporal_load_stats_dict,
)


_MODEL_LABELS = {
    "metadata_direct": "存活条件＋元数据基线",
    "temporal_direct": "PALACE-RT 时序分位模型",
    "temporal_hurdle": "PALACE-RT 两阶段时序模型",
    "blackbox_plp": "BB-PLP 多尺度前缀集成",
}


def _percent(value: object) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{100 * value:.1f}%"


def _number(value: object, digits: int = 1) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{value:,.{digits}f}"


def _metric_row(
    checkpoint: float,
    name: str,
    report: Mapping[str, Any],
    sample_count: int,
) -> str:
    point = report["point"]
    upper = report["calibrated_p90"]
    return " | ".join(
        [
            _number(checkpoint, 0),
            _MODEL_LABELS.get(name, name),
            f"{sample_count:,}",
            _number(point["mae_tokens"]),
            _percent(point["wape"]),
            _percent(point["within_33_percent_positive"]),
            _percent(point["within_factor_2_positive"]),
            _percent(upper["coverage"]),
            _number(upper["median_upper_tokens"], 0),
        ]
    )


def _render_markdown(report: Mapping[str, Any]) -> str:
    dataset = report["dataset"]
    numeric_load = report["numeric_load"]
    temporal_load = report["temporal_load"]
    split = report["split"]
    lines = [
        "# BB-PLP：隐藏 reasoning token 渐进式前缀估计",
        "",
        f"生成时间：`{report['generated_at']}`",
        f"固定数据截止时间：`{report['dataset_cutoff'] or '未固定'}`",
        "",
        "## 结论",
        "",
        (
            "本实验预测的是仍在运行的调用**最终会由服务商报告多少 "
            "`reasoning_output_tokens`**。它不读取隐藏推理内容，也不把预测值解释为"
            "某一秒已经消耗的精确 hidden token。"
        ),
        "",
        (
            f"共读取 {dataset['numeric_samples']:,} 个数字 usage 样本、"
            f"{dataset['temporal_traces']:,} 条无内容时序轨迹；"
            f"成功对齐 {dataset['aligned_numeric_samples']:,} 个调用。"
        ),
        "",
        (
            "模型选择只使用训练期内部的时间后移会话；P90 校准使用另一批会话；"
            "下表测试集是更晚且按会话完全隔离的数据。算法开发过程中已经查看过"
            "该切分的聚合指标，因此本次对比属于探索性复测，不是新封存盲测。"
        ),
        "",
        "| 活跃检查点/s | 模型 | 测试调用 | MAE/token | WAPE | ±33% 命中* | 0.5×–2× 命中* | 校准 P90 覆盖 | P90 上界中位数 |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    evaluated = []
    for checkpoint in report["checkpoints"]:
        if checkpoint["status"] != "evaluated":
            continue
        evaluated.append(checkpoint)
        seconds = checkpoint["checkpoint_seconds"]
        count = checkpoint["samples"]["held_out_test"]
        held_out = checkpoint["held_out_test"]
        for name in ("metadata_direct", "temporal_direct", "blackbox_plp"):
            lines.append(_metric_row(seconds, name, held_out[name], count))
    lines.extend(
        [
            "",
            "\* 相对误差只在官方 reasoning token 大于 0 的调用上计算；MAE/WAPE 使用全部调用。",
            "",
            "## 各检查点的模型选择",
            "",
            "| 检查点/s | 训练期留出集选择 | 留出集 WAPE | 测试集相对元数据 WAPE 改善 | 测试目标 P50 / P90 |",
            "|---:|---|---:|---:|---:|",
        ]
    )
    for checkpoint in evaluated:
        selection = checkpoint["model_selection"]
        selected = selection["selected"]
        tuning_wape = selection["candidates"][selected]["point"]["wape"]
        target = checkpoint["held_out_target"]
        lines.append(
            " | ".join(
                [
                    _number(checkpoint["checkpoint_seconds"], 0),
                    _MODEL_LABELS.get(selected, selected),
                    _percent(tuning_wape),
                    _percent(
                        checkpoint["selected_vs_metadata_relative_wape_improvement"]
                    ),
                    f"{_number(target['p50'], 0)} / {_number(target['p90'], 0)}",
                ]
            )
        )
    lines.extend(
        [
            "",
            "## BB-PLP 的 PLP 式进度辅助头",
            "",
            "| 检查点/s | 剩余活动时长 MAE/s | 剩余时长 WAPE | 原始 P90 覆盖 | 预测剩余时长中位数/s |",
            "|---:|---:|---:|---:|---:|",
        ]
    )
    for checkpoint in evaluated:
        duration = checkpoint["held_out_test"]["blackbox_plp"]["remaining_duration"]
        lines.append(
            " | ".join(
                [
                    _number(checkpoint["checkpoint_seconds"], 0),
                    _number(duration["mae_seconds"]),
                    _percent(duration["wape"]),
                    _percent(duration["raw_p90_coverage"]),
                    _number(duration["median_predicted_remaining_seconds"]),
                ]
            )
        )
    lines.extend(
        [
            "",
            "## 数据与防泄漏边界",
            "",
            f"- 数字 loader：扫描 {numeric_load['files_scanned']:,} 个 rollout，读取 {numeric_load['samples_loaded']:,} 个 usage 样本。",
            f"- 时序 loader：读取 {temporal_load['traces_loaded']:,} 条轨迹；{temporal_load['usage_events_without_trace']:,} 个 usage 没有可对齐的活动轨迹（包括零 usage/压缩等事件）。",
            f"- 开发训练：{split['development_train']['samples']:,} 调用 / {split['development_train']['sessions']:,} 会话。",
            f"- 模型选择：{split['model_selection']['samples']:,} 调用 / {split['model_selection']['sessions']:,} 会话。",
            f"- 完整训练：{split['full_train']['samples']:,} 调用 / {split['full_train']['sessions']:,} 会话。",
            f"- P90 校准：{split['conformal_calibration']['samples']:,} 调用 / {split['conformal_calibration']['sessions']:,} 会话。",
            f"- 最终测试：{split['held_out_test']['samples']:,} 调用 / {split['held_out_test']['sessions']:,} 会话。",
            "- 每个检查点只纳入当时仍未完成的调用；token 预测头看不到最终时长。事件特征只统计检查点之前出现的 reasoning 标记、可见回答标记、工具调用标记及其时间。",
            "- BB-PLP 用短窗速率、指数衰减池化、事件间隔、阶段位置和类型转移近似 PLP 的生成前缀表示；raw/log 双分位头共同处理长尾。",
            "- 剩余活动时长是独立辅助标签，只形成进度代理，不作为‘已消耗 hidden token’真值。",
            "- loader 不读取 prompt、回答正文、工具参数、reasoning summary 或 encrypted reasoning；只保留事件类型、时间戳和数字 usage。",
            "- 当前离线日志用完成后的官方 input token 代替部署时本地输入估算，因此结果仍略偏乐观。",
            "",
            "## 准确口径",
            "",
            (
                "响应完成后的官方 `reasoning_output_tokens` 是精确数量；本报告中的"
                "检查点结果是对**最终数量**的运行中统计预测。由于没有中间时刻的"
                "官方 hidden-token 真值，不能把它表述成实时精确消耗曲线，也不能据此"
                "取得或重建隐藏推理内容。P90 是群体校准风险上界，不是逐调用保证。"
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _checkpoints(value: str) -> tuple[float, ...]:
    try:
        parsed = tuple(float(item.strip()) for item in value.split(",") if item.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("checkpoints must be comma-separated numbers") from exc
    if not parsed or any(item <= 0 for item in parsed):
        raise argparse.ArgumentTypeError("checkpoints must be positive")
    return parsed


def _cutoff(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("cutoff must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate causal reasoning-token forecasts at live checkpoints."
    )
    parser.add_argument(
        "--sessions-root",
        type=Path,
        default=Path.home() / ".codex" / "sessions",
    )
    parser.add_argument("--checkpoints", type=_checkpoints, default=(5.0, 10.0, 20.0))
    parser.add_argument("--max-files", type=int)
    parser.add_argument(
        "--cutoff",
        type=_cutoff,
        help="freeze samples at an inclusive ISO-8601 UTC cutoff",
    )
    parser.add_argument("--max-iter", type=int, default=140)
    parser.add_argument("--minimum-rows", type=int, default=50)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    samples, numeric_stats = load_rollout_samples(
        args.sessions_root,
        max_files=args.max_files,
    )
    traces, temporal_stats = load_temporal_traces(
        args.sessions_root,
        max_files=args.max_files,
    )
    cutoff_text = None
    if args.cutoff is not None:
        cutoff_epoch = args.cutoff.timestamp()
        cutoff_text = args.cutoff.isoformat().replace("+00:00", "Z")
        samples = [sample for sample in samples if sample.timestamp_epoch <= cutoff_epoch]
        traces = [
            trace
            for trace in traces
            if trace.usage_timestamp_epoch <= cutoff_epoch
        ]
    if len({sample.session_id for sample in samples}) < 3:
        raise SystemExit("at least three sessions with numeric usage are required")
    report = evaluate_palace_rt(
        samples,
        traces,
        checkpoints=args.checkpoints,
        max_iter=args.max_iter,
        minimum_rows=args.minimum_rows,
        dataset_cutoff=cutoff_text,
    )
    report["numeric_load"] = load_stats_dict(numeric_stats)
    report["temporal_load"] = temporal_load_stats_dict(temporal_stats)

    serialized = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    markdown = _render_markdown(report)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(f"{serialized}\n", encoding="utf-8")
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
