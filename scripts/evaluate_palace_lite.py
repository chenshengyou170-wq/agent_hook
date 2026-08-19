#!/usr/bin/env python3
"""Train a PALACE-inspired visible-semantic reasoning-token estimator.

This is a CPU-friendly hypothesis test, not a reproduction of PALACE's GRPO
training.  It asks whether bounded prompt/answer semantics add held-out value
over CodexScope's metadata-only estimator on local completed calls.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPOSITORY_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from codexscope.hidden_token_estimator import (  # noqa: E402
    QuantileBoostingEstimator,
    chronological_session_split,
    conformal_upper_adjustment,
    load_rollout_samples,
    load_stats_dict,
    nearest_rank,
    point_metrics,
    split_summary,
    upper_bound_metrics,
)
from codexscope.palace_lite import (  # noqa: E402
    CausalAdaptiveQuantileEstimator,
    VisibleSemanticSnapshot,
    align_semantic_snapshots,
    load_visible_semantic_snapshots,
    snapshot_documents,
)


def _indices_by_key(samples: Sequence[Any]) -> dict[tuple[str, int], int]:
    return {
        (sample.session_id, sample.session_call_index): index
        for index, sample in enumerate(samples)
    }


def _select_snapshots(
    samples: Sequence[Any],
    all_samples: Sequence[Any],
    aligned: Sequence[VisibleSemanticSnapshot],
) -> list[VisibleSemanticSnapshot]:
    positions = _indices_by_key(all_samples)
    return [
        aligned[positions[(sample.session_id, sample.session_call_index)]]
        for sample in samples
    ]


def _aggregate_metrics(actual: Sequence[int], predicted: Sequence[float]) -> dict[str, float]:
    actual_total = float(sum(actual))
    predicted_total = float(sum(max(0.0, value) for value in predicted))
    signed = predicted_total - actual_total
    return {
        "actual_tokens": actual_total,
        "predicted_tokens": predicted_total,
        "signed_error_tokens": signed,
        "absolute_relative_error": (
            abs(signed) / actual_total if actual_total else 0.0
        ),
    }


def _causal_online_upper(
    *,
    snapshots: Sequence[VisibleSemanticSnapshot],
    actual: Sequence[int],
    predicted: Sequence[float],
    global_adjustment: float,
    coverage: float = 0.9,
    min_history: int = 5,
    history_size: int = 50,
) -> tuple[list[float], dict[str, Any]]:
    """Widen a global bound using only earlier residuals in each test session."""

    from collections import defaultdict, deque

    histories: dict[str, deque[float]] = defaultdict(
        lambda: deque(maxlen=history_size)
    )
    upper: list[float] = []
    local_updates = 0
    for snapshot, observed, point in zip(snapshots, actual, predicted):
        history = histories[snapshot.session_id]
        adjustment = global_adjustment
        if len(history) >= min_history:
            probability = min(
                1.0, math.ceil((len(history) + 1) * coverage) / len(history)
            )
            local_adjustment = nearest_rank(list(history), probability)
            if local_adjustment > adjustment:
                adjustment = local_adjustment
                local_updates += 1
        upper.append(max(point, point + adjustment, 0.0))
        history.append(float(observed) - float(point))
    return upper, {
        "global_adjustment_tokens": global_adjustment,
        "minimum_prior_calls_for_local_update": min_history,
        "local_window_calls": history_size,
        "calls_widened_by_local_state": local_updates,
    }


def _prediction(log_prediction: Any) -> list[float]:
    import numpy as np

    return np.maximum(0.0, np.expm1(log_prediction)).tolist()


def _blend(
    base: Sequence[float], semantic: Sequence[float], weight: float
) -> list[float]:
    import numpy as np

    base_log = np.log1p(np.maximum(0.0, np.asarray(base, dtype=float)))
    semantic_log = np.log1p(np.maximum(0.0, np.asarray(semantic, dtype=float)))
    return _prediction((1.0 - weight) * base_log + weight * semantic_log)


def _objective(metrics: Mapping[str, Any]) -> tuple[float, float, float]:
    wape = metrics.get("wape")
    within = metrics.get("within_33_percent_positive")
    mae = metrics.get("mae_tokens")
    return (
        float(wape) if isinstance(wape, (int, float)) else math.inf,
        -float(within) if isinstance(within, (int, float)) else 0.0,
        float(mae) if isinstance(mae, (int, float)) else math.inf,
    )


def _train_semantic_stage(
    *,
    stage: str,
    train_snapshots: Sequence[VisibleSemanticSnapshot],
    calibration_snapshots: Sequence[VisibleSemanticSnapshot],
    test_snapshots: Sequence[VisibleSemanticSnapshot],
    actual_train: Sequence[int],
    actual_calibration: Sequence[int],
    actual_test: Sequence[int],
    base_calibration: Sequence[float],
    base_test: Sequence[float],
    n_features: int,
) -> dict[str, Any]:
    try:
        import numpy as np
        from sklearn.feature_extraction.text import HashingVectorizer
        from sklearn.linear_model import Ridge
    except ImportError as exc:
        raise RuntimeError(
            "PALACE-lite requires NumPy, SciPy, and scikit-learn"
        ) from exc

    include_response = stage == "observable_completion"
    vectorizer = HashingVectorizer(
        analyzer="char_wb",
        ngram_range=(3, 4),
        n_features=n_features,
        alternate_sign=True,
        binary=True,
        norm="l2",
        lowercase=True,
        dtype=np.float32,
    )
    train_matrix = vectorizer.transform(
        snapshot_documents(train_snapshots, include_response=include_response)
    )
    calibration_matrix = vectorizer.transform(
        snapshot_documents(calibration_snapshots, include_response=include_response)
    )
    test_matrix = vectorizer.transform(
        snapshot_documents(test_snapshots, include_response=include_response)
    )
    target = np.log1p(np.asarray(actual_train, dtype=float))

    candidates: list[dict[str, Any]] = []
    fitted: dict[float, tuple[Any, list[float]]] = {}
    for alpha in (1.0, 10.0, 100.0):
        model = Ridge(alpha=alpha, solver="lsqr", tol=1e-4).fit(train_matrix, target)
        semantic_calibration = _prediction(model.predict(calibration_matrix))
        fitted[alpha] = (model, semantic_calibration)
        for weight in (0.0, 0.25, 0.5, 0.75, 1.0):
            blended = _blend(base_calibration, semantic_calibration, weight)
            metrics = point_metrics(actual_calibration, blended)
            candidates.append(
                {
                    "alpha": alpha,
                    "semantic_weight": weight,
                    "calibration": {
                        "mae_tokens": metrics["mae_tokens"],
                        "wape": metrics["wape"],
                        "within_33_percent_positive": metrics[
                            "within_33_percent_positive"
                        ],
                    },
                }
            )

    selected = min(candidates, key=lambda item: _objective(item["calibration"]))
    alpha = float(selected["alpha"])
    weight = float(selected["semantic_weight"])
    selected_model, semantic_calibration = fitted[alpha]
    semantic_test = _prediction(selected_model.predict(test_matrix))
    calibration_prediction = _blend(
        base_calibration, semantic_calibration, weight
    )
    test_prediction = _blend(base_test, semantic_test, weight)
    adjustment = conformal_upper_adjustment(
        actual_calibration, calibration_prediction, coverage=0.9
    )
    upper = [max(value, value + adjustment) for value in test_prediction]
    causal_upper, causal_upper_config = _causal_online_upper(
        snapshots=test_snapshots,
        actual=actual_test,
        predicted=test_prediction,
        global_adjustment=adjustment,
    )

    report = {
        "selection_rule": (
            "minimize calibration WAPE; break ties by higher ±33% accuracy and lower MAE"
        ),
        "selected": selected,
        "candidate_calibration_metrics": candidates,
        "held_out_test": {
            "point": point_metrics(actual_test, test_prediction),
            "aggregate": _aggregate_metrics(actual_test, test_prediction),
            "calibrated_p90": upper_bound_metrics(actual_test, upper),
            "causal_online_p90": upper_bound_metrics(actual_test, causal_upper),
            "causal_online_p90_config": causal_upper_config,
            "conformal_adjustment_tokens": adjustment,
        },
        "semantic_only_held_out_test": {
            "point": point_metrics(actual_test, semantic_test),
            "aggregate": _aggregate_metrics(actual_test, semantic_test),
        },
    }
    del train_matrix, calibration_matrix, test_matrix, fitted, selected_model
    gc.collect()
    return report


def train_and_evaluate(
    sessions_root: Path,
    *,
    max_files: int | None,
    max_chars: int,
    n_features: int,
    max_iter: int,
    cutoff: str | None,
) -> dict[str, Any]:
    samples, numeric_stats = load_rollout_samples(
        sessions_root, max_files=max_files
    )
    if cutoff is not None:
        try:
            cutoff_datetime = datetime.fromisoformat(cutoff.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("cutoff must be an ISO-8601 timestamp") from exc
        if cutoff_datetime.tzinfo is None:
            cutoff_datetime = cutoff_datetime.replace(tzinfo=timezone.utc)
        cutoff_epoch = cutoff_datetime.timestamp()
        samples = [sample for sample in samples if sample.timestamp_epoch <= cutoff_epoch]
    semantic, semantic_stats = load_visible_semantic_snapshots(
        sessions_root, max_files=max_files, max_chars=max_chars
    )
    aligned = align_semantic_snapshots(samples, semantic)
    split = chronological_session_split(samples)
    train_semantic = _select_snapshots(split.train, samples, aligned)
    calibration_semantic = _select_snapshots(split.calibration, samples, aligned)
    test_semantic = _select_snapshots(split.test, samples, aligned)

    actual_train = [sample.reasoning_tokens for sample in split.train]
    actual_calibration = [sample.reasoning_tokens for sample in split.calibration]
    actual_test = [sample.reasoning_tokens for sample in split.test]

    preflight = QuantileBoostingEstimator(
        include_visible_output=False, max_iter=max_iter
    ).fit(split.train)
    preflight_calibration, _ = preflight.predict(split.calibration)
    preflight_test, _ = preflight.predict(split.test)

    completion = QuantileBoostingEstimator(
        include_visible_output=True, max_iter=max_iter
    ).fit(split.train)
    completion_calibration, _ = completion.predict(split.calibration)
    completion_test, _ = completion.predict(split.test)

    adaptive_preflight = CausalAdaptiveQuantileEstimator(
        include_visible_output=False, max_iter=max_iter
    ).fit(split.train)
    adaptive_preflight_calibration, _ = adaptive_preflight.predict(split.calibration)
    adaptive_preflight_test, _ = adaptive_preflight.predict(split.test)

    adaptive_completion = CausalAdaptiveQuantileEstimator(
        include_visible_output=True, max_iter=max_iter
    ).fit(split.train)
    adaptive_completion_calibration, _ = adaptive_completion.predict(
        split.calibration
    )
    adaptive_completion_test, _ = adaptive_completion.predict(split.test)

    baseline = {
        "preflight_metadata": {
            "point": point_metrics(actual_test, preflight_test),
            "aggregate": _aggregate_metrics(actual_test, preflight_test),
        },
        "completion_metadata_oracle": {
            "point": point_metrics(actual_test, completion_test),
            "aggregate": _aggregate_metrics(actual_test, completion_test),
        },
    }
    causal_adaptive = {
        "preflight": {
            "point": point_metrics(actual_test, adaptive_preflight_test),
            "aggregate": _aggregate_metrics(actual_test, adaptive_preflight_test),
        },
        "completion_oracle": {
            "point": point_metrics(actual_test, adaptive_completion_test),
            "aggregate": _aggregate_metrics(actual_test, adaptive_completion_test),
        },
    }
    palace_preflight = _train_semantic_stage(
        stage="preflight",
        train_snapshots=train_semantic,
        calibration_snapshots=calibration_semantic,
        test_snapshots=test_semantic,
        actual_train=actual_train,
        actual_calibration=actual_calibration,
        actual_test=actual_test,
        base_calibration=adaptive_preflight_calibration,
        base_test=adaptive_preflight_test,
        n_features=n_features,
    )
    palace_completion = _train_semantic_stage(
        stage="observable_completion",
        train_snapshots=train_semantic,
        calibration_snapshots=calibration_semantic,
        test_snapshots=test_semantic,
        actual_train=actual_train,
        actual_calibration=actual_calibration,
        actual_test=actual_test,
        base_calibration=adaptive_completion_calibration,
        base_test=adaptive_completion_test,
        n_features=n_features,
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "experiment": "PALACE-lite visible-semantic hypothesis test",
        "target": "provider-reported reasoning_output_tokens count",
        "not_a_claim": [
            "not hidden reasoning content recovery",
            "not an exact in-flight measurement",
            "not a reproduction of PALACE GRPO training",
        ],
        "privacy": {
            "input": (
                "visible messages, visible assistant output, tool-call names/arguments, "
                "and tool results; bounded and normalized in process memory"
            ),
            "excluded": [
                "reasoning.summary",
                "reasoning.encrypted_content",
                "all raw visible text from persisted reports",
            ],
            "persisted": "aggregate configuration and metrics only",
        },
        "method": {
            "paper_ideas_borrowed": [
                "prompt-answer semantics",
                "dynamic adaptation, implemented locally as causal per-session calibration",
                "±33% per-sample accuracy",
                "aggregate error auditing",
            ],
            "local_substitute": (
                "bounded character 3-4 gram feature hashing plus ridge regression; "
                "log-space blend with the metadata estimator"
            ),
            "split": "chronological 60/20/20 split grouped by rollout session",
            "selection": "hyperparameters selected on calibration sessions only",
            "semantic_max_chars_per_side": max_chars,
            "hashed_feature_count": n_features,
            "metadata_max_iter": max_iter,
            "dataset_cutoff": cutoff,
            "limitations": [
                "preflight uses official completed-call input_tokens as a proxy for a local request-time count",
                "completion metadata baseline uses output_tokens - reasoning_output_tokens and is therefore an oracle ceiling",
                "local rollouts are dominated by coding/agent workflows and are not a balanced multi-domain benchmark",
                "causal session features use only earlier completed calls and therefore have a cold-start boundary",
            ],
        },
        "load": {
            "numeric": load_stats_dict(numeric_stats),
            "semantic": asdict(semantic_stats),
            "aligned_samples": len(aligned),
            "numeric_samples_after_cutoff": len(samples),
        },
        "split": {
            "train": split_summary(split.train),
            "calibration": split_summary(split.calibration),
            "test": split_summary(split.test),
        },
        "baselines": baseline,
        "causal_adaptive": causal_adaptive,
        "palace_lite": {
            "preflight": palace_preflight,
            "observable_completion": palace_completion,
        },
    }


def _percent(value: object) -> str:
    return f"{100 * float(value):.1f}%" if isinstance(value, (int, float)) else "—"


def _row(label: str, block: Mapping[str, Any]) -> str:
    point = block["point"]
    aggregate = block["aggregate"]
    return " | ".join(
        [
            label,
            f"{point['mae_tokens']:.1f}",
            _percent(point["wape"]),
            _percent(point["within_33_percent_positive"]),
            _percent(aggregate["absolute_relative_error"]),
        ]
    )


def render_markdown(report: Mapping[str, Any]) -> str:
    baseline = report["baselines"]
    adaptive = report["causal_adaptive"]
    palace = report["palace_lite"]
    preflight = palace["preflight"]["held_out_test"]
    completion = palace["observable_completion"]["held_out_test"]
    adaptive_preflight_delta = (
        adaptive["preflight"]["point"]["wape"]
        - baseline["preflight_metadata"]["point"]["wape"]
    )
    semantic_preflight_delta = (
        preflight["point"]["wape"]
        - adaptive["preflight"]["point"]["wape"]
    )
    adaptive_completion_delta = (
        adaptive["completion_oracle"]["point"]["wape"]
        - baseline["completion_metadata_oracle"]["point"]["wape"]
    )
    semantic_completion_delta = (
        completion["point"]["wape"]
        - adaptive["completion_oracle"]["point"]["wape"]
    )
    split = report["split"]
    selected_preflight = palace["preflight"]["selected"]
    selected_completion = palace["observable_completion"]["selected"]
    preflight_p90 = preflight["causal_online_p90"]
    completion_p90 = completion["causal_online_p90"]
    lines = [
        "# PALACE-lite 隐藏 reasoning token 数量估计实验",
        "",
        f"生成时间：`{report['generated_at']}`",
        "",
        "## 结论",
        "",
        (
            "本实验只估计调用结束后由服务商报告的 `reasoning_output_tokens` 数量，"
            "不读取或恢复隐藏推理内容。它是 PALACE 核心假设的低成本本地测试，"
            "不是论文中的 GRPO 训练复现。"
        ),
        "",
        "| 模型 | MAE/token | WAPE | ±33% 命中* | 聚合相对误差 |",
        "|---|---:|---:|---:|---:|",
        _row("请求时元数据基线", baseline["preflight_metadata"]),
        _row("请求时因果在线适配", adaptive["preflight"]),
        _row("请求时 PALACE-RT-lite 混合", preflight),
        _row("完成后元数据 oracle 基线", baseline["completion_metadata_oracle"]),
        _row("完成后因果在线适配 oracle", adaptive["completion_oracle"]),
        _row("完成后 PALACE-RT-lite 混合", completion),
        "",
        f"- 因果在线适配相对原基线，请求时 WAPE 变化：{adaptive_preflight_delta:+.3f}；完成后：{adaptive_completion_delta:+.3f}（负数表示改善）。",
        f"- 在因果适配之上加入轻量语义，请求时 WAPE 变化：{semantic_preflight_delta:+.3f}；完成后：{semantic_completion_delta:+.3f}。",
        f"- 请求时校准选择：alpha={selected_preflight['alpha']:.0f}，语义权重={selected_preflight['semantic_weight']:.2f}。",
        f"- 完成后校准选择：alpha={selected_completion['alpha']:.0f}，语义权重={selected_completion['semantic_weight']:.2f}。",
        f"- 因果在线 P90 风险上界的测试覆盖率：请求时 {_percent(preflight_p90['coverage'])}，完成后 {_percent(completion_p90['coverage'])}（目标 90%，不是逐条保证）。",
        "",
        "\* ±33% 只在真实 reasoning token 大于 0 的样本上计算。",
        "",
        "## 数据与防泄漏",
        "",
        f"- 对齐样本：{report['load']['aligned_samples']:,}。",
        f"- 固定数据截止时间：`{report['method']['dataset_cutoff'] or '未指定'}`。",
        f"- 训练：{split['train']['samples']:,} 调用 / {split['train']['sessions']:,} 会话。",
        f"- 校准：{split['calibration']['samples']:,} 调用 / {split['calibration']['sessions']:,} 会话。",
        f"- 测试：{split['test']['samples']:,} 调用 / {split['test']['sessions']:,} 会话。",
        "- 切分按会话隔离并按时间外推；模型和融合权重仅在训练/校准集确定。因果适配只读取同一会话中当前调用之前已经完成的官方 usage。",
        "- 语义特征仅来自可见消息、可见回答、工具调用和工具结果；代码明确跳过 reasoning summary 与 encrypted content。",
        "- 原始可见文本只在内存中做有界归一化和无词表特征哈希，报告不保存原文。",
        "",
        "## 准确边界",
        "",
        "请求时实验仍以完成调用的官方 input token 代替部署时的本地预估，因此略偏乐观。因果适配在新会话第一调用没有历史可用。完成后元数据基线还使用了 `output_tokens - reasoning_output_tokens`，属于 oracle 上限。当前数据主要是本机编码/Agent 工作流，不能套用论文的多领域公开基准结果。运行中输出只能是统计估计与风险区间；响应结束后的官方 usage 才是该调用的精确数量。",
        "",
    ]
    return "\n".join(lines)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sessions-root", type=Path, default=Path.home() / ".codex" / "sessions"
    )
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--max-files", type=int)
    parser.add_argument("--max-chars", type=int, default=1_600)
    parser.add_argument("--n-features", type=int, default=32_768)
    parser.add_argument("--max-iter", type=int, default=180)
    parser.add_argument(
        "--cutoff",
        help="include only numeric usage events at or before this ISO-8601 timestamp",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = train_and_evaluate(
        args.sessions_root,
        max_files=args.max_files,
        max_chars=args.max_chars,
        n_features=args.n_features,
        max_iter=args.max_iter,
        cutoff=args.cutoff,
    )
    markdown = render_markdown(report)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
