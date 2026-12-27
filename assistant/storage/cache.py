"""SQLite response cache with canonical keys, LRU eviction, FTS5, and single-flight."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, TypeVar

T = TypeVar("T")

# Strip decorative punctuation while preserving decimals, negative signs, percents,
# dates (/-), temperature/currency symbols, and apostrophes inside contractions.
_TOKEN_KEEP_RE = re.compile(
    r"[+-]?\d+(?:[.,:/-]\d+)*%?|°[cfk]?|[$€£¥₹]|[^\W_]+(?:'[^\W_]+)?",
    re.UNICODE | re.IGNORECASE,
)


def canonicalize_query(text: str, locale: str = "en") -> str:
    """Canonicalize query text while keeping negation, numbers, dates, units, and locale.

    Matches build-plan §7.2: dropping negation ("not", "no", "without"), numbers,
    dates, units, or locale merges questions whose answers differ.
    """
    normalized = unicodedata.normalize("NFKC", text).casefold().strip()
    tokens = _TOKEN_KEEP_RE.findall(normalized)
    clean_locale = unicodedata.normalize("NFKC", locale).casefold().strip() or "en"
    return f"[{clean_locale}] " + " ".join(tokens)


def make_cache_key(source: str, query: str, locale: str = "en") -> str:
    canonical = canonicalize_query(query, locale=locale)
    material = f"{source.strip().casefold()}\0{canonical}".encode("utf-8")
    return hashlib.sha256(material).hexdigest()


@dataclass(frozen=True)
class CacheEntry:
    key: str
    source: str
    payload: Any
    fetched_at: int
    last_access: int
    ttl: int
    stale_ttl: int
    stale: bool


class SingleFlight:
    """Coalesce concurrent in-flight lookups for the same key."""

    def __init__(self) -> None:
        self._inflight: dict[str, tuple[asyncio.Future[Any], list[int]]] = {}

    async def run(self, key: str, factory: Callable[[], Awaitable[T]]) -> T:
        existing = self._inflight.get(key)
        if existing is not None:
            future, waiters = existing
            waiters[0] += 1
            return await asyncio.shield(future)

        loop = asyncio.get_running_loop()
        future: asyncio.Future[T] = loop.create_future()
        waiters = [0]
        self._inflight[key] = (future, waiters)
        try:
            result = await factory()
        except BaseException as exc:
            if waiters[0] > 0 and not future.done():
                future.set_exception(exc)
            raise
        else:
            if waiters[0] > 0 and not future.done():
                future.set_result(result)
            return result
        finally:
            self._inflight.pop(key, None)


class CacheStore:
    """SQLite-backed LRU cache with hard byte cap and lazy FTS5 article index."""

    def __init__(
        self,
        db_path: Path,
        max_bytes: int = 100 * 1024 * 1024,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.max_bytes = max_bytes
        self._clock = clock or time.time
        self._conn: sqlite3.Connection | None = None
        self._fts_initialized = False
        self.single_flight = SingleFlight()

    def open(self) -> None:
        if self._conn is not None:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:
            conn.execute("PRAGMA journal_mode=DELETE")
        try:
            conn.execute("PRAGMA mmap_size=67108864")  # 64 MB shared OS page cache
        except sqlite3.OperationalError:
            pass
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS cache (
              key         TEXT PRIMARY KEY,
              source      TEXT NOT NULL,
              payload     TEXT NOT NULL,
              fetched_at  INTEGER NOT NULL,
              last_access INTEGER NOT NULL,
              ttl         INTEGER NOT NULL,
              stale_ttl   INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cache_last_access ON cache(last_access)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_source ON cache(source)")
        conn.commit()
        self._conn = conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._fts_initialized = False

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.open()
        assert self._conn is not None
        return self._conn

    @property
    def fts_loaded(self) -> bool:
        return self._fts_initialized

    def ensure_fts(self) -> None:
        """Tiered loading: initialize FTS5 index only on first retrieval (build-plan §2)."""
        if self._fts_initialized:
            return
        conn = self._require_conn()
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
              title, body, tokenize = 'porter unicode61'
            )
            """
        )
        conn.commit()
        self._fts_initialized = True

    def get(
        self, key: str, *, allow_stale: bool = False
    ) -> CacheEntry | None:
        conn = self._require_conn()
        now = int(self._clock())
        row = conn.execute(
            """
            SELECT key, source, payload, fetched_at, last_access, ttl, stale_ttl
            FROM cache WHERE key = ?
            """,
            (key,),
        ).fetchone()
        if row is None:
            return None

        fetched_at = int(row["fetched_at"])
        ttl = int(row["ttl"])
        stale_ttl = int(row["stale_ttl"])
        is_fresh = now < fetched_at + ttl
        is_usable_stale = (
            allow_stale and stale_ttl > 0 and now < fetched_at + ttl + stale_ttl
        )
        if not is_fresh and not is_usable_stale:
            return None

        conn.execute("UPDATE cache SET last_access = ? WHERE key = ?", (now, key))
        conn.commit()

        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError:
            conn.execute("DELETE FROM cache WHERE key = ?", (key,))
            conn.commit()
            return None

        return CacheEntry(
            key=row["key"],
            source=row["source"],
            payload=payload,
            fetched_at=fetched_at,
            last_access=now,
            ttl=ttl,
            stale_ttl=stale_ttl,
            stale=not is_fresh,
        )

    def put(
        self,
        key: str,
        source: str,
        payload: Any,
        ttl: int,
        stale_ttl: int = 0,
    ) -> None:
        conn = self._require_conn()
        now = int(self._clock())
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        conn.execute(
            """
            INSERT INTO cache (key, source, payload, fetched_at, last_access, ttl, stale_ttl)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
              source = excluded.source,
              payload = excluded.payload,
              fetched_at = excluded.fetched_at,
              last_access = excluded.last_access,
              ttl = excluded.ttl,
              stale_ttl = excluded.stale_ttl
            """,
            (key, source, encoded, now, now, int(ttl), max(0, int(stale_ttl))),
        )
        conn.commit()
        self.evict_if_needed(now=now)

    def total_payload_bytes(self) -> int:
        conn = self._require_conn()
        row = conn.execute(
            "SELECT COALESCE(SUM(LENGTH(CAST(payload AS BLOB))), 0) AS total FROM cache"
        ).fetchone()
        return int(row["total"]) if row is not None else 0

    def evict_if_needed(self, *, now: int | None = None) -> int:
        """Enforce hard byte cap using LRU by last_access; expired entries evicted first."""
        conn = self._require_conn()
        current_bytes = self.total_payload_bytes()
        if current_bytes <= self.max_bytes:
            return 0

        ts = int(self._clock()) if now is None else now
        evicted = 0

        # Priority buckets (build-plan §7.2):
        # 0: past ttl + stale_ttl (completely dead)
        # 1: past ttl (stale, unexpired stale window)
        # 2: unexpired (evicted only if no expired entries remain)
        rows = conn.execute(
            """
            SELECT key, LENGTH(CAST(payload AS BLOB)) AS sz, fetched_at, last_access, ttl, stale_ttl
            FROM cache
            ORDER BY
              CASE
                WHEN (? >= fetched_at + ttl + stale_ttl) THEN 0
                WHEN (? >= fetched_at + ttl) THEN 1
                ELSE 2
              END ASC,
              last_access ASC,
              fetched_at ASC
            """,
            (ts, ts),
        ).fetchall()

        keys_to_delete: list[str] = []
        for row in rows:
            if current_bytes <= self.max_bytes:
                break
            keys_to_delete.append(row["key"])
            current_bytes -= int(row["sz"])
            evicted += 1

        if keys_to_delete:
            conn.executemany(
                "DELETE FROM cache WHERE key = ?", [(k,) for k in keys_to_delete]
            )
            conn.commit()
        return evicted

    def index_article(self, title: str, body: str) -> None:
        self.ensure_fts()
        conn = self._require_conn()
        conn.execute("DELETE FROM articles_fts WHERE title = ?", (title,))
        conn.execute(
            "INSERT INTO articles_fts (title, body) VALUES (?, ?)",
            (title, body),
        )
        conn.commit()

    def search_articles(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        self.ensure_fts()
        conn = self._require_conn()
        safe_tokens = re.findall(r"[^\W_]+", query, re.UNICODE)
        if not safe_tokens:
            return []
        fts_query = " ".join(f'"{tok}"' for tok in safe_tokens)
        rows = conn.execute(
            """
            SELECT title, body, bm25(articles_fts) AS rank
            FROM articles_fts
            WHERE articles_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        return [
            {"title": r["title"], "body": r["body"], "bm25": float(r["rank"])}
            for r in rows
        ]

    def stats(self) -> dict[str, Any]:
        conn = self._require_conn()
        row = conn.execute(
            """
            SELECT
              COUNT(*) AS entries,
              COALESCE(SUM(LENGTH(CAST(payload AS BLOB))), 0) AS payload_bytes
            FROM cache
            """
        ).fetchone()
        article_count = 0
        if self._fts_initialized:
            arow = conn.execute("SELECT COUNT(*) AS n FROM articles_fts").fetchone()
            article_count = int(arow["n"]) if arow else 0
        return {
            "entries": int(row["entries"]) if row else 0,
            "payload_bytes": int(row["payload_bytes"]) if row else 0,
            "max_bytes": self.max_bytes,
            "fts_loaded": self._fts_initialized,
            "fts_articles": article_count,
            "db_path": str(self.db_path),
        }
