"""Opt-in HTTP request-boundary token observation for OpenAI Responses.

The relay borrows TokenTap's useful observation point—the fully assembled API
request—but deliberately does not archive request bodies.  It forwards bytes
unchanged, emits only numeric input estimates, and surfaces raw tool-argument
SSE deltas so the live reducer can avoid an item-snapshot approximation.
"""

from __future__ import annotations

import http.client
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping
from urllib.parse import SplitResult, urlsplit

from .proxy_usage import TokenCounter, default_token_counter


_HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)
_REQUEST_CONTEXT_REFERENCE_KEYS = frozenset(
    {"conversation", "previous_response_id", "prompt"}
)
_HEALTH_PATH = "/.codexscope-request-token-tap-health"


@dataclass(frozen=True, slots=True)
class RequestInputEstimate:
    """Privacy-safe result of tokenizing one model-visible request prefix."""

    input_tokens: int
    model: str
    source: str
    tokenizer_source: str
    component_tokens: dict[str, int]
    context_complete: bool


def _compact_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _sanitize_non_text_content(value: object) -> tuple[object, bool]:
    """Remove binary/image payloads whose provider token cost is unavailable."""

    if isinstance(value, list):
        result: list[object] = []
        incomplete = False
        for item in value:
            sanitized, item_incomplete = _sanitize_non_text_content(item)
            result.append(sanitized)
            incomplete = incomplete or item_incomplete
        return result, incomplete
    if not isinstance(value, Mapping):
        return value, False

    result: dict[str, object] = {}
    incomplete = False
    content_type = value.get("type")
    omitted_keys: frozenset[str] = frozenset()
    if content_type in {"input_image", "image_url"}:
        omitted_keys = frozenset({"image_url", "file_id"})
    elif content_type in {"input_file", "file"}:
        omitted_keys = frozenset({"file_data", "file_id", "file_url"})
    elif content_type in {"input_audio", "audio"}:
        omitted_keys = frozenset({"input_audio", "audio", "data"})
    for raw_key, item in value.items():
        key = str(raw_key)
        if key in omitted_keys:
            # Retain the request shape but do not pretend that a textual
            # placeholder represents provider-side image/file/audio tokens.
            result[key] = ""
            incomplete = True
            continue
        sanitized, item_incomplete = _sanitize_non_text_content(item)
        result[key] = sanitized
        incomplete = incomplete or item_incomplete
    return result, incomplete


def estimate_openai_request_input(
    body: object,
    *,
    model_hint: str | None = None,
    token_counter: TokenCounter | None = None,
    token_counter_source: str | None = None,
) -> RequestInputEstimate | None:
    """Tokenize the complete model-visible portion of a Responses/chat request.

    Provider usage remains authoritative.  Local JSON tokenization cannot know
    provider-only message framing, retrieved ``previous_response_id`` context,
    or image/audio tokenization, so those cases are explicitly marked as
    incomplete and remain eligible for estimate-to-official calibration.
    """

    if not isinstance(body, Mapping):
        return None
    raw_model = body.get("model")
    model = (
        raw_model.strip()
        if isinstance(raw_model, str) and raw_model.strip()
        else (model_hint or "unknown-model")
    )
    counter = token_counter
    source = token_counter_source
    if counter is None:
        counter, source = default_token_counter(model)
    if source is None:
        source = "custom-tokenizer-est"

    selected: dict[str, object] = {}
    # Responses API fields that are directly model-visible.
    for key in ("instructions", "input", "tools", "prompt"):
        if key in body and body[key] not in (None, "", [], {}):
            selected[key] = body[key]
    # Chat Completions compatibility, useful for custom Codex providers.
    if "messages" in body and body["messages"] not in (None, [], {}):
        selected["messages"] = body["messages"]
    if "functions" in body and body["functions"] not in (None, [], {}):
        selected["functions"] = body["functions"]

    text_controls = body.get("text")
    if isinstance(text_controls, Mapping) and text_controls.get("format") is not None:
        selected["output_format"] = text_controls["format"]
    if body.get("response_format") is not None:
        selected["output_format"] = body["response_format"]
    if not selected:
        return None

    sanitized, non_text_incomplete = _sanitize_non_text_content(selected)
    try:
        serialized = _compact_json(sanitized)
    except (TypeError, ValueError):
        return None
    total = int(counter(serialized))
    if total < 0:
        return None

    component_tokens: dict[str, int] = {}
    assert isinstance(sanitized, Mapping)
    for key, value in sanitized.items():
        component_text = value if isinstance(value, str) else _compact_json(value)
        count = int(counter(component_text))
        if count >= 0:
            component_tokens[str(key)] = count

    has_remote_context = any(
        body.get(key) not in (None, "", [], {})
        for key in _REQUEST_CONTEXT_REFERENCE_KEYS
    )
    return RequestInputEstimate(
        input_tokens=total,
        model=model,
        source=f"request-body/{source}",
        tokenizer_source=source,
        component_tokens=component_tokens,
        context_complete=not (non_text_incomplete or has_remote_context),
    )


