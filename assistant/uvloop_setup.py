"""Optional uvloop installation.

uvloop is a drop-in replacement for asyncio's default event loop. When it is
installed and importable the policy is swapped in globally; otherwise the
default loop is kept. Nothing in here may raise — a missing or broken uvloop
must never stop the daemon from starting.
"""

from __future__ import annotations

import asyncio
import os
import sys

_installed: bool | None = None


def uvloop_installed() -> bool:
    """True when the previous install_uvloop() call switched the policy."""
    return bool(_installed)


def _is_android_termux() -> bool:
    return bool(
        sys.platform == "android"
        or os.environ.get("TERMUX_VERSION")
        or os.environ.get("ANDROID_ROOT")
        or os.path.isdir("/data/data/com.termux")
    )


def install_uvloop() -> bool:
    """Install uvloop as the global event-loop policy when available.

    Returns True when uvloop is now the policy and False when the default
    asyncio loop stays. Set ASSISTANT_UVLOOP=0 to opt out explicitly.
    On Android/Termux, uvloop is skipped by default because some aarch64
    builds trigger SIGILL on import (set ASSISTANT_UVLOOP=force to override).
    """
    global _installed
    flag = os.environ.get("ASSISTANT_UVLOOP", "1").strip().casefold()
    if flag == "0":
        _installed = False
        return False
    if _is_android_termux() and flag != "force":
        _installed = False
        return False
    try:
        import uvloop  # type: ignore[import-not-found]

        try:
            asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
        except Exception:
            # Older/newer uvloop builds may only expose install()
            uvloop.install()
        _installed = True
        return True
    except Exception:
        _installed = False
        return False
