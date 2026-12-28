"""Optional uvloop installation.

uvloop is a drop-in replacement for asyncio's default event loop. When it is
installed and importable the policy is swapped in globally; otherwise the
default loop is kept. Nothing in here may raise — a missing or broken uvloop
must never stop the daemon from starting.
"""

from __future__ import annotations

import asyncio
import os

_installed: bool | None = None


def uvloop_installed() -> bool:
    """True when the previous install_uvloop() call switched the policy."""
    return bool(_installed)


def install_uvloop() -> bool:
    """Install uvloop as the global event-loop policy when available.

    Returns True when uvloop is now the policy and False when the default
    asyncio loop stays. Set ASSISTANT_UVLOOP=0 to opt out explicitly.
    """
    global _installed
    if os.environ.get("ASSISTANT_UVLOOP", "1").strip() == "0":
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
