"""Tests for the MCP-compatible JSON-RPC endpoint (/mcp)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from assistant.config import Config
from assistant.mcp import MCP_PROTOCOL_VERSION, tool_catalogue
from assistant.server import AssistantApp

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestMcpCatalogue(unittest.TestCase):
    def test_catalogue_has_schemas(self) -> None:
        tools = tool_catalogue()
        names = [t["name"] for t in tools]
        for expected in ("maths", "text_tool", "search", "news", "joke", "weather", "time"):
            self.assertIn(expected, names)
        for tool in tools:
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertTrue(tool["description"])


class TestMcpEndpoint(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config(
            host="127.0.0.1",
            port=8080,
            data_dir=Path(self._tmp.name),
            web_dir=REPO_ROOT / "web",
        )
        self._assistant_app = AssistantApp(cfg)
        return self._assistant_app.web_app

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def _rpc(self, payload):
        resp = await self.client.post("/mcp", json=payload)
        return resp

    async def test_initialize_handshake(self) -> None:
        resp = await self._rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["result"]["protocolVersion"], MCP_PROTOCOL_VERSION)
        self.assertIn("tools", data["result"]["capabilities"])
        self.assertEqual(data["result"]["serverInfo"]["name"], "non-nn-assistant")

    async def test_tools_list(self) -> None:
        resp = await self._rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        data = await resp.json()
        names = [t["name"] for t in data["result"]["tools"]]
        self.assertIn("maths", names)
        self.assertIn("search", names)

    async def test_tools_call_maths(self) -> None:
        resp = await self._rpc(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "maths", "arguments": {"expression": "12 times 4"}},
            }
        )
        data = await resp.json()
        self.assertFalse(data["result"]["isError"])
        self.assertIn("48", data["result"]["content"][0]["text"])

    async def test_tools_call_text_tool(self) -> None:
        resp = await self._rpc(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "text_tool", "arguments": {"text": "how many words in the cat sat on the mat"}},
            }
        )
        data = await resp.json()
        self.assertFalse(data["result"]["isError"])
        self.assertIn("6", data["result"]["content"][0]["text"])

    async def test_tools_call_time(self) -> None:
        resp = await self._rpc(
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "time", "arguments": {}}}
        )
        data = await resp.json()
        self.assertIn("date", data["result"]["content"][0]["text"])

    async def test_unknown_method_returns_error(self) -> None:
        resp = await self._rpc({"jsonrpc": "2.0", "id": 6, "method": "does/not/exist"})
        data = await resp.json()
        self.assertEqual(data["error"]["code"], -32601)

    async def test_unknown_tool_is_an_error_result(self) -> None:
        resp = await self._rpc(
            {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "nope", "arguments": {}}}
        )
        data = await resp.json()
        self.assertTrue(data["result"]["isError"])

    async def test_notification_gets_204(self) -> None:
        resp = await self._rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(resp.status, 204)

    async def test_get_is_405(self) -> None:
        resp = await self.client.get("/mcp")
        self.assertEqual(resp.status, 405)


if __name__ == "__main__":
    unittest.main()
