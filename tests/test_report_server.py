from __future__ import annotations

import http.client
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

import codexscope.cli as cli
import codexscope.report_server as report_server
from codexscope.report_server import ReportServerError, create_report_server


@contextmanager
def _running_server(run_dir: Path) -> Iterator[tuple[str, int]]:
    server = create_report_server(run_dir, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield str(host), int(port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(
    endpoint: tuple[str, int], method: str, path: str
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(*endpoint, timeout=2)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def test_server_exposes_only_the_self_contained_timeline(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    (run_dir / "raw").mkdir(parents=True)
    report = b"<!doctype html><title>CodexScope</title>"
    (run_dir / "timeline.html").write_bytes(report)
    (run_dir / "events.jsonl").write_text('{"secret": true}\n', encoding="utf-8")
    (run_dir / "raw" / "hooks.jsonl").write_text(
        '{"sensitive": true}\n', encoding="utf-8"
    )

    with _running_server(run_dir) as endpoint:
        status, headers, body = _request(endpoint, "GET", "/")
        assert status == 302
        assert headers["Location"] == "/timeline.html"
        assert body == b""

        status, headers, body = _request(
            endpoint, "GET", "/timeline.html?view=hooks"
        )
        assert status == 200
        assert headers["Content-Type"] == "text/html; charset=utf-8"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["Content-Security-Policy"].startswith("default-src 'none'")
        assert body == report

        status, headers, body = _request(endpoint, "HEAD", "/timeline.html")
        assert status == 200
        assert int(headers["Content-Length"]) == len(report)
        assert body == b""

        for private_path in (
            "/events.jsonl",
            "/raw/",
            "/raw/hooks.jsonl",
            "/../timeline.html",
            "/%2e%2e/timeline.html",
            "/raw/../timeline.html",
        ):
            status, _, _ = _request(endpoint, "GET", private_path)
            assert status == 404, private_path


def test_server_refuses_missing_or_escaping_report(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    with pytest.raises(ReportServerError, match="timeline.html"):
        create_report_server(run_dir, port=0)

    outside = tmp_path / "outside.html"
    outside.write_text("outside", encoding="utf-8")
    (run_dir / "timeline.html").symlink_to(outside)
    with pytest.raises(ReportServerError, match="outside"):
        create_report_server(run_dir, port=0)


def test_serve_cli_defaults_and_dispatch(monkeypatch, tmp_path: Path) -> None:
    args = cli._parser().parse_args(["serve", "--run-dir", str(tmp_path)])
    assert args.host == "127.0.0.1"
    assert args.port == 8000

    calls: list[tuple[Path, str, int]] = []
    monkeypatch.setattr(
        report_server,
        "serve_report",
        lambda run_dir, *, host, port: calls.append((run_dir, host, port)),
    )
    assert (
        cli.main(
            [
                "serve",
                "--run-dir",
                str(tmp_path),
                "--host",
                "0.0.0.0",
                "--port",
                "8123",
            ]
        )
        == 0
    )
    assert calls == [(tmp_path, "0.0.0.0", 8123)]


@pytest.mark.parametrize("port", ("0", "65536", "invalid"))
def test_serve_cli_rejects_invalid_ports(port: str) -> None:
    with pytest.raises(SystemExit):
        cli._parser().parse_args(["serve", "--run-dir", "/run", "--port", port])


def test_serve_report_prints_intranet_hint_and_closes_on_interrupt(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    class FakeServer:
        server_address = ("0.0.0.0", 8123)

        def __init__(self) -> None:
            self.closed = False

        def serve_forever(self) -> None:
            raise KeyboardInterrupt

        def server_close(self) -> None:
            self.closed = True

    server = FakeServer()
    monkeypatch.setattr(report_server, "create_report_server", lambda *_a, **_kw: server)

    report_server.serve_report(tmp_path, host="0.0.0.0", port=8123)

    output = capsys.readouterr().out
    assert "http://127.0.0.1:8123/timeline.html" in output
    assert "LAN IP" in output
    assert "Ctrl-C" in output
    assert server.closed is True
