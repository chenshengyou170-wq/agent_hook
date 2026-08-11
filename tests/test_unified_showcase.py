from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BUILDER = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "unified_showcase"
    / "build_showcase.py"
)
TRACE_DATA_PATTERN = re.compile(
    r'<script\s+id="trace-data"\s+type="application/json">(.*?)</script>',
    flags=re.DOTALL,
)


def _load_embedded_report(path: Path) -> tuple[str, dict[str, Any]]:
    html = path.read_text(encoding="utf-8")
    match = TRACE_DATA_PATTERN.search(html)
    assert match is not None, "timeline.html must embed the unified report DTO"
    report = json.loads(match.group(1))
    assert isinstance(report, dict)
    return html, report


def test_unified_showcase_builds_all_views_without_cross_dataset_edges(
    tmp_path: Path,
) -> None:
    output_dir = tmp_path / "unified-showcase-run"
    completed = subprocess.run(
        [sys.executable, str(BUILDER), "--out", str(output_dir)],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    timeline = output_dir / "timeline.html"
    assert timeline.is_file()
    assert Path(completed.stdout.strip()).resolve() == timeline.resolve()

    html, report = _load_embedded_report(timeline)
    reports = report["reports"]
    for aspect in ("actions", "hooks", "runtime", "os"):
        assert reports[aspect]["total"] > 0, f"{aspect} view unexpectedly empty"

    assert report["showcase"]["combined"] is True
    assert report["showcase"]["cross_component_correlation"] is False
    assert "MULTI-DATASET SHOWCASE" in report["showcase"]["warning"]

    expected_datasets = {
        "events": "hook-demo",
        "hooks": "hook-demo",
        "runtime_calls": "runtime-complex-demo",
        "os_syscalls": "os-audit-demo",
    }
    for detail_name, source_dataset in expected_datasets.items():
        rows = report[detail_name]
        assert rows, f"{detail_name} has no display rows"
        assert {row["source_dataset"] for row in rows} == {source_dataset}
        assert all(
            row["event_id"].startswith(f"{source_dataset}::") for row in rows
        )

    runtime_calls = report["runtime_calls"]
    assert max(row["depth"] for row in runtime_calls) > 0
    assert reports["runtime"]["max_depth"] > 0
    assert reports["graph"]["edge_types"]["CALLS"] > 0

    os_report = reports["os"]
    assert {"file", "process", "network"} <= set(os_report["categories"])
    assert os_report["processes"]
    assert os_report["network"] > 0
    assert os_report["endpoints"]

    graph = json.loads(
        (output_dir / "provenance_graph.json").read_text(encoding="utf-8")
    )
    assert graph["summary"]["cross_component_edges"] == 0
    assert any(edge["type"] == "CALLS" for edge in graph["edges"])

    node_datasets = {
        str(node["id"]): str(node["source_dataset"]) for node in graph["nodes"]
    }
    assert len(node_datasets) == len(graph["nodes"])
    for node_id, source_dataset in node_datasets.items():
        assert node_id.startswith(f"{source_dataset}::")
    for edge in graph["edges"]:
        source_dataset = str(edge["source_dataset"])
        assert node_datasets[str(edge["source"])] == source_dataset
        assert node_datasets[str(edge["target"])] == source_dataset

    assert 'id="showcase-warning"' in html
    assert "组合数据提示" in html
    assert "多测试组合展示" in html
