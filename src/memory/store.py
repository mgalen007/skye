"""Long-term memory: facts in SQLite, searched by embedding similarity (FTS5 as fallback)."""

import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from memory.embedder import EmbedderUnavailable
from memory.schema import SCHEMA

MAX_FACT_CHARS = 500
TOP_K = 5


@dataclass(frozen=True)
class Memory:
    id: int
    text: str
    created_at: str


class MemoryStore:
    """`embedder` is a callable (list[str] -> 2D array) with a `name` attribute.

    Thread-safe: callers run the (possibly slow) methods via asyncio.to_thread.
    """

    def __init__(self, path: Path | str, embedder):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.embedder = embedder
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _embed(self, texts: list[str]):
        """Return L2-normalised float32 vectors, or None if no model is available."""
        import numpy as np

        try:
            vectors = np.asarray(self.embedder(texts), dtype=np.float32)
        except EmbedderUnavailable:
            return None
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.where(norms == 0, 1, norms)

    def add(self, text: str) -> tuple[int, bool]:
        """Save a fact. Returns (id, created); duplicates are not stored twice."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("Cannot remember an empty fact.")
        if len(text) > MAX_FACT_CHARS:
            raise ValueError(f"Fact is too long ({len(text)} > {MAX_FACT_CHARS} characters).")
        with self._lock:
            row = self._db.execute("SELECT id FROM memories WHERE text = ?", (text,)).fetchone()
            if row:
                return row[0], False
            vectors = self._embed([text])
            model, blob = (None, None)
            if vectors is not None:
                model, blob = self.embedder.name, vectors[0].tobytes()
            with self._db:
                cur = self._db.execute(
                    "INSERT INTO memories (text, model, vector) VALUES (?, ?, ?)",
                    (text, model, blob),
                )
            return cur.lastrowid, True

    def all(self) -> list[Memory]:
        with self._lock:
            rows = self._db.execute("SELECT id, text, created_at FROM memories ORDER BY id")
            return [Memory(*row) for row in rows]

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]

    def delete(self, memory_id: int) -> bool:
        with self._lock, self._db:
            cur = self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            return cur.rowcount > 0

    def search(self, query: str, k: int = TOP_K) -> list[Memory]:
        with self._lock:
            if not query.strip() or self.count() == 0:  # don't load the model for nothing
                return []
            query_vectors = self._embed([query])
            if query_vectors is None:
                return self._keyword_search(query, k)
            self._backfill()
            return self._vector_search(query_vectors[0], k)

    def _backfill(self) -> None:
        """Embed facts saved without a vector, or with a different model."""
        rows = self._db.execute(
            "SELECT id, text FROM memories WHERE model IS NOT ?", (self.embedder.name,)
        ).fetchall()
        if not rows:
            return
        vectors = self._embed([text for _, text in rows])
        if vectors is None:
            return
        with self._db:
            self._db.executemany(
                "UPDATE memories SET model = ?, vector = ? WHERE id = ?",
                [
                    (self.embedder.name, vector.tobytes(), memory_id)
                    for (memory_id, _), vector in zip(rows, vectors, strict=True)
                ],
            )

    def _vector_search(self, query_vector, k: int) -> list[Memory]:
        import numpy as np

        rows = self._db.execute(
            "SELECT id, text, created_at, vector FROM memories WHERE model = ?",
            (self.embedder.name,),
        ).fetchall()
        if not rows:
            return []
        matrix = np.stack([np.frombuffer(row[3], dtype=np.float32) for row in rows])
        best = np.argsort(-(matrix @ query_vector), kind="stable")[:k]
        return [Memory(*rows[i][:3]) for i in best]

    def _keyword_search(self, query: str, k: int) -> list[Memory]:
        words = re.findall(r"\w+", query)
        if not words:
            return []
        match = " OR ".join(f'"{word}"' for word in words)
        rows = self._db.execute(
            "SELECT m.id, m.text, m.created_at FROM memories_fts "
            "JOIN memories m ON m.id = memories_fts.rowid "
            "WHERE memories_fts MATCH ? ORDER BY bm25(memories_fts) LIMIT ?",
            (match, k),
        )
        return [Memory(*row) for row in rows]
