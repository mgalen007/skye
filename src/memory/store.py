"""Long-term memory: encrypted facts in SQLite, searched by embedding similarity.

If the embedding model is unavailable, search falls back to matching words.
"""

import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from memory.crypto import Cipher
from memory.embedder import EmbedderUnavailable
from memory.schema import MEMORIES_SCHEMA, META_SCHEMA, PROFILE_SCHEMA, SCHEMA_VERSION

MAX_FACT_CHARS = 500
TOP_K = 5
# Encryption "purposes": bound to each ciphertext so columns can't be swapped.
TEXT, VECTOR = "text", "vector"


@dataclass(frozen=True)
class Memory:
    id: int
    text: str
    created_at: str


class MemoryStore:
    """`embedder` is a callable (list[str] -> 2D array) with a `name` attribute.

    Thread-safe: callers run the (possibly slow) methods via asyncio.to_thread.
    """

    def __init__(self, path: Path | str, embedder, cipher: Cipher):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.embedder = embedder
        self.path, self.cipher = path, cipher  # shared with saved sessions
        self._lock = threading.RLock()
        self._cipher = cipher
        # Autocommit mode; multi-statement changes use explicit transactions.
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA secure_delete = ON")  # overwrite deleted rows with zeros
        self._db.execute(META_SCHEMA)
        self._db.execute(PROFILE_SCHEMA)
        self._prepare_schema()

    def _prepare_schema(self) -> None:
        columns = [row[1] for row in self._db.execute("PRAGMA table_info(memories)")]
        if columns and "fact_hash" not in columns:
            self._encrypt_plaintext_database()
        else:
            self._db.execute(MEMORIES_SCHEMA)
            self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def _encrypt_plaintext_database(self) -> None:
        """Encrypt a database from the plaintext release, leaving no readable copies."""
        self._db.execute("BEGIN IMMEDIATE")
        try:
            # The keyword index held a second plaintext copy of every fact.
            self._db.execute("DROP TRIGGER IF EXISTS memories_ai")
            self._db.execute("DROP TRIGGER IF EXISTS memories_ad")
            self._db.execute("DROP TABLE IF EXISTS memories_fts")
            self._db.execute("ALTER TABLE memories RENAME TO plaintext")
            self._db.execute(MEMORIES_SCHEMA)
            rows = self._db.execute(
                "SELECT id, text, created_at, model, vector FROM plaintext"
            ).fetchall()
            for memory_id, text, created_at, model, vector in rows:
                self._db.execute(
                    "INSERT INTO memories (id, fact_hash, text, created_at, model, vector) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        memory_id,
                        self._cipher.fingerprint(text),
                        self._seal_text(text),
                        created_at,
                        model,
                        None if vector is None else self._cipher.encrypt(vector, VECTOR),
                    ),
                )
            self._db.execute("DROP TABLE plaintext")
            self._db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._db.execute("COMMIT")
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("VACUUM")  # rebuild the file so freed pages don't keep old text

    def _seal_text(self, text: str) -> bytes:
        return self._cipher.encrypt(text.encode(), TEXT)

    def _memory(self, memory_id: int, blob: bytes, created_at: str) -> Memory:
        return Memory(memory_id, self._cipher.decrypt(blob, TEXT).decode(), created_at)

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

    @property
    def onboarded(self) -> bool:
        """Whether onboarding has been offered (answered or skipped)."""
        with self._lock:
            row = self._db.execute("SELECT 1 FROM meta WHERE key = 'onboarded'").fetchone()
            return row is not None

    def mark_onboarded(self) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('onboarded', x'01')")

    def profile(self) -> dict[str, str]:
        with self._lock:
            rows = self._db.execute("SELECT key, value FROM profile").fetchall()
        return {key: self._cipher.decrypt(v, f"profile:{key}").decode() for key, v in rows}

    def save_profile(self, profile: dict[str, str]) -> None:
        """Replace the whole profile. Empty values are dropped."""
        rows = [
            (key, self._cipher.encrypt(value.encode(), f"profile:{key}"))
            for key, value in profile.items()
            if value
        ]
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute("DELETE FROM profile")
                self._db.executemany("INSERT INTO profile (key, value) VALUES (?, ?)", rows)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def add(self, text: str) -> tuple[int, bool]:
        """Save a fact. Returns (id, created); duplicates are not stored twice."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("Cannot remember an empty fact.")
        if len(text) > MAX_FACT_CHARS:
            raise ValueError(f"Fact is too long ({len(text)} > {MAX_FACT_CHARS} characters).")
        with self._lock:
            fact_hash = self._cipher.fingerprint(text)
            row = self._db.execute(
                "SELECT id FROM memories WHERE fact_hash = ?", (fact_hash,)
            ).fetchone()
            if row:
                return row[0], False
            vectors = self._embed([text])
            model, blob = (None, None)
            if vectors is not None:
                model = self.embedder.name
                blob = self._cipher.encrypt(vectors[0].tobytes(), VECTOR)
            cur = self._db.execute(
                "INSERT INTO memories (fact_hash, text, model, vector) VALUES (?, ?, ?, ?)",
                (fact_hash, self._seal_text(text), model, blob),
            )
            return cur.lastrowid, True

    def all(self) -> list[Memory]:
        with self._lock:
            rows = self._db.execute("SELECT id, text, created_at FROM memories ORDER BY id")
            return [self._memory(*row) for row in rows]

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM memories").fetchone()[0]

    def delete(self, memory_id: int) -> bool:
        with self._lock:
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
        vectors = self._embed([self._cipher.decrypt(blob, TEXT).decode() for _, blob in rows])
        if vectors is None:
            return
        self._db.executemany(
            "UPDATE memories SET model = ?, vector = ? WHERE id = ?",
            [
                (self.embedder.name, self._cipher.encrypt(vector.tobytes(), VECTOR), memory_id)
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
        matrix = np.stack(
            [np.frombuffer(self._cipher.decrypt(row[3], VECTOR), dtype=np.float32) for row in rows]
        )
        best = np.argsort(-(matrix @ query_vector), kind="stable")[:k]
        return [self._memory(*rows[i][:3]) for i in best]

    def _keyword_search(self, query: str, k: int) -> list[Memory]:
        """Rank by shared words. Done in memory: an on-disk index would hold plaintext."""
        words = set(re.findall(r"\w+", query.lower()))
        scored = [(len(words & set(re.findall(r"\w+", m.text.lower()))), m) for m in self.all()]
        scored = sorted((pair for pair in scored if pair[0]), key=lambda pair: -pair[0])
        return [memory for _, memory in scored[:k]]
