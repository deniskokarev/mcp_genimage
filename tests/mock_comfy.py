"""In-process mock ComfyUI server for tests.

Implements just enough of the REST API that comfy.render exercises:
  POST /prompt          → {"prompt_id": ...}, records the submitted workflow
  GET  /history/{id}    → outputs referencing a single PNG
  GET  /view            → the PNG bytes

Records every submitted workflow in ``.submitted`` so tests can assert on
placeholder substitution.
"""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from PIL import Image as PilImage


def _make_png() -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", (8, 8), (10, 120, 220)).save(buf, format="PNG")
    return buf.getvalue()


class MockComfy:
    """Threaded mock ComfyUI. Use as a context manager; ``base_url`` is the root."""

    def __init__(self) -> None:
        self.png = _make_png()
        self.submitted: list[dict] = []
        self._counter = 0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self) -> "MockComfy":
        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):  # silence
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if urlparse(self.path).path != "/prompt":
                    self._send(404, b"not found", "text/plain")
                    return
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                mock.submitted.append(payload.get("prompt", {}))
                mock._counter += 1
                pid = f"prompt-{mock._counter}"
                self._send(200, json.dumps({"prompt_id": pid}).encode(), "application/json")

            def do_GET(self):
                path = urlparse(self.path).path
                if path.startswith("/history/"):
                    pid = path.rsplit("/", 1)[-1]
                    body = {pid: {"outputs": {"46": {"images": [
                        {"filename": "out.png", "subfolder": "", "type": "output"},
                    ]}}}}
                    self._send(200, json.dumps(body).encode(), "application/json")
                elif path == "/view":
                    self._send(200, mock.png, "image/png")
                else:
                    self._send(404, b"not found", "text/plain")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
