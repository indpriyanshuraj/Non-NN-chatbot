"""Tests for smart @file filtering, CSV/TSV & JSON readers, and rich Markdown formatting."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.files import extract_file_mentions, strip_file_mentions
from assistant.pipeline.format import format_reply, polish_markdown
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment


class TestSmartMentionsAndFormatting(unittest.TestCase):
    def test_ignores_non_file_at_tokens_and_detects_real_files(self) -> None:
        self.assertEqual(extract_file_mentions("email alice@gmail.com about the report"), [])
        self.assertEqual(extract_file_mentions("use @dataclass and @app.route('/home')"), [])
        self.assertEqual(extract_file_mentions("CSS @media (max-width: 600px) and @keyframes spin"), [])
        self.assertEqual(extract_file_mentions("install @types/node and ask @openai"), [])
        self.assertEqual(extract_file_mentions("see @param x and meet @ 5pm"), [])

        # Real filenames with known extensions or matching persisted files ARE detected.
        self.assertEqual(extract_file_mentions("summarize @sales.csv and @config.json"), ["sales.csv", "config.json"])
        self.assertEqual(extract_file_mentions("check @notes", known_files={"notes.md"}), ["notes"])
        self.assertEqual(
            strip_file_mentions("email alice@gmail.com with @sales.csv", {"sales.csv"}),
            "email alice@gmail.com with",
        )

    def test_csv_summary_aggregation_and_json_dot_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store, sources=None, cache=None)
                csv_text = "name,score,revenue\nAlice,90,1200\nBob,80,850\nCara,95,1500\n"
                json_text = '{"server": {"host": "localhost", "port": 8080}, "debug": false}'

                async def run() -> None:
                    r_sum = await engine.run(
                        AnswerRequest(
                            session_id="f1",
                            text="summarize @sales.csv",
                            attachments=[Attachment(name="sales.csv", text=csv_text)],
                        )
                    )
                    self.assertIn("### `sales.csv`", r_sum.answer)
                    self.assertIn("| name | score | revenue |", r_sum.answer)
                    self.assertIn("3550", r_sum.answer)

                    r_tot = await engine.run(AnswerRequest(session_id="f1", text="total revenue in @sales.csv"))
                    self.assertIn("3550", r_tot.answer)

                    r_avg = await engine.run(AnswerRequest(session_id="f1", text="average score in @sales.csv"))
                    self.assertIn("88.33", r_avg.answer)

                    r_row = await engine.run(AnswerRequest(session_id="f1", text="what is Alice's score in @sales.csv?"))
                    self.assertIn("90", r_row.answer)

                    r_js = await engine.run(
                        AnswerRequest(
                            session_id="f2",
                            text="summarize @config.json",
                            attachments=[Attachment(name="config.json", text=json_text)],
                        )
                    )
                    self.assertIn("### `config.json`", r_js.answer)
                    self.assertIn("server", r_js.answer)

                    r_path = await engine.run(AnswerRequest(session_id="f2", text="what is server.port in @config.json?"))
                    self.assertIn("8080", r_path.answer)

                    # Email address should NOT trigger session_file_miss!
                    r_email = await engine.run(AnswerRequest(session_id="f2", text="hello alice@gmail.com"))
                    self.assertNotEqual(r_email.route_class, "files")
                    self.assertNotIn("Could not find", r_email.answer)

                asyncio.run(run())
            finally:
                store.close()

    def test_polish_markdown_paces_paragraphs_and_protects_code_and_urls(self) -> None:
        dense = (
            "Alexander Graham Bell patented the telephone in 1876. "
            "It carried human voice across copper wires for miles. "
            "By 1900 over 1,000,000 telephones operated across cities. "
            "Long-distance networks later grew to cover 95% of homes."
        )
        out = polish_markdown(dense)
        self.assertIn("\n\n", out)
        self.assertIn("**1876**", out)
        self.assertIn("**95%**", out)

        code_sample = "```python\nx = 1876\n```\n\nSee https://example.com/1999 and `2025`."
        polished_code = format_reply(code_sample)
        self.assertIn("x = 1876", polished_code)
        self.assertNotIn("**1876**", polished_code)
        self.assertNotIn("**1999**", polished_code)
        self.assertNotIn("**2025**", polished_code)


if __name__ == "__main__":
    unittest.main()
