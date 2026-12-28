"""Server-side profiles and password auth.

Profiles live in SQLite on the daemon instead of in the browser: a profile has a
name, an optional password (PBKDF2-HMAC-SHA256, 200k iterations, 16-byte salt)
and a locked/unlocked state. Unlocking issues a short-lived token that the
client sends back in the ``X-Profile-Token`` header.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import sqlite3
from dataclasses import dataclass
from pathlib import Path

_PBKDF2_ROUNDS = 200_000
_TOKEN_TTL_SECONDS = 12 * 3600


@dataclass
class Profile:
    id: str
    name: str
    created_at: str
    active: bool
    has_password: bool
    locked: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "created_at": self.created_at,
            "active": self.active,
            "has_password": self.has_password,
            "locked": self.locked,
        }


def hash_password(password: str, salt: bytes | None = None) -> str:
    """Return 'pbkdf2_sha256$rounds$salt_hex$hash_hex'."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against a stored hash."""
    try:
        scheme, rounds, salt_hex, hash_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "pbkdf2_sha256":
        return False
    try:
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        rounds_i = int(rounds)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds_i)
    return hmac.compare_digest(digest, expected)


class ProfileStore:
    """SQLite store for profiles, passwords and unlock tokens."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._conn: sqlite3.Connection | None = None

    # ------------------------------------------------------------ lifecycle
    def open(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 0,
                password_hash TEXT
            );
            CREATE TABLE IF NOT EXISTS profile_tokens (
                token TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL,
                expires_at REAL NOT NULL
            );
            """
        )
        self._conn.commit()
        if not self.list():
            self.create("Default")

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("ProfileStore is not open")
        return self._conn

    # -------------------------------------------------------------- profiles
    def list(self) -> list[Profile]:
        rows = self.conn.execute("SELECT * FROM profiles ORDER BY created_at, id").fetchall()
        return [self._profile(row) for row in rows]

    def _profile(self, row: sqlite3.Row) -> Profile:
        has_pw = bool(row["password_hash"])
        return Profile(
            id=row["id"],
            name=row["name"],
            created_at=row["created_at"],
            active=bool(row["active"]),
            has_password=has_pw,
            locked=has_pw and not self._has_valid_token(row["id"]),
        )

    def get(self, profile_id: str) -> Profile | None:
        row = self.conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        return self._profile(row) if row else None

    def active(self) -> Profile | None:
        row = self.conn.execute("SELECT * FROM profiles WHERE active = 1 LIMIT 1").fetchone()
        return self._profile(row) if row else None

    def create(self, name: str) -> Profile:
        name = (name or "").strip()[:60] or "Profile"
        pid = secrets.token_hex(8)
        now = dt.datetime.now().isoformat(timespec="seconds")
        is_first = not self.list()
        self.conn.execute(
            "INSERT INTO profiles (id, name, created_at, active) VALUES (?, ?, ?, ?)",
            (pid, name, now, 1 if is_first else 0),
        )
        self.conn.commit()
        created = self.get(pid)
        assert created is not None
        return created

    def rename(self, profile_id: str, name: str) -> Profile | None:
        name = (name or "").strip()[:60]
        if not name:
            return None
        self.conn.execute("UPDATE profiles SET name = ? WHERE id = ?", (name, profile_id))
        self.conn.commit()
        return self.get(profile_id)

    def activate(self, profile_id: str) -> Profile | None:
        if self.get(profile_id) is None:
            return None
        self.conn.execute("UPDATE profiles SET active = 0")
        self.conn.execute("UPDATE profiles SET active = 1 WHERE id = ?", (profile_id,))
        self.conn.commit()
        return self.get(profile_id)

    def delete(self, profile_id: str) -> bool:
        if len(self.list()) <= 1:
            return False
        cur = self.conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        self.conn.execute("DELETE FROM profile_tokens WHERE profile_id = ?", (profile_id,))
        self.conn.commit()
        if cur.rowcount and self.active() is None:
            remaining = self.list()
            if remaining:
                self.activate(remaining[0].id)
        return bool(cur.rowcount)

    # -------------------------------------------------------------- passwords
    def set_password(self, profile_id: str, password: str) -> bool:
        if not password:
            return False
        if self.get(profile_id) is None:
            return False
        self.conn.execute(
            "UPDATE profiles SET password_hash = ? WHERE id = ?",
            (hash_password(password), profile_id),
        )
        self.conn.execute("DELETE FROM profile_tokens WHERE profile_id = ?", (profile_id,))
        self.conn.commit()
        return True

    def clear_password(self, profile_id: str) -> bool:
        cur = self.conn.execute("UPDATE profiles SET password_hash = NULL WHERE id = ?", (profile_id,))
        self.conn.execute("DELETE FROM profile_tokens WHERE profile_id = ?", (profile_id,))
        self.conn.commit()
        return bool(cur.rowcount)

    def unlock(self, profile_id: str, password: str) -> str | None:
        """Verify the password and return a token, or None."""
        row = self.conn.execute("SELECT password_hash FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        if row is None:
            return None
        stored = row["password_hash"]
        if not stored:
            return self._issue_token(profile_id)
        if not verify_password(password, stored):
            return None
        return self._issue_token(profile_id)

    def lock(self, profile_id: str) -> None:
        self.conn.execute("DELETE FROM profile_tokens WHERE profile_id = ?", (profile_id,))
        self.conn.commit()

    def is_locked(self, profile_id: str) -> bool:
        prof = self.get(profile_id)
        return bool(prof and prof.locked)

    def check_token(self, profile_id: str, token: str) -> bool:
        row = self.conn.execute(
            "SELECT expires_at FROM profile_tokens WHERE token = ? AND profile_id = ?", (token, profile_id)
        ).fetchone()
        if row is None:
            return False
        return float(row["expires_at"]) > dt.datetime.now().timestamp()

    def _has_valid_token(self, profile_id: str) -> bool:
        now = dt.datetime.now().timestamp()
        row = self.conn.execute(
            "SELECT 1 FROM profile_tokens WHERE profile_id = ? AND expires_at > ? LIMIT 1",
            (profile_id, now),
        ).fetchone()
        return row is not None

    def _issue_token(self, profile_id: str) -> str:
        token = secrets.token_urlsafe(24)
        expires = dt.datetime.now().timestamp() + _TOKEN_TTL_SECONDS
        self.conn.execute(
            "INSERT INTO profile_tokens (token, profile_id, expires_at) VALUES (?, ?, ?)",
            (token, profile_id, expires),
        )
        self.conn.commit()
        return token

    def prune_tokens(self) -> int:
        cur = self.conn.execute(
            "DELETE FROM profile_tokens WHERE expires_at <= ?", (dt.datetime.now().timestamp(),)
        )
        self.conn.commit()
        return int(cur.rowcount or 0)
