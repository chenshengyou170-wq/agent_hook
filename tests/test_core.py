import pytest

from codexscope.align import Token, align_tokens
from codexscope.cli import _parser
from codexscope.diffmap import changed_lines_from_unified_diff
from codexscope.storage import (
    append_jsonl_locked,
    atomic_json_dump,
    iter_jsonl,
    json_load,
    write_jsonl,
)


def test_changed_lines():
    diff = """@@ -2,3 +2,3 @@
 keep
-old
+new
 keep
"""
    result = changed_lines_from_unified_diff(diff)
    assert result.old_lines == (3,)
    assert result.new_lines == (3,)


def test_first_divergence():
    a = [Token("READ:a", "1", 1, "", {}), Token("TEST:x", "2", 2, "", {"outcome": "failed"})]
    b = [Token("READ:a", "3", 1, "", {}), Token("TEST:x", "4", 2, "", {"outcome": "passed"})]
    result = align_tokens(a, b)
    assert result["first_divergence"]["attribute_difference"] is True


@pytest.mark.parametrize("value", ("0", "10000001", "not-a-number"))
def test_cli_rejects_invalid_function_call_limits(value: str):
    parser = _parser()
    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "run",
                "--repo",
                "/repo",
                "--prompt",
                "run test",
                "--out",
                "/trace",
                "--function-max-calls",
                value,
            ]
        )


def test_cli_accepts_function_call_limit_boundaries():
    parser = _parser()
    for value in ("1", "10000000"):
        args = parser.parse_args(
            [
                "run",
                "--repo",
                "/repo",
                "--prompt",
                "run test",
                "--out",
                "/trace",
                "--function-max-calls",
                value,
            ]
        )
        assert args.function_max_calls == int(value)


def test_json_outputs_preserve_surrogate_escaped_linux_names(tmp_path):
    unusual_name = "bad-\udcff.txt"

    document = tmp_path / "document.json"
    atomic_json_dump(document, {"path": unusual_name})
    assert json_load(document)["path"] == unusual_name
    document.read_bytes().decode("utf-8")

    rows = tmp_path / "rows.jsonl"
    write_jsonl(rows, [{"path": unusual_name}])
    append_jsonl_locked(rows, {"path": unusual_name})
    assert [row["path"] for row in iter_jsonl(rows)] == [
        unusual_name,
        unusual_name,
    ]
    rows.read_bytes().decode("utf-8")
