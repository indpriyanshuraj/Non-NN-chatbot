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
            existing_future, waiters = existing
            waiters[0] += 1
            return await asyncio.shield(existing_future)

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
        self.hits = 0
        self.misses = 0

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
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-8192")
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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS query_log (
              id          INTEGER PRIMARY KEY AUTOINCREMENT,
              query_norm  TEXT NOT NULL,
              query_raw   TEXT NOT NULL,
              route_class TEXT NOT NULL,
              source      TEXT NOT NULL,
              confidence  REAL NOT NULL,
              elapsed_ms  REAL NOT NULL,
              created_at  INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS case_base (
              key             TEXT PRIMARY KEY,
              canonical_query TEXT NOT NULL,
              route_class     TEXT NOT NULL,
              answer          TEXT NOT NULL,
              citations_json  TEXT NOT NULL DEFAULT '[]',
              confidence      REAL NOT NULL,
              hits            INTEGER NOT NULL DEFAULT 1,
              updated_at      INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS article_sections (
              title       TEXT NOT NULL,
              section_idx INTEGER NOT NULL,
              heading     TEXT NOT NULL,
              url         TEXT NOT NULL DEFAULT '',
              body        TEXT NOT NULL,
              updated_at  INTEGER NOT NULL,
              last_access INTEGER NOT NULL,
              PRIMARY KEY (title, section_idx)
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_article_sections_access ON article_sections(last_access)"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS feedback_log (
              id            INTEGER PRIMARY KEY AUTOINCREMENT,
              session_id    TEXT NOT NULL,
              signal        TEXT NOT NULL,
              source        TEXT NOT NULL DEFAULT '',
              route_class   TEXT NOT NULL DEFAULT '',
              query_preview TEXT NOT NULL DEFAULT '',
              created_at    INTEGER NOT NULL
            )
            """
        )
        conn.commit()
        self._conn = conn
        self._sections_fts_initialized = False

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._fts_initialized = False
            self._sections_fts_initialized = False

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
            self.misses += 1
            return None

        fetched_at = int(row["fetched_at"])
        ttl = int(row["ttl"])
        stale_ttl = int(row["stale_ttl"])
        is_fresh = now < fetched_at + ttl
        is_usable_stale = (
            allow_stale and stale_ttl > 0 and now < fetched_at + ttl + stale_ttl
        )
        if not is_fresh and not is_usable_stale:
            self.misses += 1
            return None

        self.hits += 1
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
        """Enforce hard byte cap using LRU; evict stale section bodies before lead cache summaries."""
        conn = self._require_conn()
        sec_row = conn.execute(
            "SELECT COALESCE(SUM(LENGTH(CAST(body AS BLOB))), 0) AS b FROM article_sections"
        ).fetchone()
        section_bytes = int(sec_row["b"]) if sec_row else 0
        current_bytes = self.total_payload_bytes() + section_bytes
        if current_bytes <= self.max_bytes:
            return 0

        ts = int(self._clock()) if now is None else now
        evicted = 0

        # Priority 0: evict oldest article_sections first so lead cache summaries stay warm.
        sec_rows = conn.execute(
            """
            SELECT title, section_idx, LENGTH(CAST(body AS BLOB)) AS sz
            FROM article_sections
            ORDER BY last_access ASC, updated_at ASC
            """
        ).fetchall()
        sec_to_delete: list[tuple[str, int]] = []
        for srow in sec_rows:
            if current_bytes <= self.max_bytes:
                break
            sec_to_delete.append((str(srow["title"]), int(srow["section_idx"])))
            current_bytes -= int(srow["sz"])
            evicted += 1
        if sec_to_delete:
            conn.executemany(
                "DELETE FROM article_sections WHERE title = ? AND section_idx = ?",
                sec_to_delete,
            )
            if self._sections_fts_initialized:
                conn.executemany(
                    "DELETE FROM article_sections_fts WHERE title = ? AND section_idx = ?",
                    [(t, str(idx)) for t, idx in sec_to_delete],
                )
            conn.commit()
        if current_bytes <= self.max_bytes:
            return evicted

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

    def ensure_sections_fts(self) -> None:
        if getattr(self, "_sections_fts_initialized", False):
            return
        conn = self._require_conn()
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS article_sections_fts USING fts5(
              title UNINDEXED,
              section_idx UNINDEXED,
              heading,
              body,
              tokenize = 'porter unicode61'
            )
            """
        )
        conn.commit()
        self._sections_fts_initialized = True

    def index_article_sections(
        self,
        title: str,
        sections: list[tuple[int, str, str]],
        *,
        url: str = "",
    ) -> int:
        """Persist and FTS5-index article sections [(section_idx, heading, body)]."""
        clean_title = title.strip()
        if not clean_title or not sections:
            return 0
        self.ensure_sections_fts()
        conn = self._require_conn()
        now = int(self._clock())
        written = 0
        for idx, heading, body in sections:
            clean_body = (body or "").strip()
            clean_head = (heading or "Overview").strip()[:160]
            if not clean_body:
                continue
            conn.execute(
                """
                INSERT INTO article_sections (title, section_idx, heading, url, body, updated_at, last_access)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(title, section_idx) DO UPDATE SET
                  heading = excluded.heading,
                  url = CASE WHEN excluded.url != '' THEN excluded.url ELSE article_sections.url END,
                  body = excluded.body,
                  updated_at = excluded.updated_at,
                  last_access = excluded.last_access
                """,
                (clean_title, int(idx), clean_head, url, clean_body, now, now),
            )
            conn.execute(
                "DELETE FROM article_sections_fts WHERE title = ? AND section_idx = ?",
                (clean_title, str(int(idx))),
            )
            conn.execute(
                "INSERT INTO article_sections_fts (title, section_idx, heading, body) VALUES (?, ?, ?, ?)",
                (clean_title, str(int(idx)), clean_head, clean_body),
            )
            written += 1
        conn.commit()
        return written

    def list_article_headings(self, title: str) -> list[str]:
        conn = self._require_conn()
        rows = conn.execute(
            "SELECT heading FROM article_sections WHERE LOWER(title) = LOWER(?) ORDER BY section_idx ASC",
            (title.strip(),),
        ).fetchall()
        return [str(r["heading"]) for r in rows]

    def search_article_sections(
        self,
        query: str,
        *,
        title: str | None = None,
        headings: list[str] | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """BM25 search across cached article_sections, optionally scoped to title/headings."""
        conn = self._require_conn()
        now = int(self._clock())
        self.ensure_sections_fts()
        if title and headings:
            lower_heads = [h.strip().casefold() for h in headings if h.strip()]
            placeholders = ", ".join("?" for _ in lower_heads)
            rows = conn.execute(
                f"""
                SELECT title, section_idx, heading, url, body
                FROM article_sections
                WHERE LOWER(title) = LOWER(?) AND LOWER(heading) IN ({placeholders})
                ORDER BY section_idx ASC
                LIMIT ?
                """,
                [title.strip(), *lower_heads, max(1, limit)],
            ).fetchall()
            if rows:
                for r in rows:
                    conn.execute(
                        "UPDATE article_sections SET last_access = ? WHERE title = ? AND section_idx = ?",
                        (now, r["title"], r["section_idx"]),
                    )
                conn.commit()
                return [
                    {
                        "title": str(r["title"]),
                        "section_idx": int(r["section_idx"]),
                        "heading": str(r["heading"]),
                        "url": str(r["url"] or ""),
                        "body": str(r["body"]),
                        "bm25": -10.0,
                    }
                    for r in rows
                ]

        tokens = [t for t in re.findall(r"[^\W_]+", query, re.UNICODE) if len(t) >= 2]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:16])
        params: list[Any] = [fts_query]
        title_clause = ""
        if title:
            title_clause = "AND LOWER(f.title) = LOWER(?)"
            params.append(title.strip())
        params.append(max(1, min(20, limit)))
        try:
            rows = conn.execute(
                f"""
                SELECT s.title, s.section_idx, s.heading, s.url, s.body,
                       bm25(article_sections_fts) AS rank
                FROM article_sections_fts f
                JOIN article_sections s
                  ON s.title = f.title AND CAST(s.section_idx AS TEXT) = f.section_idx
                WHERE article_sections_fts MATCH ?
                  {title_clause}
                ORDER BY rank ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        for r in rows:
            conn.execute(
                "UPDATE article_sections SET last_access = ? WHERE title = ? AND section_idx = ?",
                (now, r["title"], r["section_idx"]),
            )
        if rows:
            conn.commit()
        return [
            {
                "title": str(r["title"]),
                "section_idx": int(r["section_idx"]),
                "heading": str(r["heading"]),
                "url": str(r["url"] or ""),
                "body": str(r["body"]),
                "bm25": float(r["rank"]),
            }
            for r in rows
        ]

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
            (fts_query, max(limit * 3, 12)),
        ).fetchall()
        cand = [
            {"title": r["title"], "body": r["body"], "bm25": float(r["rank"])}
            for r in rows
        ]
        # Tier 1 fallback: OR query ONLY over informative content tokens when strict AND misses.
        if len(cand) < limit and len(safe_tokens) >= 2:
            from assistant.pipeline.ir_v2 import _STOP as _IR_STOP

            content_toks = [t for t in safe_tokens if len(t) >= 3 and t.casefold() not in _IR_STOP]
            if len(content_toks) >= 2:
                or_query = " OR ".join(f'"{tok}"' for tok in content_toks[:8])
                or_rows = conn.execute(
                    """
                    SELECT title, body, bm25(articles_fts) AS rank
                    FROM articles_fts
                    WHERE articles_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (or_query, max(limit * 3, 15)),
                ).fetchall()
                seen_titles = {c["title"] for c in cand}
                min_hits = max(2, (len(content_toks) + 1) // 2)
                for r in or_rows:
                    if r["title"] in seen_titles:
                        continue
                    hay_l = f"{r['title']} {r['body']}".casefold()
                    hit_n = sum(1 for t in content_toks if t.casefold() in hay_l)
                    if hit_n >= min_hits:
                        cand.append({"title": r["title"], "body": r["body"], "bm25": float(r["rank"])})
                        seen_titles.add(r["title"])
        # Tier 1 typo fallback: strict title char 3-5 gram similarity over up to 200 cached articles
        # (never returns random noise for code/gibberish like `__import__('os')`).
        if not cand and not re.search(r"[(){};=<>\[\]]", query):
            from assistant.pipeline.ir_v2 import char_ngrams, _cosine_counter

            all_rows = conn.execute(
                "SELECT title, body FROM articles_fts LIMIT 200"
            ).fetchall()
            q_ng = {k: float(v) for k, v in char_ngrams(query).items()}
            typo_hits: list[tuple[float, dict[str, Any]]] = []
            for r in all_rows:
                t_ng = {k: float(v) for k, v in char_ngrams(str(r["title"])).items()}
                sim = _cosine_counter(q_ng, t_ng)
                if sim >= 0.34:
                    typo_hits.append((sim, {"title": r["title"], "body": r["body"], "bm25": 0.0}))
            typo_hits.sort(key=lambda pair: -pair[0])
            cand = [row for _, row in typo_hits[: max(limit * 2, 6)]]
        if len(cand) > 1:
            try:
                from assistant.pipeline.ir_v2 import score_and_rank_rows

                ranked = score_and_rank_rows(query, cand, doc_id_fn=lambda r: str(r["title"]))
                return [sd.row for sd in ranked[:limit]]
            except Exception:
                pass
        return cand[:limit]

    def log_feedback(
        self,
        session_id: str,
        signal: str,
        *,
        source: str = "",
        route_class: str = "",
        query_preview: str = "",
    ) -> None:
        """Record passive local feedback (positive, negative, chip_click); bounded to 2,000 rows."""
        conn = self._require_conn()
        now = int(self._clock())
        conn.execute(
            """
            INSERT INTO feedback_log (session_id, signal, source, route_class, query_preview, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (session_id[:64], signal[:32], source[:64], route_class[:32], query_preview[:140], now),
        )
        conn.execute(
            """
            DELETE FROM feedback_log
            WHERE id NOT IN (SELECT id FROM feedback_log ORDER BY id DESC LIMIT 2000)
            """
        )
        conn.commit()

    def feedback_summary(self) -> dict[str, dict[str, int]]:
        """Aggregate local positive/negative/chip_click counts grouped by route_class."""
        conn = self._require_conn()
        rows = conn.execute(
            """
            SELECT route_class, signal, COUNT(*) AS c
            FROM feedback_log
            GROUP BY route_class, signal
            """
        ).fetchall()
        out: dict[str, dict[str, int]] = {}
        for r in rows:
            rc = str(r["route_class"] or "unknown")
            sig = str(r["signal"])
            out.setdefault(rc, {})[sig] = int(r["c"])
        return out

    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return round(self.hits / total, 4) if total else 0.0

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
        qrow = conn.execute("SELECT COUNT(*) AS n FROM query_log").fetchone()
        crow = conn.execute("SELECT COUNT(*) AS n FROM case_base").fetchone()
        return {
            "entries": int(row["entries"]) if row else 0,
            "payload_bytes": int(row["payload_bytes"]) if row else 0,
            "max_bytes": self.max_bytes,
            "fts_loaded": self._fts_initialized,
            "fts_articles": article_count,
            "query_log_entries": int(qrow["n"]) if qrow else 0,
            "case_base_entries": int(crow["n"]) if crow else 0,
            "db_path": str(self.db_path),
        }

    def log_query(
        self,
        query_raw: str,
        route_class: str,
        source: str,
        confidence: float,
        elapsed_ms: float,
    ) -> None:
        conn = self._require_conn()
        now = int(self._clock())
        conn.execute(
            """
            INSERT INTO query_log (query_norm, query_raw, route_class, source, confidence, elapsed_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                canonicalize_query(query_raw),
                query_raw[:500],
                route_class,
                source,
                float(confidence),
                float(elapsed_ms),
                now,
            ),
        )
        # Keep query log bounded (last 2,000 rows).
        conn.execute(
            """
            DELETE FROM query_log
            WHERE id NOT IN (SELECT id FROM query_log ORDER BY id DESC LIMIT 2000)
            """
        )
        conn.commit()

    def store_case(
        self,
        query: str,
        route_class: str,
        answer: str,
        citations: list[dict[str, Any]],
        confidence: float,
    ) -> None:
        """Persist high-confidence static Q/A pairs for fast case-based reuse."""
        if confidence < 0.85 or route_class not in {"factoid", "definition", "comparison"}:
            return
        conn = self._require_conn()
        now = int(self._clock())
        canon = canonicalize_query(query)
        key = hashlib.sha256(f"case\0{route_class}\0{canon}".encode("utf-8")).hexdigest()
        conn.execute(
            """
            INSERT INTO case_base (key, canonical_query, route_class, answer, citations_json, confidence, hits, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(key) DO UPDATE SET
              answer = excluded.answer,
              citations_json = excluded.citations_json,
              confidence = excluded.confidence,
              hits = case_base.hits + 1,
              updated_at = excluded.updated_at
            """,
            (
                key,
                canon,
                route_class,
                answer,
                json.dumps(citations, ensure_ascii=False, separators=(",", ":")),
                float(confidence),
                now,
            ),
        )
        conn.execute(
            """
            DELETE FROM case_base
            WHERE key NOT IN (SELECT key FROM case_base ORDER BY updated_at DESC LIMIT 500)
            """
        )
        conn.commit()

    def lookup_case(self, query: str, route_class: str, *, max_age_seconds: int = 7 * 86_400) -> dict[str, Any] | None:
        if route_class not in {"factoid", "definition", "comparison"}:
            return None
        conn = self._require_conn()
        now = int(self._clock())
        canon = canonicalize_query(query)
        key = hashlib.sha256(f"case\0{route_class}\0{canon}".encode("utf-8")).hexdigest()
        row = conn.execute(
            "SELECT * FROM case_base WHERE key = ?", (key,)
        ).fetchone()
        if row is None or now - int(row["updated_at"]) > max_age_seconds:
            return None
        conn.execute("UPDATE case_base SET hits = hits + 1 WHERE key = ?", (key,))
        conn.commit()
        return {
            "answer": row["answer"],
            "citations": json.loads(row["citations_json"]),
            "confidence": float(row["confidence"]),
            "hits": int(row["hits"]) + 1,
        }

    def purge_expired(self) -> int:
        """Delete entries strictly past ttl + stale_ttl."""
        conn = self._require_conn()
        now = int(self._clock())
        cur = conn.execute(
            "DELETE FROM cache WHERE ? >= fetched_at + ttl + stale_ttl", (now,)
        )
        conn.commit()
        return cur.rowcount

    def renew_popular_entries(self, *, within_seconds: int = 600, limit: int = 5) -> int:
        """Refresh the fetched_at of popular entries that are about to expire.

        The cache row does not store the original request parameters, so this
        renews the freshness window instead of re-fetching. It keeps hot entries
        alive between the periodic refreshes without a network call.
        """
        entries = self.popular_expiring_entries(within_seconds=within_seconds, limit=limit)
        if not entries:
            return 0
        conn = self._require_conn()
        now = int(self._clock())
        for entry in entries:
            conn.execute(
                "UPDATE cache SET fetched_at = ?, last_access = ? WHERE key = ?",
                (now, now, entry["key"]),
            )
        conn.commit()
        return len(entries)

    def popular_expiring_entries(self, *, within_seconds: int = 600, limit: int = 10) -> list[dict[str, Any]]:
        """Identify recently accessed entries approaching/past TTL for background refresh."""
        conn = self._require_conn()
        now = int(self._clock())
        rows = conn.execute(
            """
            SELECT key, source, fetched_at, last_access, ttl, stale_ttl
            FROM cache
            WHERE (? + ?) >= (fetched_at + ttl)
              AND source IN ('wikipedia_summary', 'wikipedia_extract', 'wikidata', 'open_meteo')
            ORDER BY last_access DESC
            LIMIT ?
            """,
            (now, int(within_seconds), max(1, min(50, limit))),
        ).fetchall()
        return [dict(r) for r in rows]
