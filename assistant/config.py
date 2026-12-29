"""Central configuration, budget limits, and per-source network policies."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CACHE_MAX_BYTES = 100 * 1024 * 1024  # 100 MB hard cap (build-plan §3, §7.2)
DEFAULT_RAM_STEADY_TARGET_MB = 150
DEFAULT_RAM_PEAK_TARGET_MB = 300
MIN_PORT = 1024  # Android blocks privileged ports under 1024 (build-plan §2)
RECOMMENDED_PORT = 8080

DEFAULT_USER_AGENT = (
    "NonNNAssistant/1.0 (local-dev; contact@example.invalid) aiohttp"
)


@dataclass(frozen=True)
class SourcePolicy:
    """Rate limit, concurrency, TTL, and stale-serving policy for one API host."""

    name: str
    rate_per_sec: float
    burst: int
    max_concurrent: int
    ttl_seconds: int
    stale_ttl_seconds: int  # 0 means never serve stale (build-plan §7.2)
    timeout_seconds: float = 8.0
    requires_user_agent: bool = False


def default_source_policies() -> dict[str, SourcePolicy]:
    """Keyless online source policies matching build-plan §6 and §7.2."""
    day = 86_400
    minute = 60
    # Wikimedia 2026 policy: ~200 req/min shared with compliant User-Agent, <= 3 concurrent.
    wikimedia_rate = 200.0 / 60.0
    return {
        "wikipedia_summary": SourcePolicy(
            name="wikipedia_summary",
            rate_per_sec=wikimedia_rate,
            burst=3,
            max_concurrent=3,
            ttl_seconds=7 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "wikipedia_search": SourcePolicy(
            name="wikipedia_search",
            rate_per_sec=wikimedia_rate,
            burst=3,
            max_concurrent=3,
            ttl_seconds=1 * day,
            stale_ttl_seconds=7 * day,
            requires_user_agent=True,
        ),
        "wikipedia_extract": SourcePolicy(
            name="wikipedia_extract",
            rate_per_sec=wikimedia_rate,
            burst=3,
            max_concurrent=3,
            ttl_seconds=7 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "wikidata": SourcePolicy(
            name="wikidata",
            rate_per_sec=2.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "wiktionary": SourcePolicy(
            name="wiktionary",
            rate_per_sec=2.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "dictionary_api": SourcePolicy(
            name="dictionary_api",
            rate_per_sec=1.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
        ),
        "open_meteo": SourcePolicy(
            name="open_meteo",
            rate_per_sec=1.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=20 * minute,
            stale_ttl_seconds=30 * minute,
        ),
        "open_meteo_geocoding": SourcePolicy(
            name="open_meteo_geocoding",
            rate_per_sec=1.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
        ),
        "nominatim": SourcePolicy(
            name="nominatim",
            rate_per_sec=1.0,
            burst=1,
            max_concurrent=1,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "overpass": SourcePolicy(
            name="overpass",
            rate_per_sec=0.5,
            burst=1,
            max_concurrent=1,
            ttl_seconds=7 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "osrm": SourcePolicy(
            name="osrm",
            rate_per_sec=1.0,
            burst=1,
            max_concurrent=1,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
        ),
        "frankfurter": SourcePolicy(
            name="frankfurter",
            rate_per_sec=1.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=12 * 3600,
            stale_ttl_seconds=1 * day,
        ),
        "rss": SourcePolicy(
            name="rss",
            rate_per_sec=0.2,
            burst=1,
            max_concurrent=1,
            ttl_seconds=30 * minute,
            stale_ttl_seconds=6 * 3600,
        ),
        "joke": SourcePolicy(
            name="joke",
            rate_per_sec=0.2,
            burst=1,
            max_concurrent=1,
            ttl_seconds=6 * 3600,
            stale_ttl_seconds=2 * day,
        ),
        "crossref": SourcePolicy(
            name="crossref",
            rate_per_sec=1.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
        "keyless": SourcePolicy(
            name="keyless",
            rate_per_sec=0.8,
            burst=3,
            max_concurrent=2,
            ttl_seconds=7 * day,
            stale_ttl_seconds=30 * day,
        ),
        "duckduckgo": SourcePolicy(
            name="duckduckgo",
            rate_per_sec=0.5,
            burst=2,
            max_concurrent=2,
            ttl_seconds=7 * day,
            stale_ttl_seconds=30 * day,
        ),
        "open_library": SourcePolicy(
            name="open_library",
            rate_per_sec=1.0,
            burst=2,
            max_concurrent=2,
            ttl_seconds=30 * day,
            stale_ttl_seconds=30 * day,
            requires_user_agent=True,
        ),
    }


@dataclass(frozen=True)
class Config:
    """Runtime settings for the single-process assistant daemon."""

    host: str = "127.0.0.1"
    port: int = RECOMMENDED_PORT
    data_dir: Path = Path("data/runtime")
    web_dir: Path = Path("web")
    user_agent: str = DEFAULT_USER_AGENT
    cache_max_bytes: int = DEFAULT_CACHE_MAX_BYTES
    max_input_chars: int = 20_000
    max_request_bytes: int = 1024 * 1024
    long_input_word_threshold: int = 500
    max_turns_kept: int = 20
    request_deadline_ms: int = 10000
    max_tasks_per_plan: int = 5
    max_retries_per_task: int = 2
    max_reply_words: int = 520
    max_sse_tasks: int = 64
    sse_task_ttl_seconds: int = 300
    source_policies: dict[str, SourcePolicy] = field(
        default_factory=default_source_policies
    )

    def __post_init__(self) -> None:
        if self.port < MIN_PORT or self.port > 65535:
            raise ValueError(
                f"Port must be between {MIN_PORT} and 65535 (Android blocks < 1024); got {self.port}"
            )
        if self.cache_max_bytes < 1024:
            raise ValueError("cache_max_bytes must be at least 1024 bytes")

    @property
    def cache_db_path(self) -> Path:
        return self.data_dir / "cache.sqlite3"

    @property
    def session_db_path(self) -> Path:
        return self.data_dir / "sessions.sqlite3"

    @classmethod
    def from_env(
        cls,
        *,
        host: str | None = None,
        port: int | None = None,
        data_dir: str | Path | None = None,
        web_dir: str | Path | None = None,
    ) -> "Config":
        repo_root = Path(__file__).resolve().parent.parent
        resolved_host = host or os.environ.get("ASSISTANT_HOST", "127.0.0.1")
        resolved_port = (
            port if port is not None else int(os.environ.get("ASSISTANT_PORT", str(RECOMMENDED_PORT)))
        )
        resolved_data = Path(
            data_dir
            or os.environ.get("ASSISTANT_DATA_DIR", str(repo_root / "data" / "runtime"))
        )
        if web_dir is not None:
            resolved_web = Path(web_dir)
        elif os.environ.get("ASSISTANT_WEB_DIR"):
            resolved_web = Path(os.environ["ASSISTANT_WEB_DIR"])
        else:
            # The Aira-based UI (ui/dist, built with `npm run build` in ui/) wins
            # when it exists; otherwise fall back to the bundled web/ frontend.
            built_ui = repo_root / "ui" / "dist"
            resolved_web = built_ui if (built_ui / "index.html").is_file() else repo_root / "web"
        resolved_ua = os.environ.get("ASSISTANT_USER_AGENT", DEFAULT_USER_AGENT).strip()
        if not resolved_ua:
            resolved_ua = DEFAULT_USER_AGENT
        resolved_cap = int(
            os.environ.get("ASSISTANT_CACHE_MAX_BYTES", str(DEFAULT_CACHE_MAX_BYTES))
        )
        return cls(
            host=resolved_host,
            port=resolved_port,
            data_dir=resolved_data,
            web_dir=resolved_web,
            user_agent=resolved_ua,
            cache_max_bytes=resolved_cap,
        )
