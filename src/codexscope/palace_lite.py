"""PALACE-inspired semantic features for reasoning-token count experiments.

This module is deliberately an *offline research helper*.  It processes only
text that is visible in a rollout (messages, tool calls, and tool results) and
never reads ``reasoning.summary`` or ``reasoning.encrypted_content``.  Visible
text is normalized, bounded, and kept in memory; callers should persist only
aggregate metrics, never :class:`VisibleSemanticSnapshot` instances.

The prediction target remains the provider-reported
``reasoning_output_tokens`` count.  Nothing here recovers hidden reasoning
content or turns an in-flight estimate into an exact measurement.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .hidden_token_estimator import HiddenTokenSample


_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_LONG_OPAQUE_RE = re.compile(r"(?<![\w/])[A-Za-z0-9_+/=-]{32,}(?![\w/])")
_LONG_HEX_RE = re.compile(r"\b(?:0x)?[0-9a-fA-F]{24,}\b")
_LONG_NUMBER_RE = re.compile(r"\b\d{4,}\b")
_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class VisibleSemanticSnapshot:
    """Observable prompt/answer semantics for one provider usage event.

    ``request_text`` and ``response_text`` must remain ephemeral.  They are
    intentionally absent from every JSON/Markdown report produced by the
    experiment CLI.
    """

    session_id: str
    session_call_index: int
    request_text: str
    response_text: str
    response_part_count: int
    tool_call_count: int


@dataclass(frozen=True)
class SemanticLoadStats:
    files_scanned: int
    snapshots_loaded: int
    malformed_json_lines: int
    ignored_reasoning_items: int


@dataclass(frozen=True)
class CausalHistoryFeatures:
    """Signals available before the current call from completed prior calls."""

    prior_call_count: int
    last_reasoning_tokens: int
    recent_mean_reasoning_tokens: float
    recent_median_reasoning_tokens: float
    recent_reasoning_zero_rate: float
    last_visible_output_tokens: int
    recent_mean_visible_output_tokens: float
    last_input_tokens: int
    relative_input_change: float
    last_cached_fraction: float


class _TextWindow:
    """A small tail window used to avoid retaining complete session text."""

    def __init__(self, max_chars: int):
        self.max_chars = max_chars
        self._parts: deque[str] = deque()
        self._characters = 0

    def append(self, value: str) -> None:
        value = value.strip()
        if not value:
            return
        if len(value) > self.max_chars:
            value = value[-self.max_chars :]
        self._parts.append(value)
        self._characters += len(value)
        while self._characters > self.max_chars and len(self._parts) > 1:
            removed = self._parts.popleft()
            self._characters -= len(removed)

    def render(self) -> str:
        text = "\n".join(self._parts)
        return text[-self.max_chars :]

    def clear(self) -> None:
        self._parts.clear()
        self._characters = 0


def normalize_visible_text(value: str, *, max_chars: int) -> str:
    """Normalize volatile identifiers and bound visible in-memory text."""

    if max_chars < 128:
        raise ValueError("max_chars must be at least 128")
    text = _UUID_RE.sub(" <uuid> ", value)
    text = _LONG_HEX_RE.sub(" <opaque> ", text)
    text = _LONG_OPAQUE_RE.sub(" <opaque> ", text)
    text = _LONG_NUMBER_RE.sub(" <number> ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) <= max_chars:
        return text
    marker = " <middle-omitted> "
    remaining = max_chars - len(marker)
    head = remaining // 2
    tail = remaining - head
    return f"{text[:head]}{marker}{text[-tail:]}"


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, Sequence) or isinstance(content, (bytes, bytearray)):
        return ""
    parts: list[str] = []
    for item in content:
        if not isinstance(item, Mapping):
            continue
        item_type = item.get("type")
        if item_type not in {"input_text", "output_text", "text"}:
            continue
        text = item.get("text")
        if isinstance(text, str):
            parts.append(text)
    return "\n".join(parts)


def _tool_output_text(output: object) -> str:
    if isinstance(output, str):
        return output
    if not isinstance(output, Sequence) or isinstance(output, (bytes, bytearray)):
        return ""
    parts: list[str] = []
    for item in output:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, Mapping):
            text = item.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "\n".join(parts)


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


def _session_snapshots(
    path: Path,
    session_id: str,
    *,
    max_chars: int,
) -> tuple[list[VisibleSemanticSnapshot], int, int]:
    history = _TextWindow(max_chars * 2)
    response = _TextWindow(max_chars)
    delayed_input = _TextWindow(max_chars)
    snapshots: list[VisibleSemanticSnapshot] = []
    current_request: str | None = None
    response_part_count = 0
    tool_call_count = 0
    call_index = 0
    malformed = 0
    ignored_reasoning = 0

    def begin_response() -> None:
        nonlocal current_request
        if current_request is None:
            current_request = normalize_visible_text(
                history.render(), max_chars=max_chars
            )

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

            if event.get("type") == "response_item":
                item_type = payload.get("type")
                if item_type == "reasoning":
                    # The item marks the start of a model response, but its
                    # summary and encrypted payload are intentionally unread.
                    ignored_reasoning += 1
                    begin_response()
                    continue

                if item_type == "message":
                    role = payload.get("role")
                    raw_text = _content_text(payload.get("content"))
                    text = normalize_visible_text(raw_text, max_chars=max_chars)
                    if role in {"assistant"}:
                        begin_response()
                        response.append(f"assistant {text}")
                        response_part_count += int(bool(text))
                    elif role in {"user", "developer", "system"}:
                        tagged = f"{role} {text}"
                        if current_request is None:
                            history.append(tagged)
                        else:
                            delayed_input.append(tagged)
                    continue

                if item_type == "agent_message":
                    begin_response()
                    raw_text = payload.get("content")
                    if isinstance(raw_text, str):
                        text = normalize_visible_text(raw_text, max_chars=max_chars)
                        response.append(f"agent_message {text}")
                        response_part_count += int(bool(text))
                    continue

                if item_type in {"custom_tool_call", "function_call"}:
                    begin_response()
                    name = payload.get("name")
                    raw_arguments = payload.get("input", payload.get("arguments", ""))
                    arguments = (
                        normalize_visible_text(raw_arguments, max_chars=max_chars)
                        if isinstance(raw_arguments, str)
                        else ""
                    )
                    response.append(f"tool_call {name or 'unknown'} {arguments}")
                    response_part_count += 1
                    tool_call_count += 1
                    continue

                if item_type in {"custom_tool_call_output", "function_call_output"}:
                    raw_output = _tool_output_text(payload.get("output"))
                    output = normalize_visible_text(raw_output, max_chars=max_chars)
                    delayed_input.append(f"tool_result {output}")
                    continue

            if event.get("type") != "event_msg" or not _valid_usage(payload):
                continue

            request_text = current_request
            if request_text is None:
                request_text = normalize_visible_text(
                    history.render(), max_chars=max_chars
                )
            snapshots.append(
                VisibleSemanticSnapshot(
                    session_id=session_id,
                    session_call_index=call_index,
                    request_text=request_text,
                    response_text=normalize_visible_text(
                        response.render(), max_chars=max_chars
                    ),
                    response_part_count=response_part_count,
                    tool_call_count=tool_call_count,
                )
            )
            history.append(f"model_output {response.render()}")
            history.append(delayed_input.render())
            response.clear()
            delayed_input.clear()
            current_request = None
            response_part_count = 0
            tool_call_count = 0
            call_index += 1

    return snapshots, malformed, ignored_reasoning


def load_visible_semantic_snapshots(
    sessions_root: Path,
    *,
    max_files: int | None = None,
    max_chars: int = 1_600,
) -> tuple[list[VisibleSemanticSnapshot], SemanticLoadStats]:
    """Load bounded, visible-only semantic snapshots into process memory."""

    if max_chars < 128:
        raise ValueError("max_chars must be at least 128")
    files = sorted(sessions_root.expanduser().rglob("rollout-*.jsonl"))
    if max_files is not None:
        if max_files <= 0:
            raise ValueError("max_files must be positive")
        files = files[-max_files:]

    root = sessions_root.expanduser().resolve()
    snapshots: list[VisibleSemanticSnapshot] = []
    malformed = 0
    ignored_reasoning = 0
    for path in files:
        resolved = path.resolve()
        try:
            session_id = resolved.relative_to(root).as_posix()
        except ValueError:
            session_id = resolved.name
        rows, bad_lines, reasoning_items = _session_snapshots(
            resolved, session_id, max_chars=max_chars
        )
        snapshots.extend(rows)
        malformed += bad_lines
        ignored_reasoning += reasoning_items

    return snapshots, SemanticLoadStats(
        files_scanned=len(files),
        snapshots_loaded=len(snapshots),
        malformed_json_lines=malformed,
        ignored_reasoning_items=ignored_reasoning,
    )


def align_semantic_snapshots(
    samples: Sequence[HiddenTokenSample],
    snapshots: Iterable[VisibleSemanticSnapshot],
) -> list[VisibleSemanticSnapshot]:
    """Align visible semantics with numeric samples without using timestamps."""

    indexed = {
        (snapshot.session_id, snapshot.session_call_index): snapshot
        for snapshot in snapshots
    }
    if len(indexed) == 0:
        raise ValueError("no semantic snapshots were loaded")
    aligned: list[VisibleSemanticSnapshot] = []
    missing: list[tuple[str, int]] = []
    for sample in samples:
        key = (sample.session_id, sample.session_call_index)
        snapshot = indexed.get(key)
        if snapshot is None:
            missing.append(key)
        else:
            aligned.append(snapshot)
    if missing:
        preview = ", ".join(f"{session}#{index}" for session, index in missing[:3])
        raise ValueError(
            f"semantic snapshots are missing {len(missing)} numeric samples: {preview}"
        )
    return aligned


def snapshot_documents(
    snapshots: Sequence[VisibleSemanticSnapshot],
    *,
    include_response: bool,
) -> list[str]:
    """Create tagged documents for stateless feature hashing."""

    documents: list[str] = []
    for snapshot in snapshots:
        document = f"request {snapshot.request_text}"
        if include_response:
            document += f"\nanswer {snapshot.response_text}"
            document += (
                f"\nobservable response_parts_{min(snapshot.response_part_count, 9)}"
                f" tool_calls_{min(snapshot.tool_call_count, 9)}"
            )
        documents.append(document)
    return documents


def causal_history_features(
    samples: Sequence[HiddenTokenSample],
    *,
    history_size: int = 20,
) -> list[CausalHistoryFeatures]:
    """Build label-safe online features from *earlier* calls in each session.

    The current sample is appended only after its feature row is emitted.  In
    offline evaluation this mirrors deployment where completed-call official
    usage updates the state used by the next call.  It must never be described
    as knowing the current call's reasoning count while that call is running.
    """

    if history_size <= 0:
        raise ValueError("history_size must be positive")
    histories: dict[str, deque[HiddenTokenSample]] = defaultdict(
        lambda: deque(maxlen=history_size)
    )
    result: list[CausalHistoryFeatures] = []
    for sample in samples:
        history = histories[sample.session_id]
        reasoning = [row.reasoning_tokens for row in history]
        visible = [row.visible_output_tokens for row in history]
        if history:
            last = history[-1]
            relative_input_change = (sample.input_tokens - last.input_tokens) / max(
                1, last.input_tokens
            )
            features = CausalHistoryFeatures(
                prior_call_count=len(history),
                last_reasoning_tokens=last.reasoning_tokens,
                recent_mean_reasoning_tokens=statistics.fmean(reasoning),
                recent_median_reasoning_tokens=statistics.median(reasoning),
                recent_reasoning_zero_rate=(
                    sum(value == 0 for value in reasoning) / len(reasoning)
                ),
                last_visible_output_tokens=last.visible_output_tokens,
                recent_mean_visible_output_tokens=statistics.fmean(visible),
                last_input_tokens=last.input_tokens,
                relative_input_change=max(-4.0, min(4.0, relative_input_change)),
                last_cached_fraction=(
                    last.cached_input_tokens / max(1, last.input_tokens)
                ),
            )
        else:
            features = CausalHistoryFeatures(
                prior_call_count=0,
                last_reasoning_tokens=0,
                recent_mean_reasoning_tokens=0.0,
                recent_median_reasoning_tokens=0.0,
                recent_reasoning_zero_rate=0.0,
                last_visible_output_tokens=0,
                recent_mean_visible_output_tokens=0.0,
                last_input_tokens=0,
                relative_input_change=0.0,
                last_cached_fraction=0.0,
            )
        result.append(features)
        history.append(sample)
    return result


class CausalAdaptiveQuantileEstimator:
    """Metadata model with a causal per-session online adaptation state.

    This class is intended for offline evaluation.  Its batch feature builder
    uses only prior rows in each session, whose official usage would already be
    known at live prediction time.  A production integration should maintain
    the same bounded state explicitly instead of passing labelled batches.
    """

    def __init__(
        self,
        *,
        include_visible_output: bool,
        max_iter: int = 180,
        random_state: int = 20260812,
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
        except ImportError as exc:  # pragma: no cover - optional experiment deps
            raise RuntimeError("NumPy is required for PALACE-lite training") from exc

        model_positions = {value: index for index, value in enumerate(self._models)}
        effort_positions = {
            value: index for index, value in enumerate(self._efforts)
        }
        category_width = len(self._models) + 1 + len(self._efforts) + 1
        numeric_width = 27 if self.include_visible_output else 24
        matrix = np.zeros((len(samples), numeric_width + category_width), dtype=float)
        causal = causal_history_features(samples)
        for row_index, (sample, history) in enumerate(zip(samples, causal)):
            context_window = max(1, sample.context_window)
            cached_fraction = sample.cached_input_tokens / max(1, sample.input_tokens)
            uncached_input = max(0, sample.input_tokens - sample.cached_input_tokens)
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
                math.log1p(sample.cached_input_tokens),
                cached_fraction,
                math.log1p(uncached_input),
                uncached_input / max(1, sample.input_tokens),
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
                min(
                    4.0,
                    history.last_reasoning_tokens
                    / max(1.0, history.recent_mean_reasoning_tokens),
                ),
            ]
            if self.include_visible_output:
                numeric.extend(
                    [
                        math.log1p(sample.visible_output_tokens),
                        sample.visible_output_tokens / max(1, sample.input_tokens),
                        sample.visible_output_tokens
                        / max(
                            1.0,
                            sample.visible_output_tokens
                            + history.recent_mean_reasoning_tokens,
                        ),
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

    def fit(
        self, samples: Sequence[HiddenTokenSample]
    ) -> "CausalAdaptiveQuantileEstimator":
        if not samples:
            raise ValueError("cannot fit on an empty sample")
        try:
            import numpy as np
            from sklearn.ensemble import HistGradientBoostingRegressor
        except ImportError as exc:  # pragma: no cover - optional experiment deps
            raise RuntimeError(
                "NumPy and scikit-learn are required for PALACE-lite training"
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

    def predict(
        self, samples: Sequence[HiddenTokenSample]
    ) -> tuple[list[float], list[float]]:
        if self._p50 is None or self._p90 is None:
            raise RuntimeError("fit must be called before predict")
        try:
            import numpy as np
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("NumPy is required for PALACE-lite prediction") from exc
        features = self._features(samples)
        p50 = np.maximum(0.0, np.expm1(self._p50.predict(features)))
        p90 = np.maximum(p50, np.maximum(0.0, np.expm1(self._p90.predict(features))))
        return p50.tolist(), p90.tolist()
