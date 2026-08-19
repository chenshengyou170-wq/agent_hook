"""Causal checkpoint estimation of provider-reported reasoning-token counts.

``PALACE-RT`` is an offline research helper for estimating the *final* number
of reasoning tokens that a still-running model call will report.  It never
reads prompt text, response text, reasoning summaries, or encrypted reasoning
payloads.  The temporal loader retains only timestamps and coarse event kinds.

The target is the completed-call ``reasoning_output_tokens`` counter.  A
checkpoint prediction is conditioned on the call still being active at that
checkpoint and uses only events whose timestamps are at or before it.  It is
not a measurement of how many hidden tokens have already been generated at an
intermediate instant, because provider APIs do not expose that ground truth.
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

from .hidden_token_estimator import (
    DatasetSplit,
    HiddenTokenSample,
    chronological_session_split,
    conformal_upper_adjustment,
    distribution,
    point_metrics,
    split_summary,
    upper_bound_metrics,
)
from .palace_lite import CausalHistoryFeatures, causal_history_features


_MODEL_TOOL_ITEM_TYPES = frozenset(
    {
        "custom_tool_call",
        "function_call",
        "image_generation_call",
        "tool_search_call",
        "web_search_call",
    }
)
_TOOL_OUTPUT_ITEM_TYPES = frozenset(
    {
        "custom_tool_call_output",
        "function_call_output",
        "tool_search_output",
    }
)
_EVENT_KINDS = (
    "reasoning_item",
    "reasoning_update",
    "assistant_item",
    "assistant_update",
    "tool_call",
)


@dataclass(frozen=True, slots=True)
class TemporalObservation:
    """One content-free model event relative to the start of a call."""

    elapsed_seconds: float
    kind: str


@dataclass(frozen=True, slots=True)
class TemporalCallTrace:
    """Content-free timing trace aligned to one provider usage event."""

    session_id: str
    session_call_index: int
    usage_timestamp_epoch: float
    model_duration_seconds: float
    usage_delay_seconds: float
    observations: tuple[TemporalObservation, ...]


@dataclass(frozen=True, slots=True)
class TemporalLoadStats:
    files_scanned: int
    files_with_traces: int
    traces_loaded: int
    malformed_json_lines: int
    invalid_usage_events: int
    usage_events_without_trace: int


@dataclass(frozen=True, slots=True)
class CheckpointSample:
    """Features observable while a call is still active at one checkpoint."""

    sample: HiddenTokenSample
    history: CausalHistoryFeatures
    checkpoint_seconds: float
    observation_count: int
    reasoning_item_count: int
    reasoning_update_count: int
    assistant_item_count: int
    assistant_update_count: int
    tool_call_count: int
    has_observation: int
    first_observation_latency_seconds: float
    seconds_since_last_observation: float
    last_observation_kind: str
    # BB-PLP's content-free analogue of PLP's generated-prefix representation.
    # The vector is derived exclusively from event kinds and event timestamps at
    # or before the checkpoint.  ``remaining_duration_seconds`` is a training
    # label for an auxiliary progress head and is never fed to the token model.
    prefix_dynamics: tuple[float, ...]
    remaining_duration_seconds: float


def _prefix_dynamics(
    observations: Sequence[TemporalObservation],
    checkpoint_seconds: float,
) -> tuple[float, ...]:
    """Pool a content-free event prefix at several temporal resolutions.

    PLP pools hidden states from every generated token.  A closed provider API
    does not expose those states, so BB-PLP instead pools the only causal prefix
    that is observable here: coarse event kinds and their timestamps.  Absolute
    text, reasoning summaries, tool arguments, and post-checkpoint events are
    deliberately absent.
    """

    checkpoint = max(0.001, float(checkpoint_seconds))
    visible = tuple(
        sorted(
            (
                item
                for item in observations
                if 0.0 <= item.elapsed_seconds <= checkpoint
            ),
            key=lambda item: item.elapsed_seconds,
        )
    )
    times = [item.elapsed_seconds for item in visible]
    features: list[float] = [math.log1p(checkpoint), checkpoint / 60.0]

    if times:
        phases = [value / checkpoint for value in times]
        gaps = [times[0], *(right - left for left, right in zip(times, times[1:]))]
        features.extend(
            [
                statistics.fmean(phases),
                statistics.pstdev(phases),
                min(phases),
                max(phases),
                math.log1p(statistics.fmean(gaps)),
                math.log1p(statistics.pstdev(gaps)),
                math.log1p(max(gaps)),
                len({item.kind for item in visible}) / len(_EVENT_KINDS),
            ]
        )
    else:
        features.extend([0.0] * 8)

    # Short windows react to bursts; long windows retain slow-stage context.
    for window in (1.0, 2.0, 5.0, 10.0, 20.0):
        features.append(
            sum(value >= checkpoint - window for value in times) / window
        )
    for half_life in (1.0, 2.0, 5.0, 10.0, 20.0):
        features.append(
            sum(
                math.exp(-(checkpoint - value) / half_life)
                for value in times
            )
        )

    # Keep phase, recency, burst rate, and decayed activity for every kind.
    for kind in _EVENT_KINDS:
        kind_times = [
            item.elapsed_seconds for item in visible if item.kind == kind
        ]
        if kind_times:
            kind_phases = [value / checkpoint for value in kind_times]
            features.extend(
                [
                    min(kind_phases),
                    max(kind_phases),
                    math.log1p(checkpoint - max(kind_times)),
                    statistics.fmean(kind_phases),
                    statistics.pstdev(kind_phases),
                    sum(value >= checkpoint - 5.0 for value in kind_times) / 5.0,
                    sum(value >= checkpoint - 10.0 for value in kind_times) / 10.0,
                    sum(
                        math.exp(-(checkpoint - value) / 5.0)
                        for value in kind_times
                    ),
                ]
            )
        else:
            features.extend(
                [0.0, 0.0, math.log1p(checkpoint), 0.0, 0.0, 0.0, 0.0, 0.0]
            )

    # Transition rates distinguish, for example, a reasoning burst followed by
    # a tool call from several repeated status updates without inspecting text.
    transition_denominator = max(1, len(visible) - 1)
    for left_kind in _EVENT_KINDS:
        for right_kind in _EVENT_KINDS:
            features.append(
                sum(
                    left.kind == left_kind and right.kind == right_kind
                    for left, right in zip(visible, visible[1:])
                )
                / transition_denominator
            )
    return tuple(features)


def _parse_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _valid_usage(payload: Mapping[str, Any]) -> bool:
    if payload.get("type") != "token_count":
        return False
    info = payload.get("info")
    if not isinstance(info, Mapping):
        return False
    usage = info.get("last_token_usage")
    if not isinstance(usage, Mapping):
        return False
    return all(
        type(usage.get(key)) is int and int(usage[key]) >= 0
        for key in ("input_tokens", "output_tokens", "reasoning_output_tokens")
    )


def _observation_kind(event_type: object, payload: Mapping[str, Any]) -> str | None:
    payload_type = payload.get("type")
    if event_type == "response_item":
        if payload_type == "reasoning":
            return "reasoning_item"
        if payload_type == "agent_message":
            return "assistant_item"
        if payload_type == "message" and payload.get("role") == "assistant":
            return "assistant_item"
        if payload_type in _MODEL_TOOL_ITEM_TYPES:
            return "tool_call"
    if event_type == "event_msg":
        if payload_type == "agent_reasoning":
            return "reasoning_update"
        if payload_type == "agent_message":
            return "assistant_update"
    return None


def _session_traces(
    path: Path,
    session_id: str,
) -> tuple[list[TemporalCallTrace], int, int, int]:
    traces: list[TemporalCallTrace] = []
    malformed = 0
    invalid_usage = 0
    usage_without_trace = 0
    call_index = 0
    active_start: float | None = None
    pending_next_start: float | None = None
    observations: list[tuple[float, str]] = []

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
            timestamp = _parse_timestamp(event.get("timestamp"))
            if timestamp is None:
                continue
            event_type = event.get("type")
            payload_type = payload.get("type")

            if event_type == "event_msg" and payload_type in {
                "task_started",
                "user_message",
            }:
                if active_start is None:
                    active_start = timestamp
                continue

            if (
                event_type == "response_item"
                and payload_type == "message"
                and payload.get("role") == "user"
            ):
                if active_start is None:
                    active_start = timestamp
                continue

            if event_type == "response_item" and payload_type in _TOOL_OUTPUT_ITEM_TYPES:
                pending_next_start = max(pending_next_start or timestamp, timestamp)
                continue

            kind = _observation_kind(event_type, payload)
            if kind is not None:
                # Deliberately retain only timestamp and event kind.  In
                # particular, do not inspect reasoning summary/text fields.
                observations.append((timestamp, kind))
                continue

            if event_type != "event_msg" or payload_type != "token_count":
                continue
            if not _valid_usage(payload):
                invalid_usage += 1
                continue

            if active_start is not None and observations:
                model_end = max(item[0] for item in observations)
                if model_end >= active_start:
                    relative = tuple(
                        TemporalObservation(
                            elapsed_seconds=max(0.0, item_timestamp - active_start),
                            kind=item_kind,
                        )
                        for item_timestamp, item_kind in observations
                        if active_start <= item_timestamp <= model_end
                    )
                    traces.append(
                        TemporalCallTrace(
                            session_id=session_id,
                            session_call_index=call_index,
                            usage_timestamp_epoch=timestamp,
                            model_duration_seconds=model_end - active_start,
                            usage_delay_seconds=max(0.0, timestamp - model_end),
                            observations=relative,
                        )
                    )
                else:
                    usage_without_trace += 1
            else:
                usage_without_trace += 1

            # The app-server commonly emits usage after delivering a tool
            # result.  That result is the causal start boundary for the next
            # provider call, not an event in the call that just completed.
            call_index += 1
            active_start = pending_next_start
            pending_next_start = None
            observations = []

    return traces, malformed, invalid_usage, usage_without_trace


def load_temporal_traces(
    sessions_root: Path,
    *,
    max_files: int | None = None,
) -> tuple[list[TemporalCallTrace], TemporalLoadStats]:
    """Load content-free event timings from local rollout files."""

    files = sorted(sessions_root.expanduser().rglob("rollout-*.jsonl"))
    if max_files is not None:
        if max_files <= 0:
            raise ValueError("max_files must be positive")
        files = files[-max_files:]

    root = sessions_root.expanduser().resolve()
    traces: list[TemporalCallTrace] = []
    malformed = 0
    invalid_usage = 0
    usage_without_trace = 0
    files_with_traces = 0
    for path in files:
        resolved = path.resolve()
        try:
            session_id = resolved.relative_to(root).as_posix()
        except ValueError:
            session_id = resolved.name
        rows, bad_lines, bad_usage, missing = _session_traces(resolved, session_id)
        if rows:
            files_with_traces += 1
            traces.extend(rows)
        malformed += bad_lines
        invalid_usage += bad_usage
        usage_without_trace += missing

    traces.sort(key=lambda row: (row.session_id, row.session_call_index))
    return traces, TemporalLoadStats(
        files_scanned=len(files),
        files_with_traces=files_with_traces,
        traces_loaded=len(traces),
        malformed_json_lines=malformed,
        invalid_usage_events=invalid_usage,
        usage_events_without_trace=usage_without_trace,
    )


def _trace_index(
    traces: Iterable[TemporalCallTrace],
) -> dict[tuple[str, int], TemporalCallTrace]:
    indexed: dict[tuple[str, int], TemporalCallTrace] = {}
    for trace in traces:
        key = (trace.session_id, trace.session_call_index)
        if key in indexed:
            raise ValueError(f"duplicate temporal trace for {key[0]}#{key[1]}")
        indexed[key] = trace
    return indexed


def build_checkpoint_samples(
    samples: Sequence[HiddenTokenSample],
    traces: Iterable[TemporalCallTrace],
    *,
    checkpoint_seconds: float,
) -> list[CheckpointSample]:
    """Build a causal survivor set for one active-time checkpoint."""

    if checkpoint_seconds <= 0:
        raise ValueError("checkpoint_seconds must be positive")
    indexed = _trace_index(traces)
    histories = causal_history_features(samples)
    result: list[CheckpointSample] = []
    for sample, history in zip(samples, histories):
        trace = indexed.get((sample.session_id, sample.session_call_index))
        if trace is None or trace.model_duration_seconds < checkpoint_seconds:
            continue
        visible = tuple(
            item
            for item in trace.observations
            if item.elapsed_seconds <= checkpoint_seconds
        )
        counts = Counter(item.kind for item in visible)
        if visible:
            first_latency = min(item.elapsed_seconds for item in visible)
            last = max(visible, key=lambda item: item.elapsed_seconds)
            seconds_since_last = max(
                0.0, checkpoint_seconds - last.elapsed_seconds
            )
            last_kind = last.kind
        else:
            first_latency = checkpoint_seconds
            seconds_since_last = checkpoint_seconds
            last_kind = "none"
        result.append(
            CheckpointSample(
                sample=sample,
                history=history,
                checkpoint_seconds=checkpoint_seconds,
                observation_count=len(visible),
                reasoning_item_count=counts["reasoning_item"],
                reasoning_update_count=counts["reasoning_update"],
                assistant_item_count=counts["assistant_item"],
                assistant_update_count=counts["assistant_update"],
                tool_call_count=counts["tool_call"],
                has_observation=int(bool(visible)),
                first_observation_latency_seconds=first_latency,
                seconds_since_last_observation=seconds_since_last,
                last_observation_kind=last_kind,
                prefix_dynamics=_prefix_dynamics(
                    trace.observations,
                    checkpoint_seconds,
                ),
                remaining_duration_seconds=max(
                    0.0,
                    trace.model_duration_seconds - checkpoint_seconds,
                ),
            )
        )
    return result


def _chronological_train_holdout(
    samples: Sequence[HiddenTokenSample],
    *,
    fit_fraction: float = 0.8,
) -> tuple[tuple[HiddenTokenSample, ...], tuple[HiddenTokenSample, ...]]:
    """Split whole training sessions for model choice without touching test."""

    if not 0 < fit_fraction < 1:
        raise ValueError("fit_fraction must be between zero and one")
    grouped: dict[str, list[HiddenTokenSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.session_id].append(sample)
    if len(grouped) < 2:
        raise ValueError("at least two sessions are required for a holdout")
    ordered = sorted(
        grouped.items(),
        key=lambda item: (
            min(sample.timestamp_epoch for sample in item[1]),
            item[0],
        ),
    )
    target = len(samples) * fit_fraction
    cumulative = 0
    cut = 1
    for index, (_, rows) in enumerate(ordered[:-1], start=1):
        cumulative += len(rows)
        cut = index
        if cumulative >= target:
            break

    def flatten(groups: Sequence[tuple[str, list[HiddenTokenSample]]]):
        return tuple(
            sorted(
                (sample for _, rows in groups for sample in rows),
                key=lambda sample: sample.timestamp_epoch,
            )
        )

    return flatten(ordered[:cut]), flatten(ordered[cut:])


def _boosting_parameters(max_iter: int, random_state: int) -> dict[str, Any]:
    return {
        "learning_rate": 0.06,
        "max_iter": max_iter,
        "max_leaf_nodes": 31,
        "min_samples_leaf": 30,
        "l2_regularization": 0.2,
        "early_stopping": True,
        "validation_fraction": 0.1,
        "n_iter_no_change": 20,
        "random_state": random_state,
    }


class _CheckpointFeatureEncoder:
    """Encode request metadata, causal history, and optional event timings."""

    def __init__(self, *, include_temporal: bool):
        self.include_temporal = include_temporal
        self.models: list[str] = []
        self.efforts: list[str] = []

    def fit(self, rows: Sequence[CheckpointSample]) -> "_CheckpointFeatureEncoder":
        self.models = sorted({row.sample.model for row in rows})
        self.efforts = sorted({row.sample.effort for row in rows})
        return self

    def transform(self, rows: Sequence[CheckpointSample]):
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - optional research deps
            raise RuntimeError("NumPy is required for PALACE-RT") from exc

        model_positions = {value: index for index, value in enumerate(self.models)}
        effort_positions = {value: index for index, value in enumerate(self.efforts)}
        static_width = 23
        temporal_width = 15 if self.include_temporal else 0
        category_width = len(self.models) + 1 + len(self.efforts) + 1
        matrix = np.zeros(
            (len(rows), static_width + temporal_width + category_width),
            dtype=float,
        )
        for row_index, row in enumerate(rows):
            sample = row.sample
            history = row.history
            context_window = max(1, sample.context_window)
            cached_fraction = sample.cached_input_tokens / max(1, sample.input_tokens)
            uncached_input = max(0, sample.input_tokens - sample.cached_input_tokens)
            numeric = [
                math.log1p(sample.input_tokens),
                sample.input_tokens / context_window,
                math.log1p(context_window),
                math.log1p(sample.cached_input_tokens),
                cached_fraction,
                math.log1p(uncached_input),
                math.log1p(sample.session_call_index),
                math.log1p(sample.turn_index),
                math.log1p(sample.turn_call_index),
                float(sample.has_previous_call_in_turn),
                math.log1p(sample.previous_reasoning_tokens),
                math.log1p(sample.previous_visible_output_tokens),
                math.log1p(history.prior_call_count),
                math.log1p(history.last_reasoning_tokens),
                math.log1p(history.recent_mean_reasoning_tokens),
                math.log1p(history.recent_median_reasoning_tokens),
                history.recent_reasoning_zero_rate,
                math.log1p(history.last_visible_output_tokens),
                math.log1p(history.recent_mean_visible_output_tokens),
                math.log1p(history.last_input_tokens),
                history.relative_input_change,
                history.last_cached_fraction,
                uncached_input / max(1, sample.input_tokens),
            ]
            if self.include_temporal:
                checkpoint = max(0.001, row.checkpoint_seconds)
                numeric.extend(
                    [
                        math.log1p(row.observation_count),
                        math.log1p(row.reasoning_item_count),
                        math.log1p(row.reasoning_update_count),
                        math.log1p(row.assistant_item_count),
                        math.log1p(row.assistant_update_count),
                        math.log1p(row.tool_call_count),
                        float(row.has_observation),
                        math.log1p(row.first_observation_latency_seconds),
                        math.log1p(row.seconds_since_last_observation),
                        row.observation_count / checkpoint,
                        *(
                            float(row.last_observation_kind == kind)
                            for kind in _EVENT_KINDS
                        ),
                    ]
                )
            numeric_width = len(numeric)
            matrix[row_index, :numeric_width] = numeric
            model_index = model_positions.get(sample.model, len(self.models))
            effort_index = effort_positions.get(sample.effort, len(self.efforts))
            matrix[row_index, numeric_width + model_index] = 1.0
            matrix[
                row_index,
                numeric_width + len(self.models) + 1 + effort_index,
            ] = 1.0
        return matrix


class _BBPLPFeatureEncoder:
    """Append multi-scale prefix dynamics to the existing causal metadata."""

    def __init__(self):
        self.base = _CheckpointFeatureEncoder(include_temporal=True)
        self.prefix_width: int | None = None

    def fit(self, rows: Sequence[CheckpointSample]) -> "_BBPLPFeatureEncoder":
        if not rows:
            raise ValueError("cannot fit an empty BB-PLP encoder")
        widths = {len(row.prefix_dynamics) for row in rows}
        if len(widths) != 1:
            raise ValueError("all BB-PLP prefix vectors must have the same width")
        self.prefix_width = widths.pop()
        self.base.fit(rows)
        return self

    def transform(self, rows: Sequence[CheckpointSample]):
        if self.prefix_width is None:
            raise RuntimeError("fit must be called before transform")
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover - optional research deps
            raise RuntimeError("NumPy is required for BB-PLP") from exc
        if any(len(row.prefix_dynamics) != self.prefix_width for row in rows):
            raise ValueError("BB-PLP prefix width differs from the fitted encoder")
        base = self.base.transform(rows)
        prefix = np.asarray([row.prefix_dynamics for row in rows], dtype=float)
        return np.concatenate((base, prefix), axis=1)


@dataclass(frozen=True, slots=True)
class BBPLPForecast:
    """One BB-PLP forecast at a live checkpoint."""

    final_reasoning_p50: float
    final_reasoning_p90: float
    remaining_duration_p50_seconds: float
    remaining_duration_p90_seconds: float
    progress_p50: float


class BlackBoxPLPEstimator:
    """PLP-inspired progressive estimator for a closed provider API.

    The estimator combines two robust views of the heavy-tailed target: raw
    token quantiles preserve the upper tail, while log-token quantiles stabilize
    short calls.  A separate remaining-duration head supplies an interpretable
    progress estimate but never masquerades as hidden-token ground truth.
    """

    def __init__(
        self,
        *,
        max_iter: int = 140,
        min_samples_leaf: int = 15,
        raw_weight: float = 0.75,
        random_state: int = 20260812,
    ):
        if min_samples_leaf <= 0:
            raise ValueError("min_samples_leaf must be positive")
        if not 0.0 <= raw_weight <= 1.0:
            raise ValueError("raw_weight must be between zero and one")
        self.max_iter = max_iter
        self.min_samples_leaf = min_samples_leaf
        self.raw_weight = raw_weight
        self.random_state = random_state
        self.encoder = _BBPLPFeatureEncoder()
        self._raw_p50: Any = None
        self._raw_p90: Any = None
        self._log_p50: Any = None
        self._log_p90: Any = None
        self._remaining_p50: Any = None
        self._remaining_p90: Any = None

    def _parameters(self) -> dict[str, Any]:
        parameters = _boosting_parameters(self.max_iter, self.random_state)
        parameters["min_samples_leaf"] = self.min_samples_leaf
        return parameters

    def fit(self, rows: Sequence[CheckpointSample]) -> "BlackBoxPLPEstimator":
        if not rows:
            raise ValueError("cannot fit on an empty checkpoint dataset")
        try:
            import numpy as np
            from sklearn.ensemble import HistGradientBoostingRegressor
        except ImportError as exc:  # pragma: no cover - optional research deps
            raise RuntimeError(
                "NumPy and scikit-learn are required for BB-PLP"
            ) from exc

        features = self.encoder.fit(rows).transform(rows)
        target = np.asarray(
            [row.sample.reasoning_tokens for row in rows], dtype=float
        )
        log_target = np.log1p(target)
        remaining = np.log1p(
            np.asarray(
                [row.remaining_duration_seconds for row in rows], dtype=float
            )
        )
        common = self._parameters()
        self._raw_p50 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.5, **common
        ).fit(features, target)
        self._raw_p90 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.9, **common
        ).fit(features, target)
        self._log_p50 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.5, **common
        ).fit(features, log_target)
        self._log_p90 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.9, **common
        ).fit(features, log_target)
        self._remaining_p50 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.5, **common
        ).fit(features, remaining)
        self._remaining_p90 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.9, **common
        ).fit(features, remaining)
        return self

    def _predict_arrays(self, rows: Sequence[CheckpointSample]):
        models = (
            self._raw_p50,
            self._raw_p90,
            self._log_p50,
            self._log_p90,
            self._remaining_p50,
            self._remaining_p90,
        )
        if any(model is None for model in models):
            raise RuntimeError("fit must be called before predict")
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("NumPy is required for BB-PLP") from exc
        features = self.encoder.transform(rows)
        raw_p50 = np.maximum(0.0, self._raw_p50.predict(features))
        raw_p90 = np.maximum(0.0, self._raw_p90.predict(features))
        log_p50 = np.maximum(0.0, np.expm1(self._log_p50.predict(features)))
        log_p90 = np.maximum(0.0, np.expm1(self._log_p90.predict(features)))
        weight = self.raw_weight
        p50 = weight * raw_p50 + (1.0 - weight) * log_p50
        p90 = np.maximum(
            p50,
            weight * raw_p90 + (1.0 - weight) * log_p90,
        )
        remaining_p50 = np.maximum(
            0.0,
            np.expm1(self._remaining_p50.predict(features)),
        )
        remaining_p90 = np.maximum(
            remaining_p50,
            np.maximum(
                0.0,
                np.expm1(self._remaining_p90.predict(features)),
            ),
        )
        return p50, p90, remaining_p50, remaining_p90

    def predict(
        self, rows: Sequence[CheckpointSample]
    ) -> tuple[list[float], list[float]]:
        p50, p90, _, _ = self._predict_arrays(rows)
        return p50.tolist(), p90.tolist()

    def forecast(self, rows: Sequence[CheckpointSample]) -> list[BBPLPForecast]:
        p50, p90, remaining_p50, remaining_p90 = self._predict_arrays(rows)
        forecasts = []
        for row, point, upper, remaining, remaining_upper in zip(
            rows,
            p50,
            p90,
            remaining_p50,
            remaining_p90,
        ):
            checkpoint = max(0.0, row.checkpoint_seconds)
            progress = checkpoint / max(checkpoint + float(remaining), 0.001)
            forecasts.append(
                BBPLPForecast(
                    final_reasoning_p50=float(point),
                    final_reasoning_p90=float(upper),
                    remaining_duration_p50_seconds=float(remaining),
                    remaining_duration_p90_seconds=float(remaining_upper),
                    progress_p50=min(1.0, max(0.0, float(progress))),
                )
            )
        return forecasts


class CheckpointQuantileEstimator:
    """Direct P50/P90 model for one survivor checkpoint."""

    def __init__(
        self,
        *,
        include_temporal: bool,
        max_iter: int = 140,
        random_state: int = 20260812,
    ):
        self.include_temporal = include_temporal
        self.max_iter = max_iter
        self.random_state = random_state
        self.encoder = _CheckpointFeatureEncoder(include_temporal=include_temporal)
        self._p50: Any = None
        self._p90: Any = None

    def fit(
        self, rows: Sequence[CheckpointSample]
    ) -> "CheckpointQuantileEstimator":
        if not rows:
            raise ValueError("cannot fit on an empty checkpoint dataset")
        try:
            import numpy as np
            from sklearn.ensemble import HistGradientBoostingRegressor
        except ImportError as exc:  # pragma: no cover - optional research deps
            raise RuntimeError(
                "NumPy and scikit-learn are required for PALACE-RT"
            ) from exc
        features = self.encoder.fit(rows).transform(rows)
        target = np.log1p(
            np.asarray([row.sample.reasoning_tokens for row in rows], dtype=float)
        )
        common = _boosting_parameters(self.max_iter, self.random_state)
        self._p50 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.5, **common
        ).fit(features, target)
        self._p90 = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.9, **common
        ).fit(features, target)
        return self

    def predict(
        self, rows: Sequence[CheckpointSample]
    ) -> tuple[list[float], list[float]]:
        if self._p50 is None or self._p90 is None:
            raise RuntimeError("fit must be called before predict")
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("NumPy is required for PALACE-RT") from exc
        features = self.encoder.transform(rows)
        p50 = np.maximum(0.0, np.expm1(self._p50.predict(features)))
        p90 = np.maximum(
            p50,
            np.maximum(0.0, np.expm1(self._p90.predict(features))),
        )
        return p50.tolist(), p90.tolist()


class HurdleCheckpointEstimator:
    """Zero/non-zero classifier plus positive conditional quantile models."""

    _positive_quantiles = (0.25, 0.5, 0.9, 0.95)

    def __init__(
        self,
        *,
        max_iter: int = 140,
        random_state: int = 20260812,
    ):
        self.max_iter = max_iter
        self.random_state = random_state
        self.encoder = _CheckpointFeatureEncoder(include_temporal=True)
        self._classifier: Any = None
        self._constant_positive_probability: float | None = None
        self._positive_models: dict[float, Any] = {}

    def fit(self, rows: Sequence[CheckpointSample]) -> "HurdleCheckpointEstimator":
        if not rows:
            raise ValueError("cannot fit on an empty checkpoint dataset")
        try:
            import numpy as np
            from sklearn.ensemble import (
                HistGradientBoostingClassifier,
                HistGradientBoostingRegressor,
            )
        except ImportError as exc:  # pragma: no cover - optional research deps
            raise RuntimeError(
                "NumPy and scikit-learn are required for PALACE-RT"
            ) from exc
        features = self.encoder.fit(rows).transform(rows)
        target = np.asarray(
            [row.sample.reasoning_tokens for row in rows], dtype=float
        )
        positive = target > 0
        if positive.all() or (~positive).all():
            self._constant_positive_probability = float(positive[0])
        else:
            self._classifier = HistGradientBoostingClassifier(
                loss="log_loss",
                **_boosting_parameters(self.max_iter, self.random_state),
            ).fit(features, positive.astype(int))
        if not positive.any():
            return self
        positive_features = features[positive]
        positive_target = np.log1p(target[positive])
        common = _boosting_parameters(self.max_iter, self.random_state)
        for quantile in self._positive_quantiles:
            self._positive_models[quantile] = HistGradientBoostingRegressor(
                loss="quantile",
                quantile=quantile,
                **common,
            ).fit(positive_features, positive_target)
        return self

    def _positive_probability(self, features):
        import numpy as np

        if self._constant_positive_probability is not None:
            return np.full(len(features), self._constant_positive_probability)
        if self._classifier is None:
            raise RuntimeError("fit must be called before predict")
        return self._classifier.predict_proba(features)[:, 1]

    def predict(
        self, rows: Sequence[CheckpointSample]
    ) -> tuple[list[float], list[float]]:
        if not self._positive_models and self._constant_positive_probability is None:
            raise RuntimeError("fit must be called before predict")
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("NumPy is required for PALACE-RT") from exc
        features = self.encoder.transform(rows)
        probability = self._positive_probability(features)
        if not self._positive_models:
            zeros = np.zeros(len(rows), dtype=float)
            return zeros.tolist(), zeros.tolist()
        positive_predictions = np.asarray(
            [
                np.maximum(0.0, np.expm1(self._positive_models[q].predict(features)))
                for q in self._positive_quantiles
            ]
        )
        positive_predictions = np.maximum.accumulate(positive_predictions, axis=0)
        quantile_grid = np.asarray(self._positive_quantiles, dtype=float)

        def mixture_quantile(target_quantile: float):
            result = np.zeros(len(rows), dtype=float)
            for index, positive_probability in enumerate(probability):
                zero_probability = 1.0 - positive_probability
                if target_quantile <= zero_probability or positive_probability <= 0:
                    continue
                conditional = (target_quantile - zero_probability) / positive_probability
                result[index] = np.interp(
                    conditional,
                    quantile_grid,
                    positive_predictions[:, index],
                )
            return result

        p50 = mixture_quantile(0.5)
        p90 = np.maximum(p50, mixture_quantile(0.9))
        return p50.tolist(), p90.tolist()


def _model_factory(name: str, *, max_iter: int):
    if name == "metadata_direct":
        return CheckpointQuantileEstimator(
            include_temporal=False,
            max_iter=max_iter,
        )
    if name == "temporal_direct":
        return CheckpointQuantileEstimator(
            include_temporal=True,
            max_iter=max_iter,
        )
    if name == "temporal_hurdle":
        return HurdleCheckpointEstimator(max_iter=max_iter)
    if name == "blackbox_plp":
        return BlackBoxPLPEstimator(max_iter=max_iter)
    raise ValueError(f"unknown PALACE-RT model: {name}")


def _pinball_loss(
    actual: Sequence[int | float],
    predicted: Sequence[int | float],
    quantile: float,
) -> float:
    losses = []
    for observed, estimate in zip(actual, predicted):
        error = float(observed) - max(0.0, float(estimate))
        losses.append(max(quantile * error, (quantile - 1.0) * error))
    return statistics.fmean(losses)


def _tuning_report(
    rows: Sequence[CheckpointSample],
    p50: Sequence[float],
    p90: Sequence[float],
) -> dict[str, Any]:
    actual = [row.sample.reasoning_tokens for row in rows]
    return {
        "point": point_metrics(actual, p50),
        "p50_pinball_loss": _pinball_loss(actual, p50, 0.5),
        "p90_pinball_loss": _pinball_loss(actual, p90, 0.9),
    }


def _held_out_report(
    calibration_rows: Sequence[CheckpointSample],
    calibration_p50: Sequence[float],
    calibration_p90: Sequence[float],
    test_rows: Sequence[CheckpointSample],
    test_p50: Sequence[float],
    test_p90: Sequence[float],
    *,
    target_coverage: float,
) -> dict[str, Any]:
    calibration_actual = [row.sample.reasoning_tokens for row in calibration_rows]
    test_actual = [row.sample.reasoning_tokens for row in test_rows]
    adjustment = conformal_upper_adjustment(
        calibration_actual,
        calibration_p90,
        coverage=target_coverage,
    )
    calibrated_upper = [
        max(point, upper + adjustment, 0.0)
        for point, upper in zip(test_p50, test_p90)
    ]
    return {
        "point": point_metrics(test_actual, test_p50),
        "p50_pinball_loss": _pinball_loss(test_actual, test_p50, 0.5),
        "p90_pinball_loss": _pinball_loss(test_actual, test_p90, 0.9),
        "raw_p90": upper_bound_metrics(test_actual, test_p90),
        "calibrated_p90": upper_bound_metrics(test_actual, calibrated_upper),
        "conformal_adjustment_tokens": adjustment,
        "prediction_distribution": distribution(test_p50),
    }


def _remaining_duration_report(
    rows: Sequence[CheckpointSample],
    forecasts: Sequence[BBPLPForecast],
) -> dict[str, float | int | None]:
    if len(rows) != len(forecasts) or not rows:
        raise ValueError("rows and forecasts must have the same non-zero length")
    actual = [row.remaining_duration_seconds for row in rows]
    point = [forecast.remaining_duration_p50_seconds for forecast in forecasts]
    upper = [forecast.remaining_duration_p90_seconds for forecast in forecasts]
    absolute = [abs(observed - estimate) for observed, estimate in zip(actual, point)]
    denominator = sum(actual)
    return {
        "count": len(rows),
        "mae_seconds": statistics.fmean(absolute),
        "median_absolute_error_seconds": statistics.median(absolute),
        "wape": sum(absolute) / denominator if denominator else None,
        "raw_p90_coverage": (
            sum(observed <= bound for observed, bound in zip(actual, upper))
            / len(rows)
        ),
        "median_predicted_remaining_seconds": statistics.median(point),
    }


def _checkpoint_evaluation(
    split: DatasetSplit,
    development_train: Sequence[HiddenTokenSample],
    tuning: Sequence[HiddenTokenSample],
    traces: Sequence[TemporalCallTrace],
    *,
    checkpoint_seconds: float,
    max_iter: int,
    target_coverage: float,
    minimum_rows: int,
) -> dict[str, Any]:
    development_rows = build_checkpoint_samples(
        development_train,
        traces,
        checkpoint_seconds=checkpoint_seconds,
    )
    tuning_rows = build_checkpoint_samples(
        tuning,
        traces,
        checkpoint_seconds=checkpoint_seconds,
    )
    full_train_rows = build_checkpoint_samples(
        split.train,
        traces,
        checkpoint_seconds=checkpoint_seconds,
    )
    calibration_rows = build_checkpoint_samples(
        split.calibration,
        traces,
        checkpoint_seconds=checkpoint_seconds,
    )
    test_rows = build_checkpoint_samples(
        split.test,
        traces,
        checkpoint_seconds=checkpoint_seconds,
    )
    counts = {
        "development_train": len(development_rows),
        "model_selection": len(tuning_rows),
        "full_train": len(full_train_rows),
        "conformal_calibration": len(calibration_rows),
        "held_out_test": len(test_rows),
    }
    if min(counts.values()) < minimum_rows:
        return {
            "checkpoint_seconds": checkpoint_seconds,
            "status": "insufficient_samples",
            "minimum_rows": minimum_rows,
            "samples": counts,
        }

    candidate_names = (
        "metadata_direct",
        "temporal_direct",
        "temporal_hurdle",
        "blackbox_plp",
    )
    tuning_reports: dict[str, Any] = {}
    for name in candidate_names:
        model = _model_factory(name, max_iter=max_iter).fit(development_rows)
        p50, p90 = model.predict(tuning_rows)
        tuning_reports[name] = _tuning_report(tuning_rows, p50, p90)

    selected_name = min(
        candidate_names,
        key=lambda name: (
            float(tuning_reports[name]["point"]["wape"]),
            float(tuning_reports[name]["point"]["mae_tokens"]),
            name,
        ),
    )

    held_out: dict[str, Any] = {}
    # Keep the previous temporal model in the final report even when BB-PLP is
    # selected, so the claimed gain is directly auditable on the same calls.
    report_names = (
        "metadata_direct",
        "temporal_direct",
        "blackbox_plp",
        selected_name,
    )
    for name in dict.fromkeys(report_names):
        model = _model_factory(name, max_iter=max_iter).fit(full_train_rows)
        calibration_p50, calibration_p90 = model.predict(calibration_rows)
        test_p50, test_p90 = model.predict(test_rows)
        model_report = _held_out_report(
            calibration_rows,
            calibration_p50,
            calibration_p90,
            test_rows,
            test_p50,
            test_p90,
            target_coverage=target_coverage,
        )
        if isinstance(model, BlackBoxPLPEstimator):
            model_report["remaining_duration"] = _remaining_duration_report(
                test_rows,
                model.forecast(test_rows),
            )
        held_out[name] = model_report

    metadata_wape = held_out["metadata_direct"]["point"]["wape"]
    selected_wape = held_out[selected_name]["point"]["wape"]
    relative_improvement = (
        0.0
        if not metadata_wape
        else (float(metadata_wape) - float(selected_wape)) / float(metadata_wape)
    )
    temporal_wape = held_out["temporal_direct"]["point"]["wape"]
    blackbox_wape = held_out["blackbox_plp"]["point"]["wape"]
    blackbox_vs_temporal = (
        0.0
        if not temporal_wape
        else (float(temporal_wape) - float(blackbox_wape))
        / float(temporal_wape)
    )
    test_actual = [row.sample.reasoning_tokens for row in test_rows]
    return {
        "checkpoint_seconds": checkpoint_seconds,
        "status": "evaluated",
        "samples": counts,
        "held_out_target": distribution(test_actual),
        "model_selection": {
            "criterion": "lowest WAPE on chronological training-session holdout",
            "selected": selected_name,
            "candidates": tuning_reports,
        },
        "held_out_test": held_out,
        "selected_vs_metadata_relative_wape_improvement": relative_improvement,
        "blackbox_plp_vs_temporal_relative_wape_improvement": blackbox_vs_temporal,
    }


def evaluate_palace_rt(
    samples: Sequence[HiddenTokenSample],
    traces: Sequence[TemporalCallTrace],
    *,
    checkpoints: Sequence[float] = (5.0, 10.0, 20.0),
    max_iter: int = 140,
    target_coverage: float = 0.9,
    minimum_rows: int = 50,
    dataset_cutoff: str | None = None,
) -> dict[str, Any]:
    """Train and evaluate leakage-resistant checkpoint estimators."""

    if not checkpoints or any(value <= 0 for value in checkpoints):
        raise ValueError("checkpoints must contain positive values")
    if len(set(checkpoints)) != len(checkpoints):
        raise ValueError("checkpoints must be unique")
    split = chronological_session_split(samples)
    development_train, tuning = _chronological_train_holdout(split.train)
    trace_keys = {(trace.session_id, trace.session_call_index) for trace in traces}
    aligned_count = sum(
        (sample.session_id, sample.session_call_index) in trace_keys
        for sample in samples
    )
    checkpoint_reports = [
        _checkpoint_evaluation(
            split,
            development_train,
            tuning,
            traces,
            checkpoint_seconds=float(checkpoint),
            max_iter=max_iter,
            target_coverage=target_coverage,
            minimum_rows=minimum_rows,
        )
        for checkpoint in sorted(checkpoints)
    ]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset_cutoff": dataset_cutoff,
        "evaluation_status": (
            "chronological session-isolated exploratory retest; aggregate metrics "
            "from this split were inspected during method development, so this is "
            "not a newly sealed blind test"
        ),
        "target": "final provider-reported reasoning_output_tokens count",
        "not_a_target": (
            "intermediate hidden-token consumption or hidden reasoning content"
        ),
        "privacy": (
            "numeric usage, request metadata, timestamps, and coarse event kinds only; "
            "no prompt, response, tool argument, reasoning summary, or encrypted "
            "reasoning content retained"
        ),
        "method": {
            "survivor_condition": (
                "each checkpoint contains only calls still active at that checkpoint"
            ),
            "causal_boundary": (
                "features include only events timestamped at or before the checkpoint"
            ),
            "split": (
                "chronological session-isolated 60/20/20 train/calibration/test; "
                "the train portion has a separate chronological 80/20 model-selection holdout"
            ),
            "selection": (
                "metadata direct quantiles versus temporal direct quantiles versus "
                "temporal zero-inflated hurdle quantiles versus BB-PLP multi-scale "
                "prefix quantiles; choose on training holdout WAPE"
            ),
            "blackbox_plp": (
                "checkpoint experts pool causal event-prefix timing at multiple scales, "
                "blend raw- and log-token quantile heads, and separately predict "
                "remaining active duration as an interpretable progress proxy"
            ),
            "upper_bound": (
                "conditional P90 plus one-sided split-conformal correction on the "
                "untouched calibration sessions"
            ),
            "input_proxy": (
                "completed-call official input tokens stand in for the request-time "
                "local/preflight estimate, so deployment accuracy may be lower"
            ),
        },
        "dataset": {
            "numeric_samples": len(samples),
            "sessions": len({sample.session_id for sample in samples}),
            "temporal_traces": len(traces),
            "aligned_numeric_samples": aligned_count,
            "models": dict(Counter(sample.model for sample in samples).most_common()),
            "efforts": dict(Counter(sample.effort for sample in samples).most_common()),
            "reasoning_tokens": distribution(
                [sample.reasoning_tokens for sample in samples]
            ),
        },
        "split": {
            "development_train": split_summary(development_train),
            "model_selection": split_summary(tuning),
            "full_train": split_summary(split.train),
            "conformal_calibration": split_summary(split.calibration),
            "held_out_test": split_summary(split.test),
        },
        "checkpoints": checkpoint_reports,
    }


def temporal_load_stats_dict(stats: TemporalLoadStats) -> dict[str, int]:
    return asdict(stats)