class SseDecoder:
    """Incrementally decode SSE records without retaining the full response."""

    def __init__(
        self,
        callback: Callable[[str, Mapping[str, Any]], None],
        *,
        max_buffer_bytes: int = 8 * 1024 * 1024,
    ) -> None:
        self.callback = callback
        self.max_buffer_bytes = max_buffer_bytes
        self._buffer = bytearray()

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        self._buffer.extend(chunk)
        if len(self._buffer) > self.max_buffer_bytes:
            self._buffer.clear()
            return
        while True:
            lf_index = self._buffer.find(b"\n\n")
            crlf_index = self._buffer.find(b"\r\n\r\n")
            candidates = [index for index in (lf_index, crlf_index) if index >= 0]
            if not candidates:
                return
            index = min(candidates)
            separator_length = 4 if index == crlf_index else 2
            record = bytes(self._buffer[:index])
            del self._buffer[: index + separator_length]
            self._consume_record(record)

    def _consume_record(self, record: bytes) -> None:
        event_name: str | None = None
        data_lines: list[bytes] = []
        for raw_line in record.splitlines():
            line = raw_line.rstrip(b"\r")
            if line.startswith(b"event:"):
                event_name = line[6:].strip().decode("utf-8", errors="replace")
            elif line.startswith(b"data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            return
        raw_data = b"\n".join(data_lines)
        if raw_data.strip() == b"[DONE]":
            return
        try:
            data = json.loads(raw_data)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        if not isinstance(data, Mapping):
            return
        event_type = event_name or data.get("type")
        if isinstance(event_type, str):
            self.callback(event_type, data)


class _TapHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        upstream: SplitResult,
        on_input_estimate: Callable[[RequestInputEstimate], None] | None,
        on_sse_event: Callable[[str, Mapping[str, Any]], None] | None,
        timeout_s: float,
    ) -> None:
        self.upstream = upstream
        self.on_input_estimate = on_input_estimate
        self.on_sse_event = on_sse_event
        self.timeout_s = timeout_s
        self.stats_lock = threading.Lock()
        self.request_count = 0
        self.observed_request_count = 0
        self.sse_event_count = 0
        self.error_count = 0
        super().__init__(address, _TapRequestHandler)

    def note(self, field: str) -> None:
        with self.stats_lock:
            setattr(self, field, int(getattr(self, field)) + 1)


