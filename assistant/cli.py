"""Command-line entrypoint for the single-process assistant daemon."""

from __future__ import annotations

import argparse
from pathlib import Path

from aiohttp import web

from assistant.config import Config, RECOMMENDED_PORT
from assistant.server import AssistantApp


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
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    config = Config.from_env(
        host=args.host,
        port=args.port,
        data_dir=args.data_dir,
        web_dir=args.web_dir,
    )
    app = AssistantApp(config)
    print(f"Non-NN Assistant listening on http://{config.host}:{config.port}")
    web.run_app(app.web_app, host=config.host, port=config.port, print=None)


if __name__ == "__main__":
    main()
