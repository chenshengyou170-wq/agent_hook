#!/usr/bin/env python3
"""Evaluate hidden reasoning-token count estimators on local Codex rollouts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPOSITORY_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from codexscope.hidden_token_estimator import (  # noqa: E402
    evaluate_estimators,
    load_rollout_samples,
    load_stats_dict,
)


def _percent(value: object) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{100 * value:.1f}%"


def _number(value: object, digits: int = 1) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{value:,.{digits}f}"


def _model_row(name: str, value: Mapping[str, Any]) -> str:
    point = value["point"]
    upper = value["calibrated_p90"]
    return " | ".join(
        [
            name,
            _number(point["mae_tokens"]),
            _number(point["median_absolute_error_tokens"]),
            _percent(point["wape"]),
            _percent(point["within_20_percent_positive"]),
            _percent(point["within_33_percent_positive"]),
            _percent(point["within_factor_2_positive"]),
            _percent(upper["coverage"]),
            _number(upper["median_upper_tokens"], 0),
        ]
    )


def _render_markdown(report: Mapping[str, Any]) -> str:
    dataset = report["dataset"]
    overall = dataset["reasoning_tokens"]
    held_out = report["held_out_test"]
    test_distribution = held_out["actual_reasoning_tokens"]
    split = report["split"]
    estimators = report["estimators"]
    load = report["load"]

    lines = [
        "# 隐藏 reasoning token 数量估计：本机离线评测",
        "",
        f"生成时间：`{report['generated_at']}`",
        "",
        "## 结论",
        "",
        (
            "这里估计的是服务端返回的 `reasoning_output_tokens` **数量**，"
            "不是隐藏推理内容。所有样本均来自本机既有的已完成调用；没有发起新的模型请求。"
        ),
        "",
        (
            f"共读取 **{dataset['samples']:,}** 个真实调用、"
            f"**{dataset['sessions']:,}** 个有效会话。全量实际隐藏 token 的"
            f"中位数为 **{overall['p50']:.0f}**，P90 为 **{overall['p90']:.0f}**，"
            f"均值为 **{overall['mean']:.1f}**。"
        ),
        "",
        "测试集采用按会话隔离的时间外推，以下结果不是训练集拟合分数。",
        "",
        "| 估计器 | MAE/token | 中位绝对误差 | WAPE | ±20% 命中* | ±33% 命中* | 0.5×–2× 命中* | 校准 P90 覆盖率 | P90 上界中位数 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        _model_row("历史同组中位数基线", estimators["cohort_median_baseline"]),
        _model_row("请求发出时：分位数提升树", estimators["preflight_quantile_boosting"]),
        _model_row("回答完成后（乐观上限）：分位数提升树", estimators["completion_quantile_boosting"]),
        "",
        "\* 相对误差命中率只在实际隐藏 token 大于 0 的样本上计算。WAPE 和 MAE 使用全部测试样本。",
        "",
        "## 数据与切分",
        "",
        f"- 扫描日志文件：{load['files_scanned']:,}；有有效样本：{load['files_with_samples']:,}。",
        f"- JSON 损坏行：{load['malformed_json_lines']:,}；无效 usage 事件：{load['invalid_usage_events']:,}。",
        f"- 训练集：{split['train']['samples']:,} 次调用 / {split['train']['sessions']:,} 会话，{split['train']['start']} 至 {split['train']['end']}。",
        f"- 校准集：{split['calibration']['samples']:,} 次调用 / {split['calibration']['sessions']:,} 会话，{split['calibration']['start']} 至 {split['calibration']['end']}。",
        f"- 测试集：{split['test']['samples']:,} 次调用 / {split['test']['sessions']:,} 会话，{split['test']['start']} 至 {split['test']['end']}。",
        f"- 测试集实际分布：P50={test_distribution['p50']:.0f}，P90={test_distribution['p90']:.0f}，P95={test_distribution['p95']:.0f}，最大值={test_distribution['max']:.0f}。",
        "",
        "## 估计方式",
        "",
        "请求发出时模型只使用 model、reasoning effort、请求输入 token、上下文占用、调用位置和同一 turn 的既往调用。回答完成后模型额外加入当前可见输出 token 数。P50 用于点估计；P90 在独立校准集上做单侧 split-conformal 校准。",
        "",
        "训练目标使用 `log1p(reasoning_output_tokens)`，以降低长尾极端值对模型的支配。模型不读取或保存 prompt、回答正文、工具参数、reasoning 摘要或加密推理内容。",
        "",
        "## 测试集分组（回答完成后乐观上限）",
        "",
        "| effort | 样本数 | 实际 P50 | 实际 P90 | MAE | ±33% 命中 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in report["completion_breakdown_by_effort"]:
        actual = row["actual"]
        point = row["point"]
        lines.append(
            " | ".join(
                [
                    str(row["effort"]),
                    f"{actual['count']:,}",
                    _number(actual["p50"], 0),
                    _number(actual["p90"], 0),
                    _number(point["mae_tokens"]),
                    _percent(point["within_33_percent_positive"]),
                ]
            )
        )
    lines.extend(
        [
            "",
            "## 边界",
            "",
            "这是对当前机器、当前模型组合和当前工作流分布的离线外推结果。输入 token 使用日志中的官方值来代替上线时可获得的预估值，因此“请求发出时”结果略偏乐观。回答完成后的实验又用 `output_tokens - reasoning_output_tokens` 代替独立 tokenizer 对可见输出的计数，所以只应视为可达到的乐观上限，而不是无泄漏的部署分数。遇到新模型、全新任务分布或服务端策略变化时需要重新校准。P90 是风险上界，不是逐条保证。",
            "",
        ]
    )
    return "\n".join(lines)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate reasoning-token count estimation without reading content."
    )
    parser.add_argument(
        "--sessions-root",
        type=Path,
        default=Path.home() / ".codex" / "sessions",
    )
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--max-files", type=int)
    parser.add_argument("--max-iter", type=int, default=180)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    samples, load_stats = load_rollout_samples(
        args.sessions_root, max_files=args.max_files
    )
    if len({sample.session_id for sample in samples}) < 3:
        raise SystemExit("at least three sessions with numeric usage are required")
    report = evaluate_estimators(samples, max_iter=args.max_iter)
    report["load"] = load_stats_dict(load_stats)

    serialized = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(f"{serialized}\n", encoding="utf-8")
    markdown = _render_markdown(report)
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(markdown, encoding="utf-8")

    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