class _TapRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "CodexScopeRequestTap/1"

    def log_message(self, _format: str, *_args: object) -> None:
        # Never print URLs or headers from authenticated model traffic.
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == _HEALTH_PATH:
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return
        self._relay()

    def do_HEAD(self) -> None:  # noqa: N802
        self._relay()

    def do_POST(self) -> None:  # noqa: N802
        self._relay()

    def do_PUT(self) -> None:  # noqa: N802
        self._relay()

    def do_PATCH(self) -> None:  # noqa: N802
        self._relay()

    def do_DELETE(self) -> None:  # noqa: N802
        self._relay()

    @property
    def tap_server(self) -> _TapHTTPServer:
        assert isinstance(self.server, _TapHTTPServer)
        return self.server

    def _read_body(self) -> bytes:
        transfer_encoding = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" not in transfer_encoding:
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                return b""
            length = int(raw_length)
            if length < 0:
                raise ValueError("negative content length")
            return self.rfile.read(length)

        chunks: list[bytes] = []
        while True:
            size_line = self.rfile.readline(128)
            if not size_line:
                raise ValueError("incomplete chunked request")
            size = int(size_line.split(b";", 1)[0].strip(), 16)
            if size == 0:
                while self.rfile.readline(8_192) not in {b"\r\n", b"\n", b""}:
                    pass
                break
            chunks.append(self.rfile.read(size))
            if self.rfile.read(2) != b"\r\n":
                raise ValueError("invalid chunk delimiter")
        return b"".join(chunks)

    def _observe_request(self, body: bytes, target: str) -> None:
        server = self.tap_server
        if server.on_input_estimate is None or not body:
            return
        endpoint = urlsplit(target).path.rstrip("/")
        if not endpoint.endswith(
            ("/responses", "/responses/compact", "/chat/completions")
        ):
            return
        encoding = self.headers.get("Content-Encoding", "").strip().lower()
        if encoding not in {"", "identity"}:
            return
        try:
            payload = json.loads(body)
            estimate = estimate_openai_request_input(payload)
        except (json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError):
            return
        if estimate is None:
            return
        try:
            server.on_input_estimate(estimate)
        except Exception:
            server.note("error_count")
            return
        server.note("observed_request_count")

    def _upstream_connection(self) -> http.client.HTTPConnection:
        upstream = self.tap_server.upstream
        port = upstream.port
        if upstream.scheme == "https":
            return http.client.HTTPSConnection(
                upstream.hostname,
                port=port,
                timeout=self.tap_server.timeout_s,
            )
        return http.client.HTTPConnection(
            upstream.hostname,
            port=port,
            timeout=self.tap_server.timeout_s,
        )

    def _upstream_target(self) -> str:
        """Return one origin-form target confined to the configured base."""

        parsed = urlsplit(self.path)
        if parsed.scheme or parsed.netloc or parsed.fragment:
            raise ValueError("absolute or fragmented relay target is not allowed")
        path = parsed.path or "/"
        base_path = self.tap_server.upstream.path.rstrip("/")
        if base_path and path != base_path and not path.startswith(f"{base_path}/"):
            raise ValueError("relay target is outside the configured upstream base")
        return f"{path}?{parsed.query}" if parsed.query else path

    def _send_bad_gateway(self, *, response_started: bool) -> None:
        if response_started or self.wfile.closed:
            return
        try:
            headers_buffer = getattr(self, "_headers_buffer", None)
            if isinstance(headers_buffer, list):
                headers_buffer.clear()
            self.send_error(502, "upstream relay failed")
        except (BrokenPipeError, ConnectionError):
            pass

    def _relay(self) -> None:
        server = self.tap_server
        server.note("request_count")
        connection: http.client.HTTPConnection | None = None
        response_started = False
        try:
            target = self._upstream_target()
            body = self._read_body()
            self._observe_request(body, target)
            request_headers = {
                key: value
                for key, value in self.headers.items()
                if key.lower() not in _HOP_BY_HOP_HEADERS
                and key.lower() not in {"host", "content-length", "accept-encoding"}
            }
            # Keep the SSE body observable and avoid changing bytes during
            # forwarding. Request compression is disabled by the monitor.
            request_headers["Accept-Encoding"] = "identity"
            connection = self._upstream_connection()
            connection.request(
                self.command,
                target,
                body=body if body else None,
                headers=request_headers,
            )
            response = connection.getresponse()
            self.send_response(response.status, response.reason)
            for key, value in response.getheaders():
                lower = key.lower()
                if lower in _HOP_BY_HOP_HEADERS:
                    continue
                self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            response_started = True
            self.close_connection = True

            content_type = response.getheader("Content-Type", "").lower()
            decoder = None
            if server.on_sse_event is not None and "text/event-stream" in content_type:

                def observe_sse(
                    event_name: str,
                    data: Mapping[str, Any],
                ) -> None:
                    event_type = data.get("type") or event_name
                    if event_type != "response.function_call_arguments.delta":
                        return
                    try:
                        server.on_sse_event(event_name, data)
                    except Exception:
                        server.note("error_count")
                        return
                    server.note("sse_event_count")

                decoder = SseDecoder(observe_sse)

            if self.command != "HEAD":
                while True:
                    reader = getattr(response, "read1", response.read)
                    chunk = reader(16 * 1024)
                    if not chunk:
                        break
                    if decoder is not None:
                        decoder.feed(chunk)
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except BrokenPipeError:
            server.note("error_count")
        except ConnectionError:
            server.note("error_count")
            self._send_bad_gateway(response_started=response_started)
        except Exception:
            server.note("error_count")
            self._send_bad_gateway(response_started=response_started)
        finally:
            if connection is not None:
                connection.close()


