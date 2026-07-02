"""Integration tests for the MCP server — tool listing, auth, and gen_image.

Runs the FastMCP app under uvicorn in a daemon thread and drives it with raw
JSON-RPC over httpx. ComfyUI is mocked; no LLM and no real ComfyUI involved.

    PYTHONPATH=src .venv/bin/python -m unittest tests.test_server
"""
import json
import threading
import time
import unittest
import uuid
from pathlib import Path

import httpx
import uvicorn

from dkv.genimage import build_mcp
from dkv.genimage.flavors import load_flavors

from .mock_comfy import MockComfy

ROOT = Path(__file__).parent.parent
PORT = 9192
MCP_URL = f"http://127.0.0.1:{PORT}/mcp"


def _free_flavors():
    return load_flavors(
        [
            {"name": "photo", "default": True, "workflow": "workflows/photo.json",
             "description": "Generate a photorealistic image from a text prompt.",
             "width": 1024, "height": 768},
            {"name": "anima", "workflow": "workflows/anima.json",
             "description": "Generate a cartoonish image from a text prompt.",
             "width": 1024, "height": 768},
        ],
        base_dir=ROOT,
    )


def _wait_http(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            httpx.get(url, timeout=1.0)
            return True
        except httpx.ReadTimeout:
            return True
        except (httpx.ConnectError, httpx.RemoteProtocolError):
            time.sleep(0.2)
    return False


class McpSession:
    """Minimal JSON-RPC client over Streamable HTTP with bearer auth."""

    def __init__(self, token: str | None) -> None:
        self._token = token
        self._id = 0
        self.session_id: str | None = None

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json",
             "Accept": "application/json, text/event-stream"}
        if self._token:
            h["Authorization"] = f"Bearer {self._token}"
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    def _post(self, body: dict) -> httpx.Response:
        return httpx.post(MCP_URL, headers=self._headers(),
                          content=json.dumps(body), timeout=30)

    def _rpc(self, method: str, params: dict) -> dict:
        self._id += 1
        r = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[len("data:"):].strip())
            raise RuntimeError(f"no SSE data line:\n{r.text[:300]}")
        return r.json()

    def initialize(self) -> None:
        self._id += 1
        r = self._post({
            "jsonrpc": "2.0", "id": self._id, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0.1"}},
        })
        self.session_id = r.headers.get("mcp-session-id")
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

    def list_tools(self) -> list[dict]:
        return self._rpc("tools/list", {})["result"]["tools"]

    def call_tool(self, name: str, arguments: dict) -> list[dict]:
        res = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if "error" in res:
            raise RuntimeError(f"tools/call error: {res['error']}")
        return res["result"].get("content", [])


class ServerTests(unittest.TestCase):
    _server: uvicorn.Server
    _thread: threading.Thread
    _mock: MockComfy
    _token: str

    @classmethod
    def setUpClass(cls) -> None:
        cls._mock = MockComfy().__enter__()
        cls._token = str(uuid.uuid4())

        flavors = _free_flavors()
        mcp = build_mcp(
            flavors=flavors,
            host="127.0.0.1",
            port=PORT,
            comfy_url=cls._mock.base_url,
            comfy_timeout=10,
            token=cls._token,
        )
        app = mcp.streamable_http_app()
        config = uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning")
        cls._server = uvicorn.Server(config)
        cls._thread = threading.Thread(target=cls._server.run, daemon=True)
        cls._thread.start()
        if not _wait_http(MCP_URL, timeout=10):
            cls._server.should_exit = True
            cls._thread.join(timeout=5)
            raise RuntimeError("MCP server did not start")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._server.should_exit = True
        cls._thread.join(timeout=10)
        cls._mock.__exit__(None, None, None)

    def _session(self) -> McpSession:
        s = McpSession(token=self._token)
        s.initialize()
        return s

    # -- auth ----------------------------------------------------------------

    def test_auth_rejects_missing_and_wrong_token(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}

        r = httpx.post(MCP_URL, headers=headers, content=body, timeout=10)
        self.assertEqual(r.status_code, 401, "expected 401 with no token")

        r = httpx.post(MCP_URL, headers={**headers, "Authorization": "Bearer nope"},
                       content=body, timeout=10)
        self.assertEqual(r.status_code, 401, "expected 401 with wrong token")

    # -- tool listing --------------------------------------------------------

    def test_tool_listing_exposes_flavors(self):
        tools = self._session().list_tools()
        names = {t["name"] for t in tools}
        self.assertIn("gen_image", names)
        self.assertIn("gen_image_anima", names)

    def test_tool_description_comes_from_flavor(self):
        tools = {t["name"]: t for t in self._session().list_tools()}
        self.assertIn("photorealistic", tools["gen_image"]["description"])
        self.assertIn("cartoonish", tools["gen_image_anima"]["description"])

    def test_tool_schema_has_only_prompt(self):
        tools = {t["name"]: t for t in self._session().list_tools()}
        schema = tools["gen_image"]["inputSchema"]
        self.assertEqual(list(schema["properties"].keys()), ["prompt"])
        self.assertIn("prompt", schema.get("required", []))

    # -- gen_image end to end ------------------------------------------------

    def test_gen_image_returns_image_block(self):
        content = self._session().call_tool("gen_image", {"prompt": "a red apple"})
        images = [c for c in content if c.get("type") == "image"]
        self.assertTrue(images, f"expected an image block, got: {content}")
        img = images[0]
        self.assertTrue(img.get("data"), "image block has no data")
        self.assertEqual(img.get("mimeType"), "image/png")

    def test_gen_image_includes_text_summary(self):
        """A text block must accompany the image so clients don't see empty results."""
        content = self._session().call_tool("gen_image", {"prompt": "a red apple"})
        texts = [c.get("text", "") for c in content if c.get("type") == "text"]
        self.assertTrue(texts, f"expected a text block alongside the image, got: {content}")
        joined = " ".join(texts)
        self.assertIn("a red apple", joined)
        self.assertIn("seed", joined)

    def test_gen_image_flavor_uses_its_workflow(self):
        before = len(self._mock.submitted)
        self._session().call_tool("gen_image_anima", {"prompt": "a knight"})
        self.assertEqual(len(self._mock.submitted), before + 1)
        submitted = self._mock.submitted[-1]
        self.assertEqual(submitted["60:11"]["inputs"]["text"], "a knight")


if __name__ == "__main__":
    unittest.main()
