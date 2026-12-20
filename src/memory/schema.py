"""SQLite schema for long-term memory. Fact text and vectors are stored encrypted."""

SCHEMA_VERSION = 2

# How the database is locked (key mode, salt, check value). None of it is secret.
META_SCHEMA = "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value BLOB NOT NULL)"

MEMORIES_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    fact_hash  TEXT NOT NULL UNIQUE,  -- keyed fingerprint, for duplicate detection
    text       BLOB NOT NULL,         -- encrypted
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    model      TEXT,                  -- embedding model; NULL if unavailable when saved
    vector     BLOB                   -- encrypted float32, L2-normalised
)
"""

# What the user told us during onboarding. Included in every turn, unlike memories.
PROFILE_SCHEMA = "CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value BLOB NOT NULL)"
