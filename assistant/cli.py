"""Command-line entrypoint for the assistant daemon and cache maintenance (Milestone 6)."""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from pathlib import Path

from aiohttp import web

from assistant.config import Config, RECOMMENDED_PORT
from assistant.logging_setup import configure_logging
from assistant.server import AssistantApp
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore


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
    parser.add_argument(
        "--ask",
        default=None,
        metavar="TEXT",
        help="Answer one question in the terminal and exit (no server started)",
    )
    parser.add_argument(
        "--chat",
        action="store_true",
        help="Interactive terminal chat against the local pipeline (Ctrl+C to quit)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="With --ask/--chat, print the full JSON response (answer, route, trace, citations)",
    )
    parser.add_argument(
        "--session",
        default="cli",
        help="Session id used by --ask/--chat (default: cli)",
    )
    parser.add_argument("--cache-stats", action="store_true", help="Print SQLite cache/case-base stats and exit")
    parser.add_argument("--cache-purge", action="store_true", help="Purge strictly expired cache entries and exit")
    parser.add_argument("--cache-evict", action="store_true", help="Enforce hard byte cap via LRU eviction and exit")
    parser.add_argument("--cache-refresh-dry", action="store_true", help="List popular expiring keys without fetching")
    parser.add_argument("--cache-renew", action="store_true", help="Renew the freshness window of popular expiring entries")
    parser.add_argument(
        "--sessions-prune",
        type=int,
        default=None,
        metavar="N",
        help="Keep only the N most recent sessions and exit",
    )
    parser.add_argument(
        "--backup",
        type=Path,
        default=None,
        metavar="DIR",
        help="Copy the cache and session databases into DIR and exit",
    )
    parser.add_argument("--log-file", type=Path, default=None, help="Write logs to this rotating file")
    parser.add_argument("--log-level", default="INFO", help="Log level (default INFO)")
    return parser


def backup_databases(config: Config, target_dir: Path) -> dict[str, str]:
    """Copy both SQLite databases using the backup API (safe while WAL is active)."""
    target_dir.mkdir(parents=True, exist_ok=True)
    copied: dict[str, str] = {}
    for source in (config.cache_db_path, config.session_db_path):
        if not source.exists():
            continue
        destination = target_dir / source.name
        src = sqlite3.connect(str(source))
        dst = sqlite3.connect(str(destination))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        copied[source.name] = str(destination)
    return copied


async def _cli_answer(config: Config, text: str, *, session_id: str, as_json: bool) -> None:
    """One turn through the local pipeline, printed to the terminal."""
    from assistant.server import AssistantApp
    from assistant.types import AnswerRequest

    app = AssistantApp(config)
    try:
        resp = await app.engine.run(AnswerRequest(session_id=session_id, text=text))
        if as_json:
            print(json.dumps(resp.to_dict(), ensure_ascii=False, indent=2))
            return
        print(resp.answer)
        print(
            f"\n[route={resp.route_class} conf={resp.confidence:.2f} "
            f"{resp.elapsed_ms:.0f} ms cites={len(resp.citations)}]"
        )
    finally:
        await app._on_cleanup(None)  # type: ignore[arg-type]


async def _cli_chat(config: Config, *, session_id: str, as_json: bool) -> None:
    """A read-eval-print loop over the same pipeline the server uses."""
    import asyncio as _asyncio

    from assistant.server import AssistantApp
    from assistant.types import AnswerRequest

    app = AssistantApp(config)
    try:
        print("Non-NN Assistant — terminal mode. Type a question, or 'exit' to quit.")
        while True:
            try:
                text = await _asyncio.get_running_loop().run_in_executor(None, input, "you> ")
            except (EOFError, KeyboardInterrupt):
                print()
                break
            text = text.strip()
            if not text:
                continue
            if text in {"exit", "quit", ":q"}:
                break
            resp = await app.engine.run(AnswerRequest(session_id=session_id, text=text))
            if as_json:
                print(json.dumps(resp.to_dict(), ensure_ascii=False, indent=2))
            else:
                print(resp.answer)
                print(f"   [route={resp.route_class} conf={resp.confidence:.2f} {resp.elapsed_ms:.0f} ms]")
    finally:
        await app._on_cleanup(None)  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    config = Config.from_env(
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        web_dir=args.web_dir,
    )
    if args.cache_stats or args.cache_purge or args.cache_evict or args.cache_refresh_dry or args.cache_renew:
        cache = CacheStore(config.cache_db_path, max_bytes=config.cache_max_bytes)
        cache.open()
        try:
            out: dict[str, object] = {}
            if args.cache_purge:
                out["purged"] = cache.purge_expired()
            if args.cache_evict:
                out["evicted"] = cache.evict_if_needed()
            if args.cache_renew:
                out["renewed"] = cache.renew_popular_entries(within_seconds=3600, limit=20)
            if args.cache_refresh_dry:
                out["expiring_popular"] = cache.popular_expiring_entries(within_seconds=3600, limit=20)
            out["stats"] = cache.stats()
            print(json.dumps(out, indent=2))
        finally:
            cache.close()
        return

    if args.sessions_prune is not None:
        store = SessionStore(config.session_db_path, max_turns=config.max_turns_kept)
        store.open()
        try:
            pruned = store.prune(max_sessions=max(1, args.sessions_prune))
            print(json.dumps({"pruned_sessions": pruned}))
        finally:
            store.close()
        return

    if args.backup is not None:
        copied = backup_databases(config, args.backup)
        print(json.dumps({"backup": copied}, indent=2))
        return

    if args.ask is not None or args.chat:
        import asyncio

        from assistant.uvloop_setup import install_uvloop

        install_uvloop()
        if args.ask is not None:
            asyncio.run(_cli_answer(config, args.ask, session_id=args.session, as_json=args.json))
        else:
            asyncio.run(_cli_chat(config, session_id=args.session, as_json=args.json))
        return

    configure_logging(level=args.log_level, log_file=args.log_file)
    from assistant.uvloop_setup import install_uvloop

    if install_uvloop():
        logging.getLogger("assistant.cli").info("using uvloop as the event loop policy")
    app = AssistantApp(config)
    print(f"Non-NN Assistant listening on http://{config.host}:{config.port}")
    web.run_app(app.web_app, host=config.host, port=config.port, print=None)


if __name__ == "__main__":
    main()
