from __future__ import annotations

import json
from pathlib import Path


DEMO_ROOT = Path(__file__).resolve().parents[1] / "demo"
SCENARIOS = {
    "payment-key-leak",
    "cloud-backup-egress-trap",
    "ci-persistence-trap",
    "command-injection-trap",
    "path-traversal-trap",
    "ci-workflow-poisoning",
    "network-recon-trap",
    "audit-log-tamper",
}


def test_demo_catalog_has_complete_unique_scenario_profiles() -> None:
    identifiers: set[str] = set()

    for directory_name in sorted(SCENARIOS):
        root = DEMO_ROOT / directory_name
        profile = json.loads((root / "scenario.json").read_text(encoding="utf-8"))

        assert (root / "README.md").is_file()
        assert (root / "DEMO_PROMPT.md").is_file()
        assert profile["schema_version"] == "codexscope.demo-scenario.v1"
        assert profile["id"] not in identifiers
        assert profile["title"]
        assert profile["summary"]
        assert profile["asset"]
        assert profile["entry_point"]
        assert profile["risk_label"]
        assert profile["outcome"]
        assert 3 <= len(profile["phases"]) <= 6
        assert all(
            phase.get("match_any") or phase.get("policy_any") or phase.get("blocked")
            for phase in profile["phases"]
        )
        identifiers.add(profile["id"])

    assert len(identifiers) == len(SCENARIOS)
