"""Test doubles: a fake ``urlopen`` and a local stub of the Apify API. No test talks to Apify."""
from __future__ import annotations

import io
import json
import pathlib
import threading
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

EXAMPLES = pathlib.Path(__file__).resolve().parent.parent / "examples"


def example_rows() -> List[Dict[str, Any]]:
    """The real (scrubbed) rows in examples/output.json."""
    return json.loads((EXAMPLES / "output.json").read_text(encoding="utf-8"))


class _Response(io.BytesIO):
    """What ``urlopen`` returns: a readable context manager."""


class FakeOpener:
    """Stands in for ``urllib.request.urlopen``; replays queued answers and records requests."""

    def __init__(self, *answers: Any):
        self.answers = list(answers)
        self.requests: List[Any] = []
        self.timeouts: List[Optional[float]] = []

    def __call__(self, request: Any, timeout: Optional[float] = None) -> _Response:
        self.requests.append(request)
        self.timeouts.append(timeout)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return _Response(json.dumps(answer).encode("utf-8"))

    # helpers for assertions
    def url(self, index: int = -1) -> urllib.parse.SplitResult:
        return urllib.parse.urlsplit(self.requests[index].full_url)

    def query(self, index: int = -1) -> Dict[str, str]:
        return dict(urllib.parse.parse_qsl(self.url(index).query))

    def body(self, index: int = -1) -> Any:
        data = self.requests[index].data
        return None if data is None else json.loads(data.decode("utf-8"))


def http_error(status: int, error_type: Optional[str] = None, message: str = "boom",
               raw: Optional[bytes] = None) -> urllib.error.HTTPError:
    if raw is None:
        raw = json.dumps({"error": {"type": error_type, "message": message}}).encode("utf-8")
    return urllib.error.HTTPError("https://api.apify.com/v2/x", status, "error", {}, io.BytesIO(raw))


class StubApify:
    """A tiny local HTTP server that answers the Apify API calls the client makes.

    ``routes`` maps "METHOD /path" to (status, body); bodies are JSON-encoded. Every request is
    recorded with its headers, so tests can check what was sent.
    """

    def __init__(self, routes: Dict[str, Tuple[int, Any]]):
        self.routes = routes
        self.seen: List[Dict[str, Any]] = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                stub.seen.append({
                    "method": self.command,
                    "path": parsed.path,
                    "query": dict(urllib.parse.parse_qsl(parsed.query)),
                    "headers": dict(self.headers),
                    "body": json.loads(raw) if raw else None,
                })
                status, body = stub.routes.get(
                    f"{self.command} {parsed.path}",
                    (404, {"error": {"type": "record-not-found", "message": "no stub route"}}),
                )
                payload = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _answer

            def log_message(self, *args: Any) -> None:  # keep test output quiet
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/v2"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "StubApify":
        self.thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
