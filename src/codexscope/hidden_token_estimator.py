"""Privacy-preserving estimation of provider-reported reasoning tokens.

The loader in this module deliberately reads only rollout metadata and numeric
usage counters.  Prompt text, assistant text, tool arguments, and encrypted
reasoning payloads are never copied into :class:`HiddenTokenSample`.

The estimator is intended for measurement experiments, not for recovering the
content of a model's hidden reasoning.  Its target is the provider-reported
``reasoning_output_tokens`` count.
"""

from __future__ import annotations

import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


@dataclass(frozen=True)
class HiddenTokenSample:
    """One model call represented exclusively by metadata and token counts."""

    session_id: str
    timestamp: str
    timestamp_epoch: float
    model: str
    effort: str
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    visible_output_tokens: int
    context_window: int
    session_call_index: int
    turn_index: int
    turn_call_index: int
    has_previous_call_in_turn: int
    previous_reasoning_tokens: int
    previous_visible_output_tokens: int


@dataclass(frozen=True)
class LoadStats:
    files_scanned: int
    files_with_samples: int
    samples_loaded: int
    malformed_json_lines: int
    invalid_usage_events: int


@dataclass(frozen=True)
class DatasetSplit:
    train: tuple[HiddenTokenSample, ...]
    calibration: tuple[HiddenTokenSample, ...]
    test: tuple[HiddenTokenSample, ...]


def _non_negative_int(value: object, default: int | None = None) -> int | None:
    if type(value) is int and value >= 0:
        return value
    return default


def _parse_timestamp(value: object) -> tuple[str, float] | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return value, parsed.timestamp()


def _session_rows(path: Path, session_id: str) -> tuple[list[HiddenTokenSample], int, int]:
    rows: list[HiddenTokenSample] = []
    malformed = 0
    invalid_usage = 0
    model = "unknown"
    effort = "unknown"
    turn_id: str | None = None
    turn_index = -1
    turn_call_index = 0
    session_call_index = 0
    previous_reasoning = 0
    previous_visible = 0
    context_window = 0

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                event = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                malformed += 1
                continue
            if not isinstance(event, Mapping):
                continue
            payload = event.get("payload")
            if not isinstance(payload, Mapping):
                continue

            event_type = event.get("type")
            if event_type == "session_meta":
                context_window = _non_negative_int(
                    payload.get("context_window"), context_window
                ) or 0
                continue

            if event_type == "turn_context":
                next_turn_id = payload.get("turn_id")
                normalized_turn_id = (
                    next_turn_id if isinstance(next_turn_id, str) else None
                )
                if normalized_turn_id != turn_id:
                    turn_id = normalized_turn_id
                    turn_index += 1
                    turn_call_index = 0
                    previous_reasoning = 0
                    previous_visible = 0
                if isinstance(payload.get("model"), str):
                    model = str(payload["model"])
                if isinstance(payload.get("effort"), str):
                    effort = str(payload["effort"])
                continue

            if event_type != "event_msg" or payload.get("type") != "token_count":
                continue
            info = payload.get("info")
            if not isinstance(info, Mapping):
                continue
            usage = info.get("last_token_usage")
            if not isinstance(usage, Mapping):
                continue

            input_tokens = _non_negative_int(usage.get("input_tokens"))
            output_tokens = _non_negative_int(usage.get("output_tokens"))
            reasoning_tokens = _non_negative_int(
                usage.get("reasoning_output_tokens")
            )
            timestamp = _parse_timestamp(event.get("timestamp"))
            if None in (input_tokens, output_tokens, reasoning_tokens) or timestamp is None:
                invalid_usage += 1
                continue

            cached_input_tokens = _non_negative_int(
                usage.get("cached_input_tokens"), 0
            ) or 0
            event_context_window = _non_negative_int(
                info.get("model_context_window"), context_window
            ) or 0
            visible_output = max(0, int(output_tokens) - int(reasoning_tokens))
            timestamp_text, timestamp_epoch = timestamp
            rows.append(
                HiddenTokenSample(
                    session_id=session_id,
                    timestamp=timestamp_text,
                    timestamp_epoch=timestamp_epoch,
                    model=model,
                    effort=effort,
                    input_tokens=int(input_tokens),
                    cached_input_tokens=cached_input_tokens,
                    output_tokens=int(output_tokens),
                    reasoning_tokens=int(reasoning_tokens),
                    visible_output_tokens=visible_output,
                    context_window=event_context_window,
                    session_call_index=session_call_index,
                    turn_index=max(0, turn_index),
                    turn_call_index=turn_call_index,
                    has_previous_call_in_turn=int(turn_call_index > 0),
                    previous_reasoning_tokens=previous_reasoning,
                    previous_visible_output_tokens=previous_visible,
                )
            )
            session_call_index += 1
            turn_call_index += 1
            previous_reasoning = int(reasoning_tokens)
            previous_visible = visible_output

    return rows, malformed, invalid_usage


