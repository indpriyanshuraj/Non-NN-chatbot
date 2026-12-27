"""Tests for local text tools, RSS news and the joke adapter."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.tools.texttools import (
    are_anagrams,
    count_emojis,
    count_text,
    hash_text,
    is_palindrome,
    parse_text_tool,
    strip_emojis,
    transform_text,
)
from assistant.types import AnswerRequest


class TestTextTools(unittest.TestCase):
    def test_counts(self) -> None:
        self.assertEqual(count_text("words", "the cat sat on the mat"), 6)
        self.assertEqual(count_text("vowels", "beautiful"), 5)
        self.assertEqual(count_text("letters", "abc123"), 3)
        self.assertEqual(count_text("lines", "a\nb\nc"), 3)

    def test_palindrome_and_anagram(self) -> None:
        self.assertTrue(is_palindrome("racecar"))
        self.assertTrue(is_palindrome("A man, a plan, a canal: Panama"))
        self.assertFalse(is_palindrome("hello"))
        self.assertTrue(are_anagrams("listen", "silent"))
        self.assertFalse(are_anagrams("cat", "dog"))

    def test_transform_and_hash(self) -> None:
        self.assertEqual(transform_text("uppercase", "hi"), "HI")
        self.assertEqual(transform_text("reverse", "abc"), "cba")
        self.assertEqual(transform_text("sort the lines", "c\na\nb"), "a\nb\nc")
        self.assertEqual(transform_text("remove duplicate lines", "a\na\nb"), "a\nb")
        self.assertEqual(hash_text("md5", "hello"), "5d41402abc4b2a76b9719d911017c592")

    def test_emoji_handling(self) -> None:
        self.assertEqual(count_emojis("hi 😀😀 and 🎉"), 3)
        self.assertEqual(strip_emojis("hello 😀 world 🎉"), "hello world")

    def test_parser_variants(self) -> None:
        self.assertEqual(parse_text_tool("how many words in the cat sat")["tool"], "count")
        self.assertEqual(parse_text_tool("is racecar a palindrome")["tool"], "palindrome")
        self.assertEqual(parse_text_tool("are listen and silent anagrams")["tool"], "anagram")
        self.assertEqual(parse_text_tool("sha256 of hello")["tool"], "hash")
        self.assertEqual(parse_text_tool("remove emojis from hello 😀")["tool"], "strip_emoji")
        self.assertIsNone(parse_text_tool("what is the capital of France"))


class _StubRss:
    async def fetch_headlines(self, feed_url: str, *, limit: int = 5):
        return [{"title": "Stub headline", "url": "https://example.org/a", "stale": False}]


class _StubJoke:
    async def random_joke(self):
        return {"setup": "Why did the chicken cross the road?", "punchline": "To get to the other side."}


class TestPipelineToolsNewsJoke(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()
        self.sources = SourceRegistry(rss=_StubRss(), joke=_StubJoke())
        self.engine = PipelineEngine(self.cfg, self.sessions, sources=self.sources)

    async def asyncTearDown(self) -> None:
        self.sessions.close()
        self.tmp.cleanup()

    async def test_text_tool_answers_offline(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="t", text="how many vowels in beautiful"))
        self.assertEqual(resp.route_class, "tools")
        self.assertIn("5", resp.answer)

    async def test_news_uses_rss_and_lists_headlines(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="n", text="latest news about india"))
        self.assertEqual(resp.route_class, "live_data")
        self.assertIn("Stub headline", resp.answer)

    async def test_joke_uses_adapter(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="j", text="tell me a joke"))
        self.assertEqual(resp.route_class, "fun")
        self.assertIn("chicken", resp.answer)


if __name__ == "__main__":
    unittest.main()
