"""Command-line entrypoint for the assistant daemon and cache maintenance (Milestone 6)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from aiohttp import web

from assistant.config import Config, RECOMMENDED_PORT
from assistant.server import AssistantApp
from assistant.storage.cache import CacheStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="non-nn-assistant",
        description="Run the Non-NN Assistant Termux backend daemon and web UI.",
    )
    parser.add_argument("--host", default=None, help="Bind host (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"Bind port >= 1024 (default: {RECOMMENDED_PORT})",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directory for SQLite cache and session databases",
    )
    parser.add_argument(
        "--web-dir",
        type=Path,
        default=None,
        help="Directory containing static frontend assets",
    )
    # Milestone 6 cache maintenance subcommands
    parser.add_argument("--cache-stats", action="store_true", help="Print SQLite cache/case-base stats and exit")
    parser.add_argument("--cache-purge", action="store_true", help="Purge strictly expired cache entries and exit")
    parser.add_argument("--cache-evict", action="store_true", help="Enforce hard byte cap via LRU eviction and exit")
    parser.add_argument("--cache-refresh-dry", action="store_true", help="List popular expiring keys without fetching")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    config = Config.from_env(
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        web_dir=args.web_dir,
    )
    if args.cache_stats or args.cache_purge or args.cache_evict or args.cache_refresh_dry:
        cache = CacheStore(config.cache_db_path, max_bytes=config.cache_max_bytes)
        cache.open()
        try:
            out: dict[str, object] = {}
            if args.cache_purge:
                out["purged"] = cache.purge_expired()
            if args.cache_evict:
                out["evicted"] = cache.evict_if_needed()
            if args.cache_refresh_dry:
                out["expiring_popular"] = cache.popular_expiring_entries(within_seconds=3600, limit=20)
            out["stats"] = cache.stats()
            print(json.dumps(out, indent=2))
        finally:
            cache.close()
        return

    app = AssistantApp(config)
    print(f"Non-NN Assistant listening on http://{config.host}:{config.port}")
    web.run_app(app.web_app, host=config.host, port=config.port, print=None)


if __name__ == "__main__":
    main()
