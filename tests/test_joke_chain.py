"""Tests for the multi-source joke chain and the MCP handshake negotiation."""

from __future__ import annotations

import types
import unittest

from assistant.sources.base import SourceError
from assistant.sources.reference import JOKEAPI_SUNSET, JokeClient


class _FakeHttp:
    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    async def fetch_json(self, source: str, url: str, **kwargs):
        self.calls.append(url)
        value = self.responses.get(url)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise SourceError("no response for " + url)
        return types.SimpleNamespace(data=value, stale=False)


class TestJokeChain(unittest.IsolatedAsyncioTestCase):
    async def test_icanhazdadjoke_is_first(self) -> None:
        http = _FakeHttp({"https://icanhazdadjoke.com/": {"joke": "dad joke"}})
        joke = await JokeClient(http).random_joke()
        self.assertEqual(joke["source"], "icanhazdadjoke")
        self.assertEqual(joke["setup"], "dad joke")
        self.assertEqual(http.calls[0], "https://icanhazdadjoke.com/")

    async def test_falls_back_to_chucknorris(self) -> None:
        http = _FakeHttp({
            "https://icanhazdadjoke.com/": SourceError("down"),
            "https://api.chucknorris.io/jokes/random": {"value": "chuck joke"},
        })
        joke = await JokeClient(http).random_joke()
        self.assertEqual(joke["source"], "chucknorris")
        self.assertEqual(joke["setup"], "chuck joke")

    async def test_falls_back_to_jokeapi(self) -> None:
        http = _FakeHttp({
            "https://icanhazdadjoke.com/": SourceError("down"),
            "https://api.chucknorris.io/jokes/random": SourceError("down"),
            "https://v2.jokeapi.dev/joke/Any": {
                "jokes": [{"type": "twopart", "setup": "why", "delivery": "because", "category": "Pun"}]
            },
        })
        joke = await JokeClient(http).random_joke()
        self.assertEqual(joke["source"], "jokeapi")
        self.assertEqual(joke["punchline"], "because")

    async def test_jokeapi_skipped_after_sunset(self) -> None:
        http = _FakeHttp({"https://v2.jokeapi.dev/joke/Any": {"jokes": [{"joke": "never"}]}})
        client = JokeClient(http, include_jokeapi=False)
        with self.assertRaises(SourceError):
            await client.random_joke()
        self.assertNotIn("https://v2.jokeapi.dev/joke/Any", http.calls)

    def test_sunset_date_is_in_the_future(self) -> None:
        import datetime as dt

        self.assertGreater(JOKEAPI_SUNSET, dt.date(2027, 1, 1))


class TestMcpHandshake(unittest.IsolatedAsyncioTestCase):
    async def test_protocol_version_is_echoed(self) -> None:
        from assistant.mcp import handle_jsonrpc

        out = await handle_jsonrpc(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            sources=None,
        )
        self.assertEqual(out["result"]["protocolVersion"], "2024-11-05")
        self.assertIn("instructions", out["result"])

    async def test_resources_and_prompts_list(self) -> None:
        from assistant.mcp import handle_jsonrpc

        res = await handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "resources/list"}, sources=None)
        prompts = await handle_jsonrpc({"jsonrpc": "2.0", "id": 3, "method": "prompts/list"}, sources=None)
        self.assertEqual(res["result"], {"resources": []})
        self.assertEqual(prompts["result"], {"prompts": []})


if __name__ == "__main__":
    unittest.main()
