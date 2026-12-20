"""Saved conversations: encrypted in the same database, with the same key, as memory."""

import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelRequest

from memory.crypto import Cipher

TITLE_CHARS = 60
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      BLOB NOT NULL,     -- encrypted
    messages   BLOB NOT NULL,     -- encrypted JSON
    turns      INTEGER NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
)
"""


@dataclass(frozen=True)
class Session:
    id: int
    title: str
    turns: int
    updated_at: str


def _prompts(messages: list[ModelMessage]) -> list[str]:
    return [
        str(part.content)
        for message in messages
        for part in message.parts
        if part.part_kind == "user-prompt"
    ]


def _without_instructions(messages: list[ModelMessage]) -> list[ModelMessage]:
    """Instructions hold recalled facts and the profile, rebuilt every turn anyway.

    Saving them would keep copies of facts the user later deletes.
    """
    return [replace(m, instructions=None) if isinstance(m, ModelRequest) else m for m in messages]


class SessionStore:
    def __init__(self, path: Path | str, cipher: Cipher):
        self._cipher = cipher
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.execute(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def save(self, session_id: int | None, messages: list[ModelMessage]) -> int:
        """Create a session (id None) or overwrite one. Returns its id."""
        prompts = _prompts(messages)
        title = " ".join(prompts[0].split())[:TITLE_CHARS] if prompts else "(untitled)"
        data = ModelMessagesTypeAdapter.dump_json(_without_instructions(messages))
        row = (
            self._cipher.encrypt(title.encode(), "session-title"),
            self._cipher.encrypt(data, "session-messages"),
            len(prompts),
        )
        if session_id is not None:
            cur = self._db.execute(
                "UPDATE sessions SET title = ?, messages = ?, turns = ?, "
                "updated_at = datetime('now') WHERE id = ?",
                (*row, session_id),
            )
            if cur.rowcount:
                return session_id
        return self._db.execute(
            "INSERT INTO sessions (title, messages, turns) VALUES (?, ?, ?)", row
        ).lastrowid

    def all(self) -> list[Session]:
        rows = self._db.execute(
            "SELECT id, title, turns, updated_at FROM sessions ORDER BY updated_at, id"
        )
        return [
            Session(i, self._cipher.decrypt(title, "session-title").decode(), turns, updated)
            for i, title, turns, updated in rows
        ]

    def load(self, session_id: int) -> list[ModelMessage] | None:
        row = self._db.execute(
            "SELECT messages FROM sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        data = self._cipher.decrypt(row[0], "session-messages")
        return ModelMessagesTypeAdapter.validate_json(data)

    def delete(self, session_id: int) -> bool:
        return self._db.execute("DELETE FROM sessions WHERE id = ?", (session_id,)).rowcount > 0
