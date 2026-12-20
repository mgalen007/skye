"""Where the database key comes from: the OS keychain, or a passphrase if there is none.

The choice is recorded in the database the first time and followed from then on, so an
existing database is never silently re-keyed, and nothing is ever stored unencrypted.
"""

import base64
import os
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path

from cryptography.exceptions import InvalidTag

from memory import crypto
from memory.schema import META_SCHEMA

SERVICE = "skye-memory"
CHECK = b"skye"
ATTEMPTS = 3

# ask(message) returns what the user typed, or None/"" to give up.
Ask = Callable[[str], str | None]


class VaultLocked(Exception):
    """Memory can't be unlocked; the database is left untouched."""


def open_cipher(db_path: Path | str, ask: Ask | None) -> crypto.Cipher:
    """`ask` is None when nobody can be prompted (stdin is not a terminal)."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_path, isolation_level=None)
    try:
        db.execute(META_SCHEMA)
        meta = dict(db.execute("SELECT key, value FROM meta"))
        if not meta:
            return _create(db, ask)
        if meta["mode"] == b"keyring":
            return _open_with_keyring(meta, db_path)
        return _open_with_passphrase(meta, ask)
    finally:
        db.close()


def _keychain():
    """The OS keychain, or None if this machine has no usable one."""
    try:
        import keyring

        backend = keyring.get_keyring()
        return backend if backend.priority >= 1 else None
    except Exception:  # Linux keychains can fail with assorted D-Bus errors
        return None


def _save(db: sqlite3.Connection, cipher: crypto.Cipher, **meta: bytes) -> None:
    meta["check"] = cipher.encrypt(CHECK, "check")
    db.execute("BEGIN IMMEDIATE")
    db.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", meta.items())
    db.execute("COMMIT")


def _create(db: sqlite3.Connection, ask: Ask | None) -> crypto.Cipher:
    keychain = _keychain()
    if keychain is not None:
        key, key_id = crypto.new_key(), uuid.uuid4().hex  # one entry per database
        encoded = base64.b64encode(key).decode()
        try:
            keychain.set_password(SERVICE, key_id, encoded)
            stored = keychain.get_password(SERVICE, key_id) == encoded
        except Exception:
            stored = False
        if stored:
            cipher = crypto.Cipher(key)
            _save(db, cipher, mode=b"keyring", key_id=key_id.encode())
            return cipher

    if ask is None:
        raise VaultLocked("No OS keychain is available and there is no terminal to ask on.")
    for _ in range(ATTEMPTS):
        first = ask("No OS keychain found. Choose a memory passphrase (Enter to skip)")
        if not first:
            break
        if ask("Repeat the passphrase") == first:
            salt = os.urandom(16)
            cipher = crypto.Cipher(crypto.key_from_passphrase(first, salt, crypto.SCRYPT_N))
            _save(
                db,
                cipher,
                mode=b"passphrase",
                salt=salt,
                scrypt_n=str(crypto.SCRYPT_N).encode(),
            )
            return cipher
    raise VaultLocked("No passphrase was set.")


def _matches(cipher: crypto.Cipher, meta: dict) -> bool:
    try:
        return cipher.decrypt(meta["check"], "check") == CHECK
    except InvalidTag:
        return False


def _open_with_keyring(meta: dict, db_path: Path) -> crypto.Cipher:
    advice = f"Delete {db_path} to start over (the saved memories will be lost)."
    keychain = _keychain()
    if keychain is None:
        raise VaultLocked("The OS keychain holding the memory key is not available.")
    try:
        encoded = keychain.get_password(SERVICE, meta["key_id"].decode())
    except Exception as e:
        raise VaultLocked(f"Could not read the OS keychain: {e}") from e
    if encoded is None:
        raise VaultLocked(f"The memory key is missing from the OS keychain. {advice}")
    cipher = crypto.Cipher(base64.b64decode(encoded))
    if not _matches(cipher, meta):
        raise VaultLocked(f"The keychain key does not match this database. {advice}")
    return cipher


def _open_with_passphrase(meta: dict, ask: Ask | None) -> crypto.Cipher:
    if ask is None:
        raise VaultLocked("Memory needs its passphrase, but there is no terminal to ask on.")
    for _ in range(ATTEMPTS):
        passphrase = ask("Memory passphrase (Enter to skip)")
        if not passphrase:
            break
        key = crypto.key_from_passphrase(passphrase, meta["salt"], int(meta["scrypt_n"]))
        cipher = crypto.Cipher(key)
        if _matches(cipher, meta):
            return cipher
    raise VaultLocked("Memory was not unlocked.")
