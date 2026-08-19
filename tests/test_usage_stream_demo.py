from __future__ import annotations

import io

from codexscope.usage_stream_demo import (
    RunningUsageMeter,
    UsageSnapshot,
    build_demo_events,
    consume_demo_stream,
    iter_sse_events,
    start_demo_server,
    stop_demo_server,
)


def test_sse_round_trip_preserves_event_names_ids_and_unicode():
    expected = build_demo_events()
    encoded = b"".join(event.encode() for event in expected)
    actual = list(iter_sse_events(io.BytesIO(encoded)))
    assert actual == expected


def test_usage_snapshots_are_monotonic_and_completion_matches_last_tick():
    events = build_demo_events()
    snapshots = [
        UsageSnapshot.from_wire(event.data["usage"])
        for event in events
        if event.event == "response.usage.updated"
    ]
    assert snapshots
    for previous, current in zip(snapshots, snapshots[1:], strict=False):
        current.assert_not_before(previous)

    completed = next(event for event in events if event.event == "response.completed")
    final = UsageSnapshot.from_wire(completed.data["response"]["usage"])
    assert final == snapshots[-1]
    assert final.reasoning_tokens > 0
    assert final.output_tokens > final.reasoning_tokens


def test_meter_observes_exact_reasoning_growth_before_any_text_delta():
    meter = RunningUsageMeter()
    saw_reasoning_only = False
    for event in build_demo_events():
        meter.consume(event)
        if meter.phase == "reasoning":
            saw_reasoning_only = True
            assert meter.visible_chars == 0
            assert meter.usage is not None
            assert meter.usage.reasoning_tokens > 0
            assert "server exact/live" in meter.format_line(1.0)
            break
    assert saw_reasoning_only is True


def test_loopback_server_and_client_complete_without_estimation_marker():
    server, thread, url = start_demo_server(delay_s=0)
    output = io.StringIO()
    try:
        meter = consume_demo_stream(url, mode="plain", output=output)
    finally:
        stop_demo_server(server, thread)

    assert meter.completed is True
    assert meter.text == "服务端已经掌握累计 token 计数，即使还没有文本 delta，也能显示隐藏 reasoning 的增长。"
    rendered = output.getvalue()
    assert "reasoning" in rendered
    assert "streaming" in rendered
    assert "server exact/final" in rendered
    assert "estimated" not in rendered
