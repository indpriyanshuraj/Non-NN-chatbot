"""MCP-compatible tool server (JSON-RPC 2.0 over HTTP POST at /mcp).

Implements the subset of the Model Context Protocol that lets any MCP client
(Claude Desktop through mcp-remote, Cursor, the MCP Inspector, ...) call the
assistant's tools locally: initialize, tools/list, tools/call and ping.
No SSE streaming is implemented — every request is answered with one JSON body.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from assistant import __version__
from assistant.sources.keyless import category_names, categories
from assistant.sources.reference import NEWS_FEEDS
from assistant.tools.texttools import parse_text_tool

MCP_PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "non-nn-assistant", "version": __version__}


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def tool_catalogue() -> list[dict[str, Any]]:
    """Every tool exposed over MCP, with a JSON Schema for its arguments."""
    return [
        {
            "name": "maths",
            "description": "Solve arithmetic, percentages, unit conversions, geometry, number theory and date arithmetic with SymPy. Returns the worked result.",
            "inputSchema": _schema(
                {"expression": {"type": "string", "description": "e.g. '15% of 80', '12 km to miles', 'is 17 prime'"}},
                ["expression"],
            ),
        },
        {
            "name": "text_tool",
            "description": "Count words/letters/vowels, check palindrome or anagram, change case, reverse, sort or dedupe lines, hash text (md5/sha1/sha256/sha512) or strip/count emojis.",
            "inputSchema": _schema(
                {"text": {"type": "string", "description": "e.g. 'how many words in the cat sat', 'sha256 of hello'"}},
                ["text"],
            ),
        },
        {
            "name": "define",
            "description": "Dictionary definition of a word from Wiktionary.",
            "inputSchema": _schema({"word": {"type": "string"}}, ["word"]),
        },
        {
            "name": "search",
            "description": "Search Wikipedia and return the top article summaries (the RAG path).",
            "inputSchema": _schema(
                {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 3},
                },
                ["query"],
            ),
        },
        {
            "name": "news",
            "description": "Latest headlines from keyless RSS/Atom feeds (top, world, india, technology, science, sport).",
            "inputSchema": _schema(
                {
                    "topic": {"type": "string", "enum": sorted(NEWS_FEEDS), "default": "top"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                }
            ),
        },
        {
            "name": "joke",
            "description": "Fetch a clean joke from the keyless JokeAPI.",
            "inputSchema": _schema({}),
        },
        {
            "name": "weather",
            "description": "Current weather or forecast for a place from Open-Meteo.",
            "inputSchema": _schema(
                {
                    "place": {"type": "string"},
                    "day_offset": {"type": "integer", "minimum": 0, "maximum": 7, "default": 0},
                },
                ["place"],
            ),
        },
        {
            "name": "time",
            "description": "Current local date and time (server clock).",
            "inputSchema": _schema({}),
        },
        {
            "name": "toolbox",
            "description": (
                "Local toolbox: compress/decompress (gzip, zlib, bz2, lzma), encrypt/decrypt text with a "
                "password (Fernet + PBKDF2-SHA256), random integers/bytes/UUIDs, base64/hex/url codecs, "
                "and file or image metadata."
            ),
            "inputSchema": _schema(
                {
                    "op": {
                        "type": "string",
                        "enum": [
                            "hash",
                            "compress",
                            "decompress",
                            "encrypt",
                            "decrypt",
                            "random_int",
                            "random_bytes",
                            "uuid",
                            "base64_encode",
                            "base64_decode",
                            "hex_encode",
                            "hex_decode",
                            "url_encode",
                            "url_decode",
                            "file_metadata",
                            "image_metadata",
                        ],
                    },
                    "text": {"type": "string"},
                    "algo": {"type": "string", "enum": ["gzip", "zlib", "bz2", "lzma", "md5", "sha1", "sha256", "sha512"]},
                    "password": {"type": "string"},
                    "token": {"type": "string"},
                    "low": {"type": "integer"},
                    "high": {"type": "integer"},
                    "n": {"type": "integer"},
                    "path": {"type": "string"},
                },
                ["op"],
            ),
        },
        {
            "name": "lookup",
            "description": (
                "Keyless API lookup by category, with automatic fallback across providers. "
                "Categories: " + ", ".join(
                    f"{cat} ({', '.join(e.name for e in entries)})" for cat, entries in sorted(categories().items())
                )
            ),
            "inputSchema": _schema(
                {
                    "category": {"type": "string", "enum": category_names()},
                    "query": {"type": "string", "description": "What to search for (may be empty for random facts/quotes)"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
                },
                ["category"],
            ),
        },
    ]


def _text(content: str, *, is_error: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": content}], "isError": is_error}


def _json_content(payload: Any, *, is_error: bool = False) -> dict[str, Any]:
    return _text(json_dumps(payload), is_error=is_error)


def json_dumps(payload: Any) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, indent=2)


async def call_tool(name: str, arguments: dict[str, Any], *, sources: Any) -> dict[str, Any]:
    """Run one tool and return an MCP CallToolResult-shaped dict."""
    if name == "maths":
        expression = str(arguments.get("expression") or "").strip()
        if not expression:
            return _text("expression is required", is_error=True)
        from assistant.tools.maths import solve_maths

        out = solve_maths(expression)
        return _text(out.formatted, is_error=not out.ok)

    if name == "text_tool":
        text = str(arguments.get("text") or "").strip()
        if not text:
            return _text("text is required", is_error=True)
        from assistant.pipeline.execute import _execute_text_tool
        from assistant.types import SemanticFrame

        value, _conf, _src = _execute_text_tool(SemanticFrame(intent="text_tool", target=text))
        if value.get("kind") == "not_found":
            return _text("Could not understand that text command", is_error=True)
        return _json_content(value)

    if name == "search":
        query = str(arguments.get("query") or "").strip()
        limit = int(arguments.get("limit") or 3)
        if not query:
            return _text("query is required", is_error=True)
        results: list[dict[str, Any]] = []
        if sources is not None and sources.wikipedia is not None:
            hits = await sources.wikipedia.search(query, limit=max(1, min(10, limit)))
            for hit in hits[:3]:
                title = hit.get("title") or ""
                page = await sources.wikipedia.extract(title, chars=2500) or await sources.wikipedia.summary(title)
                results.append(
                    {
                        "source": "wikipedia",
                        "title": title,
                        "url": (page or {}).get("url") or hit.get("url") or "",
                        "extract": (page or {}).get("extract") or hit.get("snippet") or "",
                    }
                )
        if not results and sources is not None and getattr(sources, "duckduckgo", None) is not None:
            answer = await sources.duckduckgo.instant_answer(query)
            if answer:
                results.append(
                    {
                        "source": "duckduckgo",
                        "title": answer.get("heading") or query,
                        "url": answer.get("url") or "",
                        "extract": answer.get("abstract") or "",
                        "related": answer.get("related") or [],
                    }
                )
        if not results:
            return _text("No results.", is_error=True)
        return _json_content(results)

    if name == "define":
        word = str(arguments.get("word") or "").strip()
        if not word:
            return _text("word is required", is_error=True)
        if sources is None or sources.wiktionary is None:
            return _text("Wiktionary is not available (offline mode)", is_error=True)
        entry = await sources.wiktionary.define(word)
        if not entry:
            return _text(f"No definition found for {word}", is_error=True)
        return _json_content(entry)

    if name == "news":
        topic = str(arguments.get("topic") or "top")
        limit = int(arguments.get("limit") or 5)
        feed = NEWS_FEEDS.get(topic)
        if feed is None:
            return _text(f"Unknown topic. Use one of: {', '.join(sorted(NEWS_FEEDS))}", is_error=True)
        if sources is None or sources.rss is None:
            return _text("RSS is not available (offline mode)", is_error=True)
        items = await sources.rss.fetch_headlines(feed, limit=max(1, min(10, limit)))
        return _json_content(items)

    if name == "joke":
        if sources is None or sources.joke is None:
            return _text("Joke API is not available (offline mode)", is_error=True)
        joke = await sources.joke.random_joke()
        if not joke:
            return _text("No joke available", is_error=True)
        return _json_content(joke)

    if name == "weather":
        place = str(arguments.get("place") or "").strip()
        if not place:
            return _text("place is required", is_error=True)
        if sources is None or sources.open_meteo is None:
            return _text("Open-Meteo is not available (offline mode)", is_error=True)
        data = await sources.open_meteo.forecast(place, day_offset=int(arguments.get("day_offset") or 0))
        if not data:
            return _text(f"No weather found for {place}", is_error=True)
        return _json_content(data)

    if name == "toolbox":
        from assistant.tools import toolbox as tb

        op = str(arguments.get("op") or "").strip()
        try:
            if op == "hash":
                return _json_content(tb.hash_text(str(arguments.get("algo") or "sha256"), str(arguments.get("text") or "")))
            if op == "compress":
                return _json_content(tb.compress(str(arguments.get("text") or "").encode("utf-8"), str(arguments.get("algo") or "gzip")))
            if op == "decompress":
                return _json_content(tb.decompress(str(arguments.get("text") or ""), str(arguments.get("algo") or "gzip")))
            if op == "encrypt":
                return _json_content(tb.encrypt_text(str(arguments.get("text") or ""), str(arguments.get("password") or "")))
            if op == "decrypt":
                return _json_content(tb.decrypt_text(str(arguments.get("token") or ""), str(arguments.get("password") or "")))
            if op == "random_int":
                return _json_content(tb.random_int(int(arguments.get("low") or 1), int(arguments.get("high") or 100)))
            if op == "random_bytes":
                return _json_content(tb.random_bytes(int(arguments.get("n") or 16)))
            if op == "uuid":
                return _json_content(tb.random_uuid())
            if op.endswith("_encode"):
                return _json_content(tb.encode_text(op.split("_")[0], str(arguments.get("text") or "")))
            if op.endswith("_decode"):
                return _json_content(tb.decode_text(op.split("_")[0], str(arguments.get("text") or "")))
            if op == "file_metadata":
                return _json_content(tb.file_metadata(str(arguments.get("path") or "")))
            if op == "image_metadata":
                return _json_content(tb.image_metadata(str(arguments.get("path") or "")))
        except Exception as exc:  # ToolboxError and friends
            return _text(f"Toolbox error: {exc}", is_error=True)
        return _text(f"Unknown toolbox op: {op}", is_error=True)

    if name == "lookup":
        category = str(arguments.get("category") or "").strip()
        query = str(arguments.get("query") or "").strip()
        limit = int(arguments.get("limit") or 5)
        if not category:
            return _text("category is required; one of: " + ", ".join(category_names()), is_error=True)
        if sources is None or sources.keyless is None:
            return _text("Keyless APIs are not available (offline mode)", is_error=True)
        try:
            result = await sources.keyless.lookup(category, query, limit=limit)
        except Exception as exc:  # SourceError and friends
            return _text(f"Lookup failed: {exc}", is_error=True)
        return _json_content(result)

    if name == "time":
        now = dt.datetime.now()
        return _json_content(
            {"iso": now.isoformat(timespec="seconds"), "date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H:%M")}
        )

    return _text(f"Unknown tool: {name}", is_error=True)


async def handle_jsonrpc(payload: Any, *, sources: Any) -> dict[str, Any] | None:
    """Handle one JSON-RPC request. Returns None for notifications."""
    if not isinstance(payload, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = payload.get("method")
    request_id = payload.get("id")
    is_notification = "id" not in payload

    if method == "initialize":
        params = payload.get("params") or {}
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        negotiated = str(requested) if isinstance(requested, str) and requested else MCP_PROTOCOL_VERSION
        result: Any = {
            "protocolVersion": negotiated,
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
            "serverInfo": SERVER_INFO,
            "instructions": (
                "Non-NN Assistant: a classical-NLP assistant. Use search for Wikipedia/RAG answers, "
                "maths for arithmetic and conversions, text_tool for string work, news for RSS headlines, "
                "joke for a laugh, weather for forecasts and time for the local clock."
            ),
        }
    elif method == "notifications/initialized":
        return None
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_catalogue()}
    elif method == "resources/list":
        result = {"resources": []}
    elif method == "prompts/list":
        result = {"prompts": []}
    elif method == "tools/call":
        params = payload.get("params") or {}
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            arguments = {}
        result = await call_tool(name, arguments, sources=sources)
    else:
        if is_notification:
            return None
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    if is_notification:
        return None
    return {"jsonrpc": "2.0", "id": request_id, "result": result}
