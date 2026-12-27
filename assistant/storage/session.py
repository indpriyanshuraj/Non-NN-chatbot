"""SQLite session dialogue state and explicit-only profile store (build-plan §10)."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from assistant.types import SessionState, TurnRecord


class SessionStore:
    """Stores per-session entities, intent, topic, last 20 turns, and explicit profile facts."""

    def __init__(self, db_path: Path, max_turns: int = 20) -> None:
        self.db_path = Path(db_path)
        self.max_turns = max_turns
        self._conn: sqlite3.Connection | None = None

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
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
              session_id    TEXT PRIMARY KEY,
              last_entities TEXT NOT NULL DEFAULT '[]',
              last_intent   TEXT NOT NULL DEFAULT '',
              topic         TEXT NOT NULL DEFAULT '[]',
              profile       TEXT NOT NULL DEFAULT '{}',
              turn_count    INTEGER NOT NULL DEFAULT 0,
              updated_at    INTEGER NOT NULL
            )
            """
        )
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
        conn.commit()
        self._conn = conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.open()
        assert self._conn is not None
        return self._conn

    def load(self, session_id: str) -> SessionState:
        conn = self._require_conn()
        row = conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return SessionState(session_id=session_id)

        turn_rows = conn.execute(
            """
            SELECT role, text, intent, language, timestamp
            FROM (
              SELECT id, role, text, intent, language, timestamp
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
            turn_count=int(row["turn_count"]),
        )

    def save_state(self, state: SessionState) -> None:
        conn = self._require_conn()
        now = int(time.time())
        conn.execute(
            """
            INSERT INTO sessions (session_id, last_entities, last_intent, topic, profile, turn_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
              last_entities = excluded.last_entities,
              last_intent = excluded.last_intent,
              topic = excluded.topic,
              profile = excluded.profile,
              turn_count = excluded.turn_count,
              updated_at = excluded.updated_at
            """,
            (
                state.session_id,
                json.dumps(state.last_entities, ensure_ascii=False),
                state.last_intent,
                json.dumps(state.topic, ensure_ascii=False),
                json.dumps(state.profile, ensure_ascii=False),
                state.turn_count,
                now,
            ),
        )
        conn.commit()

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
        conn.execute(
            """
            INSERT INTO turns (session_id, role, text, intent, language, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (state.session_id, role, text, intent, language, now),
        )
        record = TurnRecord(
            role=role, text=text, intent=intent, language=language, timestamp=now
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

    def set_profile_fact(self, session_id: str, key: str, value: str) -> SessionState:
        """Record an explicitly stated user profile fact (never inferred)."""
        state = self.load(session_id)
        state.profile[key] = value
        self.save_state(state)
        return state

    def clear(self, session_id: str) -> None:
        conn = self._require_conn()
        conn.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.commit()
