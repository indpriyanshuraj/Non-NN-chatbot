"""Tests for the local toolbox: compression, encryption, randomness, codecs, metadata."""

from __future__ import annotations

import base64
import importlib.util
import io
import tempfile
import unittest
import uuid
from pathlib import Path

from assistant.tools import toolbox as tb


class TestCompression(unittest.TestCase):
    def test_roundtrip_each_algo(self) -> None:
        for algo in ("gzip", "zlib", "bz2", "lzma"):
            packed = tb.compress(b"hello hello hello", algo)
            self.assertGreater(packed["output_bytes"], 0)
            back = tb.decompress(packed["base64"], algo)
            self.assertEqual(back["text"], "hello hello hello")

    def test_unknown_algo(self) -> None:
        with self.assertRaises(tb.ToolboxError):
            tb.compress(b"x", "rar")

    def test_bad_payload(self) -> None:
        with self.assertRaises(tb.ToolboxError):
            tb.decompress("not base64 !!", "gzip")


def _crypto_works() -> bool:
    if importlib.util.find_spec("cryptography") is None:
        return False
    import subprocess
    import sys

    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "from cryptography.fernet import Fernet; k=Fernet.generate_key(); Fernet(k).decrypt(Fernet(k).encrypt(b'x'))",
        ],
        capture_output=True,
        timeout=10,
    )
    return probe.returncode == 0


HAS_CRYPTO = _crypto_works()
HAS_PIL = importlib.util.find_spec("PIL") is not None


@unittest.skipUnless(HAS_CRYPTO, "cryptography is not installed")
class TestEncryption(unittest.TestCase):
    def test_roundtrip(self) -> None:
        enc = tb.encrypt_text("secret message", "hunter2")
        self.assertNotIn("secret", enc["token"])
        dec = tb.decrypt_text(enc["token"], "hunter2")
        self.assertEqual(dec["text"], "secret message")

    def test_wrong_password(self) -> None:
        enc = tb.encrypt_text("secret", "hunter2")
        with self.assertRaises(tb.ToolboxError):
            tb.decrypt_text(enc["token"], "wrong")

    def test_empty_password(self) -> None:
        with self.assertRaises(tb.ToolboxError):
            tb.encrypt_text("x", "")


class TestRandomness(unittest.TestCase):
    def test_random_int_in_range(self) -> None:
        for _ in range(20):
            v = tb.random_int(5, 10)["value"]
            self.assertTrue(5 <= v <= 10)

    def test_random_bytes(self) -> None:
        out = tb.random_bytes(8)
        self.assertEqual(len(bytes.fromhex(out["hex"])), 8)

    def test_uuid(self) -> None:
        out = tb.random_uuid()["uuid"]
        uuid.UUID(out)  # raises if not a valid uuid


class TestCodecs(unittest.TestCase):
    def test_roundtrip(self) -> None:
        for kind in ("base64", "hex", "url"):
            enc = tb.encode_text(kind, "hello world!")["result"]
            self.assertEqual(tb.decode_text(kind, enc)["result"], "hello world!")

    def test_base64_known_value(self) -> None:
        self.assertEqual(tb.encode_text("base64", "hello")["result"], "aGVsbG8=")
        self.assertEqual(tb.decode_text("base64", base64.b64encode(b"hi").decode())["result"], "hi")


class TestMetadata(unittest.TestCase):
    def test_file_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.txt"
            p.write_text("hello")
            meta = tb.file_metadata(str(p))
            self.assertEqual(meta["size_bytes"], 5)
            self.assertEqual(meta["name"], "a.txt")
            self.assertFalse(meta["is_dir"])

    def test_missing_file(self) -> None:
        with self.assertRaises(tb.ToolboxError):
            tb.file_metadata("/nope/does-not-exist")

    @unittest.skipUnless(HAS_PIL, "Pillow is not installed")
    def test_image_metadata(self) -> None:
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (32, 16), "red").save(buf, format="PNG")
        meta = tb.image_metadata(buf.getvalue())
        self.assertEqual((meta["width"], meta["height"]), (32, 16))
        self.assertEqual(meta["format"], "PNG")


class TestParsing(unittest.TestCase):
    def test_parse_patterns(self) -> None:
        self.assertEqual(tb.parse_toolbox("compress hello with gzip"), {"op": "compress", "text": "hello", "algo": "gzip"})
        self.assertEqual(tb.parse_toolbox("decompress abc"), {"op": "decompress", "base64": "abc", "algo": "gzip"})
        self.assertEqual(
            tb.parse_toolbox("encrypt secret with password pw"), {"op": "encrypt", "text": "secret", "password": "pw"}
        )
        self.assertEqual(tb.parse_toolbox("random number between 1 and 100"), {"op": "random_int", "low": 1, "high": 100})
        self.assertEqual(tb.parse_toolbox("generate a uuid"), {"op": "uuid"})
        self.assertEqual(tb.parse_toolbox("base64 encode hi"), {"op": "base64_encode", "text": "hi"})
        self.assertIsNone(tb.parse_toolbox("what is the capital of France"))


class TestPipelineRouting(unittest.IsolatedAsyncioTestCase):
    async def test_toolbox_answers_through_the_engine(self) -> None:
        from assistant.config import Config
        from assistant.pipeline.engine import PipelineEngine
        from assistant.storage.session import SessionStore
        from assistant.types import AnswerRequest

        with tempfile.TemporaryDirectory() as d:
            cfg = Config(data_dir=Path(d), web_dir=Path(d))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store)
                for text, expect in [
                    ("base64 encode hello", "aGVsbG8="),
                    ("hex encode hi", "6869"),
                    ("random number between 1 and 10", "Random number"),
                    ("compress hello world with gzip", "Compressed with **gzip**"),
                ]:
                    resp = await engine.run(AnswerRequest(session_id="tb", text=text))
                    self.assertEqual(resp.route_class, "tools", text)
                    self.assertIn(expect, resp.answer, text)
            finally:
                store.close()

    async def test_letter_count_and_unit_conversion(self) -> None:
        from assistant.config import Config
        from assistant.pipeline.engine import PipelineEngine
        from assistant.storage.session import SessionStore
        from assistant.types import AnswerRequest

        with tempfile.TemporaryDirectory() as d:
            cfg = Config(data_dir=Path(d), web_dir=Path(d))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store)
                r1 = await engine.run(AnswerRequest(session_id="tb2", text="count the letter r in strawberry"))
                self.assertIn("3", r1.answer)
                r2 = await engine.run(AnswerRequest(session_id="tb2", text="12 km to miles"))
                self.assertEqual(r2.route_class, "computation")
                self.assertIn("7.45", r2.answer)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
