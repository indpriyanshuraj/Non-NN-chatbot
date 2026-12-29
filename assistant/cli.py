"""Command-line entrypoint for the assistant daemon and cache maintenance (Milestone 6)."""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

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
        "--thinking",
        action="store_true",
        help="With --ask/--chat, print the thinking statements before the answer",
    )
    parser.add_argument(
        "--session",
        default="cli",
        help="Session id used by --ask/--chat (default: cli)",
    )
    parser.add_argument(
        "--model",
        default="auto",
        help="Server reasoning profile (auto, creative-lm, maths-tutor, strict-verified, fast-classical, offline-only)",
    )
    parser.add_argument("--doctor", action="store_true", help="Check runtime health, SQLite FTS5, packages, offline artifacts, and RAM")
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


_ANSI = {"dim": "\x1b[2m", "cyan": "\x1b[36m", "green": "\x1b[32m", "red": "\x1b[31m", "bold": "\x1b[1m", "italic": "\x1b[3m", "underline": "\x1b[4m", "off": "\x1b[0m"}


def _render_md_ansi(text: str, *, enabled: bool) -> str:
    """Render **bold**, __underline__, *italic*, and ### headings cleanly on a TTY."""
    if not enabled:
        return text
    import re as _re

    out = _re.sub(r"\*\*\*([^*\n]+)\*\*\*", lambda m: f"\x1b[1m\x1b[3m{m.group(1)}\x1b[0m", text)
    out = _re.sub(r"\*\*([^*\n]+)\*\*", lambda m: f"\x1b[1m{m.group(1)}\x1b[0m", out)
    out = _re.sub(r"__([^_\n]+)__", lambda m: f"\x1b[4m{m.group(1)}\x1b[0m", out)
    out = _re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", lambda m: f"\x1b[3m{m.group(1)}\x1b[0m", out)
    out = _re.sub(r"^#{1,4}\s+(.+)$", lambda m: f"\x1b[1m\x1b[36m{m.group(1)}\x1b[0m", out, flags=_re.MULTILINE)
    return out


def _colour(text: str, name: str, *, enabled: bool) -> str:
    if not enabled:
        return text
    return f"{_ANSI[name]}{text}{_ANSI['off']}"


def _print_response(resp: Any, *, as_json: bool, colour: bool, show_thinking: bool) -> None:
    """Print one AnswerResponse: the answer, then a compact status line."""
    if as_json:
        print(json.dumps(resp.to_dict(), ensure_ascii=False, indent=2))
        return
    if show_thinking and resp.thinking:
        for line in resp.thinking:
            print(_colour("· " + line, "dim", enabled=colour))
    print(_render_md_ansi(resp.answer, enabled=colour))
    status = (
        f"model={getattr(resp, 'model', 'auto')} route={resp.route_class} conf={resp.confidence:.2f} "
        f"{resp.elapsed_ms:.0f} ms cites={len(resp.citations)}"
    )
    print(_colour(f"[{status}]", "dim", enabled=colour))
    for cite in resp.citations[:3]:
        where = cite.url or cite.source
        print(_colour(f"  ↳ {cite.title} — {where}", "cyan", enabled=colour))


async def _cli_answer(
    config: Config, text: str, *, session_id: str, as_json: bool, show_thinking: bool = False, model: str = "auto"
) -> None:
    """One turn through the local pipeline, printed to the terminal."""
    import sys

    from assistant.server import AssistantApp
    from assistant.types import AnswerRequest

    app = AssistantApp(config)
    try:
        resp = await app.engine.run(AnswerRequest(session_id=session_id, text=text, options={"model": model}))
        _print_response(resp, as_json=as_json, colour=sys.stdout.isatty(), show_thinking=show_thinking)
    finally:
        await app._on_cleanup(None)  # type: ignore[arg-type]


_CHAT_HELP = """Commands:
  /help            this list
  /new [id]        start a fresh session (optionally named)
  /model [id]      list or switch server model profile
  /route on|off    show the pipeline route line (default on)
  /thinking on|off show thinking statements before the answer
  /json on|off     print the full JSON response instead
  /exit            leave (also exit, quit, :q)"""


async def _cli_chat(
    config: Config, *, session_id: str, as_json: bool, show_thinking: bool = False, model: str = "auto"
) -> None:
    """A read-eval-print loop over the same pipeline the server uses."""
    import asyncio as _asyncio
    import sys

    from assistant.server import AssistantApp
    from assistant.types import AnswerRequest

    colour = sys.stdout.isatty()
    app = AssistantApp(config)
    show_route = True
    session = session_id
    try:
        print(_colour("Non-NN Assistant — terminal mode.", "bold", enabled=colour))
        print(_colour("Type a question, or /help for commands.", "dim", enabled=colour))
        while True:
            try:
                text = await _asyncio.get_running_loop().run_in_executor(
                    None, input, _colour("you> ", "cyan", enabled=colour) if colour else "you> "
                )
            except (EOFError, KeyboardInterrupt):
                print()
                break
            text = text.strip()
            if not text:
                continue
            if text in {"exit", "quit", ":q", "/exit", "/quit"}:
                break
            if text in {"/help", "/?"}:
                print(_CHAT_HELP)
                continue
            if text.startswith("/new"):
                parts = text.split(maxsplit=1)
                session = parts[1].strip() if len(parts) > 1 else f"{session_id}-{int(__import__('time').time())}"
                print(_colour(f"Started a new session: {session}", "green", enabled=colour))
                continue
            if text.startswith("/route"):
                show_route = "off" not in text
                print("route line " + ("on" if show_route else "off"))
                continue
            if text.startswith("/thinking"):
                show_thinking = "off" not in text
                print("thinking " + ("on" if show_thinking else "off"))
                continue
            if text.startswith("/model"):
                from assistant.models import list_model_profiles, resolve_model_profile

                parts = text.split(maxsplit=1)
                if len(parts) == 1:
                    print(f"Active model: {model}")
                    for m in list_model_profiles()["models"]:
                        mark = "*" if m["id"] == model else " "
                        print(f" {mark} {m['id']}: {m['name']} — {m['description']}")
                else:
                    chosen = resolve_model_profile(parts[1].strip())
                    model = chosen.id
                    print(_colour(f"Switched model to: {model} ({chosen.name})", "green", enabled=colour))
                continue
            if text.startswith("/json"):
                as_json = "off" not in text
                print("json output " + ("on" if as_json else "off"))
                continue
            resp = await app.engine.run(AnswerRequest(session_id=session, text=text, options={"model": model}))
            if as_json:
                print(json.dumps(resp.to_dict(), ensure_ascii=False, indent=2))
            else:
                if show_thinking and resp.thinking:
                    for line in resp.thinking:
                        print(_colour("· " + line, "dim", enabled=colour))
                print(_render_md_ansi(resp.answer, enabled=colour))
                if show_route:
                    print(
                        _colour(
                            f"[model={getattr(resp, 'model', model)} route={resp.route_class} conf={resp.confidence:.2f} {resp.elapsed_ms:.0f} ms]",
                            "dim",
                            enabled=colour,
                        )
                    )
    finally:
        await app._on_cleanup(None)  # type: ignore[arg-type]


def run_doctor(config: Config) -> dict[str, Any]:
    """Verify runtime prerequisites, offline artifacts, SQLite FTS5, and process RAM."""
    import importlib
    import sys

    from assistant import __version__
    from assistant.server import read_rss_mb

    repo_root = Path(__file__).resolve().parent.parent
    required_pkgs = ("aiohttp", "numpy", "scipy", "sympy", "langid", "spellchecker", "cmudict")
    pkg_status: dict[str, bool] = {}
    for pkg in required_pkgs:
        try:
            importlib.import_module(pkg)
            pkg_status[pkg] = True
        except Exception:
            pkg_status[pkg] = False

    # Check SQLite FTS5 capability in-memory.
    fts5_ok = False
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        conn.close()
        fts5_ok = True
    except sqlite3.Error:
        fts5_ok = False

    artifacts = {
        "ppm_model": repo_root / "data" / "models" / "ppm_model.json.gz",
        "kneser_ney": repo_root / "data" / "models" / "kneser_ney.json.gz",
        "ppmi_svd_optional": repo_root / "data" / "models" / "ppmi_svd.npz",
        "dictionary_mini": repo_root / "data" / "lexicon" / "dictionary_mini.json.gz",
        "pos_lexicon": repo_root / "data" / "lexicon" / "pos_lexicon.json.gz",
        "wordnet_graph": repo_root / "data" / "lexicon" / "wordnet_graph.json.gz",
    }
    art_status = {
        name: {"exists": p.is_file(), "bytes": p.stat().st_size if p.is_file() else 0}
        for name, p in artifacts.items()
    }
    required_arts_ok = all(
        art_status[k]["exists"]
        for k in ("ppm_model", "kneser_ney", "dictionary_mini", "pos_lexicon", "wordnet_graph")
    )
    ok = fts5_ok and all(pkg_status.values()) and required_arts_ok
    from assistant.uvloop_setup import uvloop_status

    return {
        "status": "ok" if ok else "degraded",
        "version": __version__,
        "python": sys.version.split()[0],
        "sqlite_fts5": fts5_ok,
        "packages": pkg_status,
        "artifacts": art_status,
        "event_loop": uvloop_status(),
        "data_dir": str(config.data_dir),
        "rss_mb": read_rss_mb(),
    }


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    config = Config.from_env(
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        web_dir=args.web_dir,
    )
    if args.doctor:
        report = run_doctor(config)
        print(json.dumps(report, indent=2))
        raise SystemExit(0 if report["status"] == "ok" else 1)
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
            asyncio.run(
                _cli_answer(
                    config,
                    args.ask,
                    session_id=args.session,
                    as_json=args.json,
                    show_thinking=args.thinking,
                    model=args.model,
                )
            )
        else:
            asyncio.run(
                _cli_chat(
                    config,
                    session_id=args.session,
                    as_json=args.json,
                    show_thinking=args.thinking,
                    model=args.model,
                )
            )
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
