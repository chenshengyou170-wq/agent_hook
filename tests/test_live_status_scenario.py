from __future__ import annotations

import json
from pathlib import Path

from codexscope.live_status_scenario import (
    PRIVATE_SENTINELS,
    formal_scenario_steps,
    main,
    run_formal_scenario,
)


def test_formal_scenario_shape_is_stable() -> None:
    steps = formal_scenario_steps()
    checkpoints = [step.checkpoint for step in steps if step.checkpoint]
    assert len(checkpoints) == 16
    assert len(checkpoints) == len(set(checkpoints))
    assert checkpoints[0] == "request_started"
    assert checkpoints[-1] == "all_complete"


def test_fast_formal_scenario_passes_all_acceptance_checks(tmp_path: Path) -> None:
    observed: list[str] = []
    report = run_formal_scenario(
        tmp_path,
        delay_scale=0,
        checkpoint_callback=lambda name, _payload: observed.append(name),
    )

    assert report["status"] == "passed"
    assert report["checkpoint_count"] == 16
    assert report["assertion_count"] == 62
    assert len(observed) == 16
    assert (tmp_path / "formal_scenario_result.json").is_file()

    final = json.loads((tmp_path / "live_status.json").read_text(encoding="utf-8"))
    assert final["activity"] == "idle"
    assert final["token_usage"]["total"]["total_tokens"] == 56_970
    assert final["inflight_token_estimate"]["reconciliation_count"] == 4
    serialized = json.dumps(final, ensure_ascii=False)
    assert all(sentinel not in serialized for sentinel in PRIVATE_SENTINELS)


def test_formal_scenario_cli_writes_report(tmp_path: Path) -> None:
    assert main(["--delay-scale", "0", "--out", str(tmp_path)]) == 0
    report = json.loads(
        (tmp_path / "formal_scenario_result.json").read_text(encoding="utf-8")
    )
    assert report["status"] == "passed"
