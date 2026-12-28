#!/usr/bin/env python3
"""Compile the hot pure-Python modules with mypyc (optional, opt-in).

    python3 scripts/build_extensions.py --check   # is mypyc here? what would it compile?
    python3 scripts/build_extensions.py --build   # compile in place

mypyc is optional: without it the script prints how to install it and exits 0.
Compiled modules land as .so files next to the .py sources, so Python imports
them automatically; delete the .so files to go back to pure Python.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

TARGETS = [
    "assistant/tools/texttools.py",
    "assistant/nlp/spelling.py",
    "assistant/nlp/length_control.py",
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="mypyc build for the assistant's hot modules")
    parser.add_argument("--check", action="store_true", help="report availability and targets")
    parser.add_argument("--build", action="store_true", help="compile the targets in place")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parent.parent
    missing = [t for t in TARGETS if not (root / t).is_file()]
    if missing:
        print("missing targets:", ", ".join(missing))
        return 1

    try:
        import mypyc.build  # noqa: F401
    except Exception as exc:
        print("mypyc is not installed:", exc)
        print("install it with:  python3 -m pip install mypy")
        print("targets that would be compiled:", ", ".join(TARGETS))
        return 0

    if args.check or not args.build:
        print("mypyc available; targets:", ", ".join(TARGETS))
        return 0

    try:
        from setuptools import setup

        from mypyc.build import mypycify
    except Exception as exc:
        print("setuptools is required to build with mypyc:", exc)
        print("install it with:  python3 -m pip install setuptools mypy")
        return 0

    import os
    import shutil

    # Termux and slim images often ship clang instead of gcc.
    if not shutil.which("gcc") and shutil.which("clang"):
        os.environ.setdefault("CC", "clang")

    sys.argv = [sys.argv[0], "build_ext", "--inplace"]
    setup(
        name="assistant-ext",
        ext_modules=mypycify([str(root / t) for t in TARGETS]),
        script_args=["build_ext", "--inplace"],
    )
    print("compiled:", ", ".join(TARGETS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
