"""Measure daemon startup time, idle/active RSS, and on-disk footprint on Termux (§3)."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.config import Config
from assistant.server import AssistantApp, read_rss_mb
from assistant.types import AnswerRequest


def dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


async def main() -> None:
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as td:
        cfg = Config.from_env(data_dir=Path(td), web_dir=REPO_ROOT / "web")
        app = AssistantApp(cfg)
        await app._on_startup(app.web_app)
        startup_ms = (time.perf_counter() - t0) * 1000.0
        idle_rss = read_rss_mb()

        sample_turns = [
            "Hello!",
            "Calculate 18% of 2,400",
            "Write a poem on monsoon",
            "Three hours to fix, five minutes to break",
            "What does pernicious mean?",
            "Aap kaise ho?",
            "Kem cho?",
            "Who am I?",
        ]
        # Force offline deterministic run for RAM profiling
        app.engine.sources = None
        for q in sample_turns:
            await app.engine.run(AnswerRequest(session_id="prof", text=q))
        active_rss = read_rss_mb()
        await app._on_cleanup(app.web_app)

    models_dir = REPO_ROOT / "data" / "models"
    report = {
        "startup_ms": round(startup_ms, 2),
        "idle_rss_mb": idle_rss,
        "active_rss_mb": active_rss,
        "targets": {"steady_mb": 150, "peak_mb": 300, "language_layer_mb": 60},
        "models_disk_bytes": dir_size_bytes(models_dir),
        "within_ram_target": (active_rss or 0) < 300,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