def load_rollout_samples(
    sessions_root: Path,
    *,
    max_files: int | None = None,
) -> tuple[list[HiddenTokenSample], LoadStats]:
    """Load numeric usage samples without retaining any request/response text."""

    files = sorted(sessions_root.expanduser().rglob("rollout-*.jsonl"))
    if max_files is not None:
        if max_files <= 0:
            raise ValueError("max_files must be positive")
        files = files[-max_files:]

    samples: list[HiddenTokenSample] = []
    malformed = 0
    invalid_usage = 0
    files_with_samples = 0
    root = sessions_root.expanduser().resolve()
    for path in files:
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(root)
        except ValueError:
            relative = Path(resolved.name)
        rows, bad_lines, bad_usage = _session_rows(resolved, relative.as_posix())
        if rows:
            files_with_samples += 1
            samples.extend(rows)
        malformed += bad_lines
        invalid_usage += bad_usage

    samples.sort(key=lambda row: (row.timestamp_epoch, row.session_id))
    return samples, LoadStats(
        files_scanned=len(files),
        files_with_samples=files_with_samples,
        samples_loaded=len(samples),
        malformed_json_lines=malformed,
        invalid_usage_events=invalid_usage,
    )


def chronological_session_split(
    samples: Sequence[HiddenTokenSample],
    *,
    train_fraction: float = 0.6,
    calibration_fraction: float = 0.2,
) -> DatasetSplit:
    """Chronologically split whole sessions, keeping every session in one set."""

    if not 0 < train_fraction < 1:
        raise ValueError("train_fraction must be between zero and one")
    if not 0 < calibration_fraction < 1 - train_fraction:
        raise ValueError("calibration_fraction leaves no test set")
    grouped: dict[str, list[HiddenTokenSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.session_id].append(sample)
    if len(grouped) < 3:
        raise ValueError("at least three sessions are required")

    ordered = sorted(
        grouped.items(),
        key=lambda item: (
            min(sample.timestamp_epoch for sample in item[1]),
            item[0],
        ),
    )
    total_rows = sum(len(rows) for _, rows in ordered)
    train_target = total_rows * train_fraction
    calibration_end_target = total_rows * (
        train_fraction + calibration_fraction
    )

    cumulative = 0
    train_end = 1
    for index, (_, rows) in enumerate(ordered[:-2], start=1):
        cumulative += len(rows)
        train_end = index
        if cumulative >= train_target:
            break

    cumulative = sum(len(rows) for _, rows in ordered[:train_end])
    calibration_end = train_end + 1
    for index, (_, rows) in enumerate(
        ordered[train_end:-1], start=train_end + 1
    ):
        cumulative += len(rows)
        calibration_end = index
        if cumulative >= calibration_end_target:
            break

    def flatten(groups: Iterable[tuple[str, list[HiddenTokenSample]]]):
        result = [sample for _, rows in groups for sample in rows]
        return tuple(sorted(result, key=lambda row: row.timestamp_epoch))

    return DatasetSplit(
        train=flatten(ordered[:train_end]),
        calibration=flatten(ordered[train_end:calibration_end]),
        test=flatten(ordered[calibration_end:]),
    )


def percentile(values: Sequence[float | int], probability: float) -> float:
    """Return a linearly interpolated percentile (NumPy's default definition)."""

    if not values:
        raise ValueError("percentile requires at least one value")
    if not 0 <= probability <= 1:
        raise ValueError("probability must be between zero and one")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def nearest_rank(values: Sequence[float | int], probability: float) -> float:
    if not values:
        raise ValueError("nearest_rank requires at least one value")
    if not 0 <= probability <= 1:
        raise ValueError("probability must be between zero and one")
    ordered = sorted(float(value) for value in values)
    rank = max(1, math.ceil(probability * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def distribution(values: Sequence[int | float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0}
    numeric = [float(value) for value in values]
    return {
        "count": len(numeric),
        "zero_count": sum(value == 0 for value in numeric),
        "positive_count": sum(value > 0 for value in numeric),
        "min": min(numeric),
        "p25": percentile(numeric, 0.25),
        "p50": percentile(numeric, 0.50),
        "p75": percentile(numeric, 0.75),
        "p90": percentile(numeric, 0.90),
        "p95": percentile(numeric, 0.95),
        "p99": percentile(numeric, 0.99),
        "max": max(numeric),
        "mean": statistics.fmean(numeric),
    }


def point_metrics(
    actual: Sequence[int | float], predicted: Sequence[int | float]
) -> dict[str, float | int | None]:
    if len(actual) != len(predicted) or not actual:
        raise ValueError("actual and predicted must have the same non-zero length")
    pairs = [(float(y), max(0.0, float(y_hat))) for y, y_hat in zip(actual, predicted)]
    errors = [y_hat - y for y, y_hat in pairs]
    absolute = [abs(error) for error in errors]
    positive = [(y, y_hat) for y, y_hat in pairs if y > 0]
    relative = [abs(y_hat - y) / y for y, y_hat in positive]
    denominator = sum(y for y, _ in pairs)
    smape_terms = [
        0.0 if y + y_hat == 0 else 2 * abs(y_hat - y) / (y + y_hat)
        for y, y_hat in pairs
    ]
    return {
        "count": len(pairs),
        "mae_tokens": statistics.fmean(absolute),
        "median_absolute_error_tokens": statistics.median(absolute),
        "rmse_tokens": math.sqrt(statistics.fmean(error * error for error in errors)),
        "mean_bias_tokens": statistics.fmean(errors),
        "wape": sum(absolute) / denominator if denominator else None,
        "smape": statistics.fmean(smape_terms),
        "positive_count": len(positive),
        "positive_median_absolute_percentage_error": (
            statistics.median(relative) if relative else None
        ),
        "positive_mean_absolute_percentage_error": (
            statistics.fmean(relative) if relative else None
        ),
        "within_10_percent_positive": (
            sum(value <= 0.10 for value in relative) / len(relative)
            if relative
            else None
        ),
        "within_20_percent_positive": (
            sum(value <= 0.20 for value in relative) / len(relative)
            if relative
            else None
        ),
        "within_33_percent_positive": (
            sum(value <= 1 / 3 for value in relative) / len(relative)
            if relative
            else None
        ),
        "within_factor_2_positive": (
            sum(0.5 * y <= y_hat <= 2 * y for y, y_hat in positive)
            / len(positive)
            if positive
            else None
        ),
    }


def upper_bound_metrics(
    actual: Sequence[int | float], upper: Sequence[int | float]
) -> dict[str, float | int]:
    if len(actual) != len(upper) or not actual:
        raise ValueError("actual and upper must have the same non-zero length")
    pairs = [(float(y), max(0.0, float(bound))) for y, bound in zip(actual, upper)]
    return {
        "count": len(pairs),
        "coverage": sum(y <= bound for y, bound in pairs) / len(pairs),
        "mean_upper_tokens": statistics.fmean(bound for _, bound in pairs),
        "median_upper_tokens": statistics.median(bound for _, bound in pairs),
        "mean_excess_tokens": statistics.fmean(bound - y for y, bound in pairs),
    }


def conformal_upper_adjustment(
    actual: Sequence[int | float],
    raw_upper: Sequence[int | float],
    *,
    coverage: float = 0.9,
) -> float:
    """One-sided split-conformal correction on the original token scale."""

    if len(actual) != len(raw_upper) or not actual:
        raise ValueError("actual and raw_upper must have the same non-zero length")
    if not 0 < coverage < 1:
        raise ValueError("coverage must be between zero and one")
    scores = [float(y) - float(bound) for y, bound in zip(actual, raw_upper)]
    rank_probability = min(1.0, math.ceil((len(scores) + 1) * coverage) / len(scores))
    return nearest_rank(scores, rank_probability)


class CohortQuantileBaseline:
    """Hierarchical empirical quantiles with a global fallback."""

    def __init__(self, *, min_cohort_size: int = 25):
        self.min_cohort_size = min_cohort_size
        self._global: list[int] = []
        self._cohorts: dict[tuple[str, str], list[int]] = {}

    def fit(self, samples: Sequence[HiddenTokenSample]) -> "CohortQuantileBaseline":
        if not samples:
            raise ValueError("cannot fit on an empty sample")
        cohorts: dict[tuple[str, str], list[int]] = defaultdict(list)
        self._global = [sample.reasoning_tokens for sample in samples]
        for sample in samples:
            cohorts[(sample.model, sample.effort)].append(sample.reasoning_tokens)
        self._cohorts = {
            key: values
            for key, values in cohorts.items()
            if len(values) >= self.min_cohort_size
        }
        return self

    def predict(
        self, samples: Sequence[HiddenTokenSample], probability: float
    ) -> list[float]:
        if not self._global:
            raise RuntimeError("fit must be called before predict")
        global_value = percentile(self._global, probability)
        cache: dict[tuple[str, str], float] = {}
        result: list[float] = []
        for sample in samples:
            key = (sample.model, sample.effort)
            values = self._cohorts.get(key)
            if values is None:
                result.append(global_value)
                continue
            if key not in cache:
                cache[key] = percentile(values, probability)
            result.append(cache[key])
        return result


class QuantileBoostingEstimator:
    """Gradient-boosted P50/P90 estimator with metadata-only features."""

    def __init__(
        self,
        *,
        include_visible_output: bool,
        max_iter: int = 180,
        random_state: int = 20260811,
    ):
        self.include_visible_output = include_visible_output
        self.max_iter = max_iter
        self.random_state = random_state
        self._models: list[str] = []
        self._efforts: list[str] = []
        self._p50: Any = None
        self._p90: Any = None

    def _fit_categories(self, samples: Sequence[HiddenTokenSample]) -> None:
        self._models = sorted({sample.model for sample in samples})
        self._efforts = sorted({sample.effort for sample in samples})

    def _features(self, samples: Sequence[HiddenTokenSample]):
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - exercised by CLI environment
            raise RuntimeError("NumPy is required for the boosting estimator") from exc

        model_positions = {value: index for index, value in enumerate(self._models)}
        effort_positions = {
            value: index for index, value in enumerate(self._efforts)
        }
        category_width = len(self._models) + 1 + len(self._efforts) + 1
        numeric_width = 11 if self.include_visible_output else 9
        matrix = np.zeros((len(samples), numeric_width + category_width), dtype=float)
        for row_index, sample in enumerate(samples):
            context_window = max(1, sample.context_window)
            numeric = [
                math.log1p(sample.input_tokens),
                sample.input_tokens / context_window,
                math.log1p(context_window),
                math.log1p(sample.session_call_index),
                math.log1p(sample.turn_index),
                math.log1p(sample.turn_call_index),
                float(sample.has_previous_call_in_turn),
                math.log1p(sample.previous_reasoning_tokens),
                math.log1p(sample.previous_visible_output_tokens),
            ]
            if self.include_visible_output:
                numeric.extend(
                    [
                        math.log1p(sample.visible_output_tokens),
                        sample.visible_output_tokens / max(1, sample.input_tokens),
                    ]
                )
            matrix[row_index, :numeric_width] = numeric
            model_index = model_positions.get(sample.model, len(self._models))
            effort_index = effort_positions.get(sample.effort, len(self._efforts))
            matrix[row_index, numeric_width + model_index] = 1.0
            matrix[
                row_index,
                numeric_width + len(self._models) + 1 + effort_index,
            ] = 1.0
        return matrix

    def fit(self, samples: Sequence[HiddenTokenSample]) -> "QuantileBoostingEstimator":
        if not samples:
            raise ValueError("cannot fit on an empty sample")
        try:
            import numpy as np
            from sklearn.ensemble import HistGradientBoostingRegressor
        except ImportError as exc:  # pragma: no cover - exercised by CLI environment
            raise RuntimeError(
                "scikit-learn and NumPy are required for the boosting estimator"
            ) from exc

        self._fit_categories(samples)
        features = self._features(samples)
        target = np.log1p(
            np.asarray([sample.reasoning_tokens for sample in samples], dtype=float)
        )
        common = {
            "learning_rate": 0.06,
            "max_iter": self.max_iter,
            "max_leaf_nodes": 31,
            "min_samples_leaf": 30,
            "l2_regularization": 0.2,
            "early_stopping": True,
            "validation_fraction": 0.1,
            "n_iter_no_change": 20,
            "random_state": self.random_state,
        }
        self._p50 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.5, **common
        ).fit(features, target)
        self._p90 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.9, **common
        ).fit(features, target)
        return self

    def predict(self, samples: Sequence[HiddenTokenSample]) -> tuple[list[float], list[float]]:
        if self._p50 is None or self._p90 is None:
            raise RuntimeError("fit must be called before predict")
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("NumPy is required for prediction") from exc
        features = self._features(samples)
        p50 = np.maximum(0.0, np.expm1(self._p50.predict(features)))
        p90 = np.maximum(p50, np.maximum(0.0, np.expm1(self._p90.predict(features))))
        return p50.tolist(), p90.tolist()


def _session_count(samples: Sequence[HiddenTokenSample]) -> int:
    return len({sample.session_id for sample in samples})


def split_summary(samples: Sequence[HiddenTokenSample]) -> dict[str, Any]:
    if not samples:
        return {"samples": 0, "sessions": 0, "start": None, "end": None}
    ordered = sorted(samples, key=lambda sample: sample.timestamp_epoch)
    return {
        "samples": len(samples),
        "sessions": _session_count(samples),
        "start": ordered[0].timestamp,
        "end": ordered[-1].timestamp,
    }


def _evaluate_model(
    *,
    actual_calibration: Sequence[int],
    calibration_p50: Sequence[float],
    calibration_p90: Sequence[float],
    actual_test: Sequence[int],
    test_p50: Sequence[float],
    test_p90: Sequence[float],
    target_coverage: float,
) -> tuple[dict[str, Any], list[float]]:
    adjustment = conformal_upper_adjustment(
        actual_calibration, calibration_p90, coverage=target_coverage
    )
    calibrated_upper = [
        max(point, upper + adjustment, 0.0)
        for point, upper in zip(test_p50, test_p90)
    ]
    return (
        {
            "point": point_metrics(actual_test, test_p50),
            "raw_p90": upper_bound_metrics(actual_test, test_p90),
            "calibrated_p90": upper_bound_metrics(actual_test, calibrated_upper),
            "conformal_adjustment_tokens": adjustment,
            "prediction_distribution": distribution(test_p50),
        },
        calibrated_upper,
    )


def _cohort_report(
    samples: Sequence[HiddenTokenSample],
    predicted: Sequence[float],
    key_name: str,
) -> list[dict[str, Any]]:
    grouped_actual: dict[str, list[int]] = defaultdict(list)
    grouped_predicted: dict[str, list[float]] = defaultdict(list)
    for sample, estimate in zip(samples, predicted):
        key = str(getattr(sample, key_name))
        grouped_actual[key].append(sample.reasoning_tokens)
        grouped_predicted[key].append(estimate)
    result = []
    for key in sorted(grouped_actual, key=lambda item: (-len(grouped_actual[item]), item)):
        actual = grouped_actual[key]
        estimate = grouped_predicted[key]
        result.append(
            {
                key_name: key,
                "actual": distribution(actual),
                "point": point_metrics(actual, estimate),
            }
        )
    return result


def evaluate_estimators(
    samples: Sequence[HiddenTokenSample],
    *,
    max_iter: int = 180,
    target_coverage: float = 0.9,
) -> dict[str, Any]:
    """Fit baselines and two quantile models, then evaluate on held-out sessions."""

    split = chronological_session_split(samples)
    actual_calibration = [sample.reasoning_tokens for sample in split.calibration]
    actual_test = [sample.reasoning_tokens for sample in split.test]

    baseline = CohortQuantileBaseline().fit(split.train)
    baseline_cal_p50 = baseline.predict(split.calibration, 0.5)
    baseline_cal_p90 = baseline.predict(split.calibration, 0.9)
    baseline_test_p50 = baseline.predict(split.test, 0.5)
    baseline_test_p90 = baseline.predict(split.test, 0.9)
    baseline_report, _ = _evaluate_model(
        actual_calibration=actual_calibration,
        calibration_p50=baseline_cal_p50,
        calibration_p90=baseline_cal_p90,
        actual_test=actual_test,
        test_p50=baseline_test_p50,
        test_p90=baseline_test_p90,
        target_coverage=target_coverage,
    )

    preflight = QuantileBoostingEstimator(
        include_visible_output=False, max_iter=max_iter
    ).fit(split.train)
    preflight_cal_p50, preflight_cal_p90 = preflight.predict(split.calibration)
    preflight_test_p50, preflight_test_p90 = preflight.predict(split.test)
    preflight_report, _ = _evaluate_model(
        actual_calibration=actual_calibration,
        calibration_p50=preflight_cal_p50,
        calibration_p90=preflight_cal_p90,
        actual_test=actual_test,
        test_p50=preflight_test_p50,
        test_p90=preflight_test_p90,
        target_coverage=target_coverage,
    )

    completion = QuantileBoostingEstimator(
        include_visible_output=True, max_iter=max_iter
    ).fit(split.train)
    completion_cal_p50, completion_cal_p90 = completion.predict(split.calibration)
    completion_test_p50, completion_test_p90 = completion.predict(split.test)
    completion_report, completion_upper = _evaluate_model(
        actual_calibration=actual_calibration,
        calibration_p50=completion_cal_p50,
        calibration_p90=completion_cal_p90,
        actual_test=actual_test,
        test_p50=completion_test_p50,
        test_p90=completion_test_p90,
        target_coverage=target_coverage,
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "target": "provider-reported reasoning_output_tokens count",
        "privacy": (
            "numeric usage and request metadata only; no prompt, response, tool "
            "argument, or hidden-reasoning content retained"
        ),
        "method": {
            "split": "chronological 60/20/20 split, grouped by rollout session",
            "point_target": "conditional P50 of log1p(reasoning_output_tokens)",
            "upper_target": "conditional P90 plus one-sided split-conformal correction",
            "target_coverage": target_coverage,
            "preflight_features": [
                "model",
                "reasoning effort",
                "preflight input-token count",
                "context-window utilization",
                "call position",
                "prior calls in the same turn",
            ],
            "completion_additional_features": [
                "current visible output-token count"
            ],
            "evaluation_proxies": {
                "input_tokens": (
                    "official completed-call count used as a proxy for a request-time "
                    "tokenizer estimate"
                ),
                "visible_output_tokens": (
                    "official output minus reasoning count used as an oracle proxy for "
                    "independently tokenized visible output; completion results are an "
                    "optimistic ceiling"
                ),
            },
        },
        "dataset": {
            "samples": len(samples),
            "sessions": _session_count(samples),
            "reasoning_tokens": distribution(
                [sample.reasoning_tokens for sample in samples]
            ),
            "models": dict(Counter(sample.model for sample in samples).most_common()),
            "efforts": dict(Counter(sample.effort for sample in samples).most_common()),
        },
        "split": {
            "train": split_summary(split.train),
            "calibration": split_summary(split.calibration),
            "test": split_summary(split.test),
        },
        "held_out_test": {
            "actual_reasoning_tokens": distribution(actual_test),
            "models": dict(
                Counter(sample.model for sample in split.test).most_common()
            ),
            "efforts": dict(
                Counter(sample.effort for sample in split.test).most_common()
            ),
        },
        "estimators": {
            "cohort_median_baseline": baseline_report,
            "preflight_quantile_boosting": preflight_report,
            "completion_quantile_boosting": completion_report,
        },
        "completion_breakdown_by_effort": _cohort_report(
            split.test, completion_test_p50, "effort"
        ),
        "completion_breakdown_by_model": _cohort_report(
            split.test, completion_test_p50, "model"
        ),
        "completion_calibrated_p90_distribution": distribution(completion_upper),
    }


def load_stats_dict(stats: LoadStats) -> dict[str, int]:
    return asdict(stats)
