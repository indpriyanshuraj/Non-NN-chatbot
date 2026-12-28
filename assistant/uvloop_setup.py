"""Optional uvloop installation with safe isolated subprocess probe.

uvloop is a drop-in replacement for asyncio's default event loop. On some devices
(such as Android/Termux builds compiled with incompatible CPU flags) merely
importing `uvloop.loop` triggers SIGILL (exit 132 / -4), which Python cannot
catch in-process. We therefore probe `uvloop` once in a tiny isolated
subprocess (cached per `loop*.so` mtime/size): if it succeeds, `uvloop` is
installed automatically for better I/O throughput; if it fails or crashes, we
log a clear reason and stay cleanly on stdlib `asyncio`.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

_installed: bool | None = None
_status: dict[str, Any] = {
    "backend": "asyncio",
    "uvloop_present": False,
    "uvloop_installed": False,
    "reason": "not initialized",
}
_probe_cache: dict[tuple[str, int, int] | None, tuple[bool, str]] = {}


def uvloop_installed() -> bool:
    """True when the previous install_uvloop() call switched the policy."""
    return bool(_installed)


def uvloop_status() -> dict[str, Any]:
    """Return structured event-loop telemetry for /health and CLI diagnostics."""
    return dict(_status)


def _find_uvloop_so() -> tuple[str, int, int] | None:
    spec = importlib.util.find_spec("uvloop")
    if spec is None or not spec.submodule_search_locations:
        return None
    pkg_dir = Path(next(iter(spec.submodule_search_locations)))
    for so in sorted(pkg_dir.glob("loop*.so")):
        try:
            st = so.stat()
            return (str(so), st.st_mtime_ns, st.st_size)
        except OSError:
            continue
    return (str(pkg_dir), 0, 0)


def _probe_uvloop_safe(fingerprint: tuple[str, int, int] | None) -> tuple[bool, str]:
    cached = _probe_cache.get(fingerprint)
    if cached is not None:
        return cached
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import uvloop; loop = uvloop.new_event_loop(); loop.close()",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except Exception as exc:
        res = (False, f"probe error: {exc}")
        _probe_cache[fingerprint] = res
        return res
    if proc.returncode == 0:
        res = (True, "probe passed")
    elif proc.returncode == -4 or proc.returncode == 132:
        res = (
            False,
            "uvloop native extension crashed with SIGILL (Illegal instruction); rebuild with `pip install --no-binary :all: --force-reinstall uvloop` or CFLAGS='-O2'",
        )
    else:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = detail[-1][:140] if detail else f"exit code {proc.returncode}"
        res = (False, f"probe failed ({msg})")
    _probe_cache[fingerprint] = res
    return res


def install_uvloop() -> bool:
    """Install uvloop as the global event-loop policy when present AND healthy.

    Set `ASSISTANT_UVLOOP=0` to disable explicitly, or `ASSISTANT_UVLOOP=force`
    to bypass the safety probe.
    """
    global _installed, _status
    flag = os.environ.get("ASSISTANT_UVLOOP", "1").strip().casefold()
    fp = _find_uvloop_so()
    present = fp is not None

    if flag == "0":
        _installed = False
        _status = {
            "backend": "asyncio",
            "uvloop_present": present,
            "uvloop_installed": False,
            "reason": "disabled via ASSISTANT_UVLOOP=0",
        }
        return False

    if not present:
        _installed = False
        _status = {
            "backend": "asyncio",
            "uvloop_present": False,
            "uvloop_installed": False,
            "reason": "uvloop not installed",
        }
        return False

    if flag != "force":
        ok, reason = _probe_uvloop_safe(fp)
        if not ok:
            _installed = False
            _status = {
                "backend": "asyncio",
                "uvloop_present": True,
                "uvloop_installed": False,
                "reason": reason,
            }
            return False

    try:
        import uvloop  # type: ignore[import-not-found]

        try:
            asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
        except Exception:
            uvloop.install()
        _installed = True
        _status = {
            "backend": "uvloop",
            "uvloop_present": True,
            "uvloop_installed": True,
            "reason": "active",
        }
        return True
    except Exception as exc:
        _installed = False
        _status = {
            "backend": "asyncio",
            "uvloop_present": True,
            "uvloop_installed": False,
            "reason": f"install error: {exc}",
        }
        return False
