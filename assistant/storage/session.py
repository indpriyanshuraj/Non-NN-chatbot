"""SQLite session dialogue state and explicit-only profile store (build-plan §10)."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from assistant.types import SessionState, TurnRecord

MAX_SESSION_FILES = 10
MAX_FILE_BYTES = 200 * 1024
MAX_SESSION_FILES_TOTAL_BYTES = 500 * 1024


def chunk_document(text: str, *, chunk_lines: int = 12, overlap: int = 2) -> list[tuple[int, int, str]]:
    """Split text into overlapping line-numbered chunks for FTS5 BM25 provenance."""
    lines = text.splitlines()
    if not lines:
        return []
    chunks: list[tuple[int, int, str]] = []
    step = max(1, chunk_lines - overlap)
    idx = 0
    while idx < len(lines):
        end = min(len(lines), idx + chunk_lines)
        body = "\n".join(lines[idx:end]).strip()
        if body:
            chunks.append((idx + 1, end, body))
        if end >= len(lines):
            break
        idx += step
    return chunks


class SessionStore:
    """Stores per-session entities, intent, topic, last 20 turns, and explicit profile facts."""

    def __init__(self, db_path: Path, max_turns: int = 20) -> None:
        self.db_path = Path(db_path)
        self.max_turns = max_turns
        self._conn: sqlite3.Connection | None = None
        self._file_fts_initialized = False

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
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-4096")
        if str(self.db_path) != ":memory:":
            conn.execute("PRAGMA mmap_size=33554432")  # 32 MB shared OS page cache
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
              session_id    TEXT PRIMARY KEY,
              last_entities TEXT NOT NULL DEFAULT '[]',
              last_intent   TEXT NOT NULL DEFAULT '',
              topic         TEXT NOT NULL DEFAULT '[]',
              profile       TEXT NOT NULL DEFAULT '{}',
              vars          TEXT NOT NULL DEFAULT '{}',
              turn_count    INTEGER NOT NULL DEFAULT 0,
              updated_at    INTEGER NOT NULL,
              title         TEXT NOT NULL DEFAULT ''
            )
            """
        )
        # Safe online migrations for existing sessions.sqlite3 databases.
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
        if "title" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN title TEXT NOT NULL DEFAULT ''")
        if "vars" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN vars TEXT NOT NULL DEFAULT '{}'")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS turns (
              id         INTEGER PRIMARY KEY AUTOINCREMENT,
              session_id TEXT NOT NULL,
              role       TEXT NOT NULL,
              text       TEXT NOT NULL,
              intent     TEXT NOT NULL,
              language   TEXT NOT NULL,
              timestamp  INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, id)"
        )
        turn_cols = {row["name"] for row in conn.execute("PRAGMA table_info(turns)")}
        if "turn_id" not in turn_cols:
            conn.execute("ALTER TABLE turns ADD COLUMN turn_id TEXT NOT NULL DEFAULT ''")
        if "parent_id" not in turn_cols:
            conn.execute("ALTER TABLE turns ADD COLUMN parent_id TEXT NOT NULL DEFAULT ''")
        self._backfill_turn_ids(conn)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS session_files (
              id          INTEGER PRIMARY KEY AUTOINCREMENT,
              session_id  TEXT NOT NULL,
              name        TEXT NOT NULL,
              mime        TEXT NOT NULL DEFAULT 'text/plain',
              size        INTEGER NOT NULL DEFAULT 0,
              sha256      TEXT NOT NULL,
              text        TEXT NOT NULL,
              clean_words INTEGER NOT NULL DEFAULT 0,
              extractor   TEXT NOT NULL DEFAULT 'utf8_stdlib',
              created_at  INTEGER NOT NULL,
              UNIQUE(session_id, name)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS session_chunks (
              id          INTEGER PRIMARY KEY AUTOINCREMENT,
              session_id  TEXT NOT NULL,
              file_name   TEXT NOT NULL,
              chunk_index INTEGER NOT NULL,
              start_line  INTEGER NOT NULL,
              end_line    INTEGER NOT NULL,
              body        TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_session_chunks_owner ON session_chunks(session_id, file_name)"
        )
        conn.commit()
        self._conn = conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
            self._file_fts_initialized = False

    def ensure_file_fts(self) -> None:
        """Lazily initialize per-session chunked FTS5 index on first file upload/query."""
        if self._file_fts_initialized:
            return
        conn = self._require_conn()
        conn.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS session_chunks_fts USING fts5(
              session_id UNINDEXED,
              file_name UNINDEXED,
              chunk_index UNINDEXED,
              start_line UNINDEXED,
              end_line UNINDEXED,
              body,
              tokenize = 'porter unicode61'
            )
            """
        )
        conn.commit()
        self._file_fts_initialized = True

    def upsert_file(
        self,
        session_id: str,
        name: str,
        text: str,
        *,
        mime: str = "text/plain",
        size: int | None = None,
        extractor: str = "utf8_stdlib",
    ) -> dict[str, Any]:
        """Persist an uploaded file for a session and index overlapping line-numbered chunks in FTS5."""
        clean_name = Path(str(name).replace("\\", "/")).name[:120].strip()
        if not clean_name:
            raise ValueError("Invalid filename.")
        byte_len = int(size) if size is not None else len(text.encode("utf-8"))
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError(f"{clean_name} exceeds {MAX_FILE_BYTES // 1024} KB per-file limit.")

        conn = self._require_conn()
        existing_rows = conn.execute(
            "SELECT name, LENGTH(CAST(text AS BLOB)) AS bsz FROM session_files WHERE session_id = ?",
            (session_id,),
        ).fetchall()
        other_count = sum(1 for r in existing_rows if r["name"] != clean_name)
        other_bytes = sum(int(r["bsz"] or 0) for r in existing_rows if r["name"] != clean_name)
        if other_count >= MAX_SESSION_FILES:
            raise ValueError(f"Maximum {MAX_SESSION_FILES} persisted files per session.")
        if other_bytes + len(text.encode("utf-8")) > MAX_SESSION_FILES_TOTAL_BYTES:
            raise ValueError(f"Total persisted session files exceed {MAX_SESSION_FILES_TOTAL_BYTES // 1024} KB limit.")

        now = int(time.time())
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        words = len(text.split())
        conn.execute(
            """
            INSERT INTO session_files (session_id, name, mime, size, sha256, text, clean_words, extractor, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id, name) DO UPDATE SET
              mime = excluded.mime,
              size = excluded.size,
              sha256 = excluded.sha256,
              text = excluded.text,
              clean_words = excluded.clean_words,
              extractor = excluded.extractor,
              created_at = excluded.created_at
            """,
            (session_id, clean_name, mime[:80], byte_len, sha, text, words, extractor[:40], now),
        )
        # Re-index chunks + FTS5 rows cleanly for this (session_id, file_name).
        self.ensure_file_fts()
        conn.execute(
            "DELETE FROM session_chunks WHERE session_id = ? AND file_name = ?",
            (session_id, clean_name),
        )
        conn.execute(
            "DELETE FROM session_chunks_fts WHERE session_id = ? AND file_name = ?",
            (session_id, clean_name),
        )
        chunks = chunk_document(text)
        for ci, (s_line, e_line, body) in enumerate(chunks, start=1):
            conn.execute(
                """
                INSERT INTO session_chunks (session_id, file_name, chunk_index, start_line, end_line, body)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, clean_name, ci, s_line, e_line, body),
            )
            conn.execute(
                """
                INSERT INTO session_chunks_fts (session_id, file_name, chunk_index, start_line, end_line, body)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, clean_name, ci, s_line, e_line, body),
            )
        conn.commit()
        return {
            "name": clean_name,
            "mime": mime[:80],
            "size": byte_len,
            "sha256": sha,
            "clean_words": words,
            "chunk_count": len(chunks),
            "extractor": extractor[:40],
            "created_at": now,
        }

    def list_files(self, session_id: str, *, include_text: bool = False) -> list[dict[str, Any]]:
        conn = self._require_conn()
        cols = (
            "f.name, f.mime, f.size, f.sha256, f.clean_words, f.extractor, f.created_at, f.text"
            if include_text
            else "f.name, f.mime, f.size, f.sha256, f.clean_words, f.extractor, f.created_at"
        )
        rows = conn.execute(
            f"""
            SELECT {cols},
                   (SELECT COUNT(*) FROM session_chunks c
                    WHERE c.session_id = f.session_id AND c.file_name = f.name) AS chunk_count
            FROM session_files f
            WHERE f.session_id = ?
            ORDER BY f.created_at ASC, f.name ASC
            """,
            (session_id,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item: dict[str, Any] = {
                "name": r["name"],
                "mime": r["mime"],
                "size": int(r["size"]),
                "sha256": r["sha256"],
                "clean_words": int(r["clean_words"]),
                "chunk_count": int(r["chunk_count"]),
                "extractor": r["extractor"],
                "created_at": int(r["created_at"]),
            }
            if include_text:
                item["text"] = r["text"]
            out.append(item)
        return out

    def get_file(self, session_id: str, name: str) -> dict[str, Any] | None:
        conn = self._require_conn()
        row = conn.execute(
            "SELECT name, mime, size, sha256, text, clean_words, extractor, created_at FROM session_files WHERE session_id = ? AND name = ?",
            (session_id, name),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def delete_file(self, session_id: str, name: str) -> bool:
        conn = self._require_conn()
        cur = conn.execute(
            "DELETE FROM session_files WHERE session_id = ? AND name = ?",
            (session_id, name),
        )
        conn.execute(
            "DELETE FROM session_chunks WHERE session_id = ? AND file_name = ?",
            (session_id, name),
        )
        if self._file_fts_initialized:
            conn.execute(
                "DELETE FROM session_chunks_fts WHERE session_id = ? AND file_name = ?",
                (session_id, name),
            )
        else:
            has_fts = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_chunks_fts'"
            ).fetchone()
            if has_fts is not None:
                conn.execute(
                    "DELETE FROM session_chunks_fts WHERE session_id = ? AND file_name = ?",
                    (session_id, name),
                )
        conn.commit()
        return cur.rowcount > 0

    def search_file_chunks(
        self,
        session_id: str,
        query: str,
        *,
        file_names: list[str] | None = None,
        limit: int = 6,
    ) -> list[dict[str, Any]]:
        """BM25 search over persisted chunked files scoped strictly to session_id."""
        tokens = [t for t in re.findall(r"[^\W_]+", query, re.UNICODE) if len(t) >= 2]
        if not tokens:
            return []
        self.ensure_file_fts()
        conn = self._require_conn()
        fts_query = " OR ".join(f'"{t}"' for t in tokens[:16])
        params: list[Any] = [fts_query, session_id]
        name_clause = ""
        if file_names:
            placeholders = ", ".join("?" for _ in file_names)
            name_clause = f"AND file_name IN ({placeholders})"
            params.extend(file_names)
        params.append(max(1, min(20, limit)))
        rows = conn.execute(
            f"""
            SELECT file_name, chunk_index, start_line, end_line, body, bm25(session_chunks_fts) AS rank
            FROM session_chunks_fts
            WHERE session_chunks_fts MATCH ?
              AND session_id = ?
              {name_clause}
            ORDER BY rank ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [
            {
                "file_name": r["file_name"],
                "chunk_index": int(r["chunk_index"]),
                "start_line": int(r["start_line"]),
                "end_line": int(r["end_line"]),
                "body": r["body"],
                "bm25": float(r["rank"]),
            }
            for r in rows
        ]

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.open()
        assert self._conn is not None
        return self._conn

    def _backfill_turn_ids(self, conn: sqlite3.Connection) -> None:
        """Give older turns a stable id and chain them, so forks work on old chats."""
        rows = conn.execute(
            "SELECT id, session_id FROM turns WHERE turn_id = '' ORDER BY session_id, id"
        ).fetchall()
        if not rows:
            return
        last_by_session: dict[str, str] = {}
        for row in conn.execute(
            "SELECT session_id, turn_id FROM turns WHERE turn_id != '' ORDER BY id"
        ).fetchall():
            last_by_session[row["session_id"]] = row["turn_id"]
        for row in rows:
            new_id = uuid.uuid4().hex[:16]
            parent = last_by_session.get(row["session_id"], "")
            conn.execute(
                "UPDATE turns SET turn_id = ?, parent_id = ? WHERE id = ?",
                (new_id, parent, row["id"]),
            )
            last_by_session[row["session_id"]] = new_id
        conn.commit()

    def load(self, session_id: str) -> SessionState:
        conn = self._require_conn()
        row = conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return SessionState(session_id=session_id)

        turn_rows = conn.execute(
            """
            SELECT role, text, intent, language, timestamp, turn_id, parent_id
            FROM (
              SELECT id, role, text, intent, language, timestamp, turn_id, parent_id
              FROM turns WHERE session_id = ?
              ORDER BY id DESC LIMIT ?
            )
            ORDER BY id ASC
            """,
            (session_id, self.max_turns),
        ).fetchall()
        turns = [
            TurnRecord(
                role=r["role"],
                text=r["text"],
                intent=r["intent"],
                language=r["language"],
                timestamp=int(r["timestamp"]),
                turn_id=r["turn_id"] or "",
                parent_id=r["parent_id"] or "",
            )
            for r in turn_rows
        ]
        return SessionState(
            session_id=session_id,
            last_entities=json.loads(row["last_entities"]),
            last_intent=row["last_intent"],
            topic=json.loads(row["topic"]),
            turns=turns,
            profile=json.loads(row["profile"]),
            vars=json.loads(row["vars"]) if "vars" in row.keys() and row["vars"] else {},
            turn_count=int(row["turn_count"]),
        )

    def save_state(self, state: SessionState) -> None:
        conn = self._require_conn()
        now = int(time.time())
        conn.execute(
            """
            INSERT INTO sessions (session_id, last_entities, last_intent, topic, profile, vars, turn_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
              last_entities = excluded.last_entities,
              last_intent = excluded.last_intent,
              topic = excluded.topic,
              profile = excluded.profile,
              vars = excluded.vars,
              turn_count = excluded.turn_count,
              updated_at = excluded.updated_at
            """,
            (
                state.session_id,
                json.dumps(state.last_entities, ensure_ascii=False),
                state.last_intent,
                json.dumps(state.topic, ensure_ascii=False),
                json.dumps(state.profile, ensure_ascii=False),
                json.dumps(state.vars, ensure_ascii=False),
                state.turn_count,
                now,
            ),
        )
        conn.commit()

    def list_sessions(self, limit: int = 50, query: str | None = None) -> list[dict[str, Any]]:
        """Most recently updated sessions, newest first, with a short preview."""
        conn = self._require_conn()
        sql = """
            SELECT s.session_id, s.title, s.turn_count, s.updated_at,
                   (SELECT text FROM turns t WHERE t.session_id = s.session_id
                     ORDER BY t.id DESC LIMIT 1) AS preview
            FROM sessions s
        """
        params: list[Any] = []
        if query:
            like = f"%{query.strip()}%"
            sql += """
            WHERE s.title LIKE ? OR EXISTS (
              SELECT 1 FROM turns t WHERE t.session_id = s.session_id AND t.text LIKE ?
            )
            """
            params += [like, like]
        sql += " ORDER BY s.updated_at DESC LIMIT ?"
        params.append(max(1, min(200, limit)))
        rows = conn.execute(sql, params).fetchall()
        return [
            {
                "session_id": row["session_id"],
                "title": row["title"] or "",
                "turn_count": row["turn_count"] or 0,
                "updated_at": row["updated_at"] or 0,
                "preview": (row["preview"] or "")[:120],
            }
            for row in rows
        ]

    def set_title(self, session_id: str, title: str) -> str:
        """Rename a session (used by the sidebar and the auto-title rule)."""
        conn = self._require_conn()
        clean = " ".join(str(title).split())[:80]
        conn.execute(
            "UPDATE sessions SET title = ?, updated_at = ? WHERE session_id = ?",
            (clean, int(time.time()), session_id),
        )
        conn.commit()
        return clean

    def get_title(self, session_id: str) -> str:
        conn = self._require_conn()
        row = conn.execute(
            "SELECT title FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return (row["title"] or "") if row else ""

    def set_var(self, session_id: str, key: str, value: str) -> SessionState:
        """Persist a session math variable (e.g. a = 190, ans = 200)."""
        state = self.load(session_id)
        state.vars[key] = str(value)
        # Keep bounded (last 40 vars).
        if len(state.vars) > 40:
            oldest = next(iter(state.vars))
            state.vars.pop(oldest, None)
        self.save_state(state)
        return state

    def delete_var(self, session_id: str, key: str) -> SessionState:
        state = self.load(session_id)
        state.vars.pop(key, None)
        self.save_state(state)
        return state

    def clear_vars(self, session_id: str) -> SessionState:
        state = self.load(session_id)
        state.vars = {}
        self.save_state(state)
        return state

    def append_turn(
        self,
        state: SessionState,
        role: str,
        text: str,
        intent: str,
        language: str,
    ) -> None:
        conn = self._require_conn()
        now = int(time.time())

        parent_row = conn.execute(
            "SELECT turn_id FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT 1",
            (state.session_id,),
        ).fetchone()
        parent_id = (parent_row["turn_id"] or "") if parent_row is not None else ""
        turn_id = uuid.uuid4().hex[:16]
        conn.execute(
            """
            INSERT INTO turns (session_id, role, text, intent, language, timestamp, turn_id, parent_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (state.session_id, role, text, intent, language, now, turn_id, parent_id),
        )
        record = TurnRecord(
            role=role, text=text, intent=intent, language=language, timestamp=now,
            turn_id=turn_id, parent_id=parent_id,
        )
        state.turns.append(record)
        if len(state.turns) > self.max_turns:
            state.turns = state.turns[-self.max_turns :]
        if role == "user":
            state.turn_count += 1
        # Prune older persisted turns beyond retention limit.
        conn.execute(
            """
            DELETE FROM turns
            WHERE session_id = ? AND id NOT IN (
              SELECT id FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT ?
            )
            """,
            (state.session_id, state.session_id, self.max_turns),
        )
        conn.commit()
        self.save_state(state)
        if role == "user" and not self.get_title(state.session_id).strip():
            self.set_title(state.session_id, " ".join(str(text).split())[:60])

    def fork_session(self, session_id: str, from_turn_id: str | None = None) -> dict[str, Any]:
        """Copy a chat (or the part up to a turn) into a new session — Aira-style branch."""
        conn = self._require_conn()
        source_rows = conn.execute(
            "SELECT id, role, text, intent, language, timestamp, turn_id FROM turns WHERE session_id = ? ORDER BY id ASC",
            (session_id,),
        ).fetchall()
        if from_turn_id:
            cut = next((i for i, r in enumerate(source_rows) if r["turn_id"] == from_turn_id), None)
            if cut is None:
                raise ValueError("Unknown turn_id for this session")
            source_rows = source_rows[: cut + 1]
        if not source_rows:
            raise ValueError("Nothing to fork: the session has no turns yet")

        new_id = uuid.uuid4().hex[:12]
        parent_turn = ""
        now = int(time.time())
        for row in source_rows:
            new_turn_id = uuid.uuid4().hex[:16]
            conn.execute(
                """
                INSERT INTO turns (session_id, role, text, intent, language, timestamp, turn_id, parent_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (new_id, row["role"], row["text"], row["intent"], row["language"], row["timestamp"], new_turn_id, parent_turn),
            )
            parent_turn = new_turn_id

        title = self.get_title(session_id) or session_id
        fork_title = f"{title} (fork)"[:80]
        user_turns = sum(1 for r in source_rows if r["role"] == "user")
        source_row = conn.execute(
            "SELECT profile FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        profile_json = source_row["profile"] if source_row is not None else "{}"
        conn.execute(
            """
            INSERT INTO sessions (session_id, last_entities, last_intent, topic, profile, turn_count, updated_at, title)
            VALUES (?, '[]', '', '[]', ?, ?, ?, ?)
            """,
            (new_id, profile_json or "{}", user_turns, now, fork_title),
        )
        conn.commit()
        return {"session_id": new_id, "title": fork_title, "turn_count": user_turns, "forked_from": session_id}

    def truncate_after(self, session_id: str, turn_id: str) -> int:
        """Drop a turn and everything after it, so the chat can be edited and resent."""
        conn = self._require_conn()
        row = conn.execute(
            "SELECT id FROM turns WHERE session_id = ? AND turn_id = ?", (session_id, turn_id)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown turn_id for this session")
        cur = conn.execute(
            "DELETE FROM turns WHERE session_id = ? AND id >= ?", (session_id, row["id"])
        )
        conn.execute("UPDATE sessions SET updated_at = ? WHERE session_id = ?", (int(time.time()), session_id))
        conn.commit()
        return int(cur.rowcount or 0)

    def set_profile_fact(self, session_id: str, key: str, value: str) -> SessionState:
        """Record an explicitly stated user profile fact (never inferred)."""
        state = self.load(session_id)
        state.profile[key] = value
        self.save_state(state)
        return state

    def delete_profile_fact(self, session_id: str, key: str) -> SessionState:
        """Remove one explicitly stated profile fact."""
        state = self.load(session_id)
        state.profile.pop(key, None)
        self.save_state(state)
        return state

    def prune(self, *, max_sessions: int = 200, max_age_days: int = 90) -> int:
        """Drop the oldest sessions beyond the cap or older than the age limit."""
        conn = self._require_conn()
        now = int(time.time())
        cutoff = now - int(max_age_days * 86400)
        keep = conn.execute(
            """
            SELECT session_id FROM sessions
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (max(1, max_sessions),),
        ).fetchall()
        keep_ids = {row["session_id"] for row in keep}
        rows = conn.execute("SELECT session_id, updated_at FROM sessions").fetchall()
        doomed = [
            row["session_id"]
            for row in rows
            if row["session_id"] not in keep_ids or int(row["updated_at"] or 0) < cutoff
        ]
        for session_id in doomed:
            self.clear(session_id)
        conn.execute("PRAGMA optimize")
        conn.commit()
        return len(doomed)

    def clear(self, session_id: str) -> None:
        conn = self._require_conn()
        conn.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM session_files WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM session_chunks WHERE session_id = ?", (session_id,))
        has_fts = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_chunks_fts'"
        ).fetchone()
        if has_fts is not None:
            conn.execute("DELETE FROM session_chunks_fts WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.commit()