class RequestTokenTap:
    """Loopback relay that exposes only numeric request/output observations."""

    def __init__(
        self,
        upstream_base_url: str,
        *,
        on_input_estimate: Callable[[RequestInputEstimate], None] | None = None,
        on_sse_event: Callable[[str, Mapping[str, Any]], None] | None = None,
        timeout_s: float = 300.0,
    ) -> None:
        upstream = urlsplit(upstream_base_url.strip())
        if (
            upstream.scheme not in {"http", "https"}
            or not upstream.hostname
            or upstream.username is not None
            or upstream.password is not None
            or upstream.query
            or upstream.fragment
        ):
            raise ValueError(
                "request token tap upstream must be an http(s) base URL "
                "without credentials, query, or fragment"
            )
        if timeout_s <= 0:
            raise ValueError("request token tap timeout must be positive")
        self.upstream = upstream
        self.on_input_estimate = on_input_estimate
        self.on_sse_event = on_sse_event
        self.timeout_s = timeout_s
        self._server: _TapHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def local_base_url(self) -> str:
        server = self._server
        if server is None:
            raise RuntimeError("request token tap is not running")
        host, port = server.server_address[:2]
        path = self.upstream.path.rstrip("/")
        return f"http://{host}:{port}{path}"

    def start(self) -> RequestTokenTap:
        if self._server is not None:
            return self
        server = _TapHTTPServer(
            ("127.0.0.1", 0),
            upstream=self.upstream,
            on_input_estimate=self.on_input_estimate,
            on_sse_event=self.on_sse_event,
            timeout_s=self.timeout_s,
        )
        thread = threading.Thread(
            target=server.serve_forever,
            name="codexscope-request-token-tap",
            daemon=True,
        )
        thread.start()
        try:
            # Besides checking readiness, this closes BaseServer's documented
            # shutdown-before-serve_forever race for immediate stop callers.
            host, port = server.server_address[:2]
            connection = http.client.HTTPConnection(host, port, timeout=5)
            try:
                connection.request("GET", _HEALTH_PATH)
                response = connection.getresponse()
                response.read()
                if response.status != 204:
                    raise RuntimeError("request token tap health check failed")
            finally:
                connection.close()
        except BaseException:
            server.server_close()
            thread.join(timeout=5)
            raise
        self._server = server
        self._thread = thread
        return self

    def stats_dict(self) -> dict[str, object]:
        server = self._server
        if server is None:
            return {
                "running": False,
                "request_count": 0,
                "observed_request_count": 0,
                "sse_event_count": 0,
                "error_count": 0,
            }
        with server.stats_lock:
            return {
                "running": True,
                "request_count": server.request_count,
                "observed_request_count": server.observed_request_count,
                "sse_event_count": server.sse_event_count,
                "error_count": server.error_count,
                "upstream_origin": (
                    f"{self.upstream.scheme}://{self.upstream.hostname}"
                    f"{f':{self.upstream.port}' if self.upstream.port else ''}"
                ),
                "upstream_path": self.upstream.path or "/",
            }

    def stop(self) -> dict[str, object]:
        server = self._server
        thread = self._thread
        if server is None:
            return self.stats_dict()
        stats = self.stats_dict()
        server.shutdown()
        server.server_close()
        if thread is not None:
            thread.join(timeout=5)
        self._server = None
        self._thread = None
        stats["running"] = False
        return stats
