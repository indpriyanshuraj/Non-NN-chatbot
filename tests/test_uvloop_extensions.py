"""Tests for the optional uvloop policy and the mypyc build helper."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

from assistant import uvloop_setup

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestUvloopSetup(unittest.TestCase):
    def test_install_never_raises(self) -> None:
        result = uvloop_setup.install_uvloop()
        self.assertIsInstance(result, bool)
        self.assertEqual(uvloop_setup.uvloop_installed(), result)

    def test_opt_out_via_env(self) -> None:
        old = os.environ.get("ASSISTANT_UVLOOP")
        os.environ["ASSISTANT_UVLOOP"] = "0"
        try:
            self.assertFalse(uvloop_setup.install_uvloop())
            st = uvloop_setup.uvloop_status()
            self.assertEqual(st["backend"], "asyncio")
            self.assertIn("ASSISTANT_UVLOOP=0", st["reason"])
        finally:
            if old is None:
                os.environ.pop("ASSISTANT_UVLOOP", None)
            else:
                os.environ["ASSISTANT_UVLOOP"] = old

    def test_status_reports_diagnostics(self) -> None:
        uvloop_setup.install_uvloop()
        st = uvloop_setup.uvloop_status()
        self.assertIn(st["backend"], {"asyncio", "uvloop"})
        self.assertIsInstance(st["uvloop_present"], bool)
        self.assertIsInstance(st["uvloop_installed"], bool)
        self.assertTrue(st["reason"])


class TestBuildExtensionsScript(unittest.TestCase):
    def test_check_mode_exits_zero(self) -> None:
        out = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "build_extensions.py"), "--check"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("texttools.py", out.stdout)


if __name__ == "__main__":
    unittest.main()
