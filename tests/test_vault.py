import sqlite3

import pytest

from memory import crypto, vault
from memory.vault import VaultLocked, open_cipher


@pytest.fixture(autouse=True)
def fast_scrypt(monkeypatch):
    monkeypatch.setattr(crypto, "SCRYPT_N", 2**4)


@pytest.fixture
def no_keychain(monkeypatch):
    monkeypatch.setattr(vault, "_keychain", lambda: None)


def answers(*replies):
    queue = list(replies)
    return lambda message: queue.pop(0)


def mode_of(db):
    connection = sqlite3.connect(db)
    value = connection.execute("SELECT value FROM meta WHERE key = 'mode'").fetchone()[0]
    connection.close()
    return value


def test_keychain_key_is_created_once_and_reused(tmp_path, fake_keyring):
    db = tmp_path / "m.db"
    blob = open_cipher(db, None).encrypt(b"x", "text")
    assert open_cipher(db, None).decrypt(blob, "text") == b"x"
    assert len(fake_keyring.entries) == 1 and mode_of(db) == b"keyring"


@pytest.mark.parametrize("damage", ["missing", "wrong"])
def test_lost_or_wrong_key_locks_without_changing_anything(tmp_path, fake_keyring, damage):
    db = tmp_path / "m.db"
    open_cipher(db, None)
    (entry,) = fake_keyring.entries
    if damage == "missing":
        fake_keyring.entries.clear()
    else:
        fake_keyring.entries[entry] = "A" * 43 + "="
    before, entries = db.read_bytes(), dict(fake_keyring.entries)
    with pytest.raises(VaultLocked, match="Delete"):
        open_cipher(db, None)
    assert db.read_bytes() == before and fake_keyring.entries == entries


def test_passphrase_when_there_is_no_keychain(tmp_path, no_keychain):
    db = tmp_path / "m.db"
    blob = open_cipher(db, answers("hunter2", "hunter2")).encrypt(b"x", "text")
    assert mode_of(db) == b"passphrase" and b"hunter2" not in db.read_bytes()
    assert open_cipher(db, answers("nope", "hunter2")).decrypt(blob, "text") == b"x"


def test_wrong_passphrase_three_times_locks(tmp_path, no_keychain):
    db = tmp_path / "m.db"
    open_cipher(db, answers("right", "right"))
    before = db.read_bytes()
    with pytest.raises(VaultLocked):
        open_cipher(db, answers("a", "b", "c"))
    assert db.read_bytes() == before


@pytest.mark.parametrize("ask", [None, answers(""), answers(None)])
def test_skipping_or_no_terminal_never_creates_a_key(tmp_path, no_keychain, ask):
    with pytest.raises(VaultLocked):
        open_cipher(tmp_path / "m.db", ask)


def test_mismatched_confirmation_asks_again(tmp_path, no_keychain):
    open_cipher(tmp_path / "m.db", answers("a", "b", "c", "c"))


def test_keychain_that_loses_writes_falls_back(tmp_path, fake_keyring, monkeypatch):
    monkeypatch.setattr(fake_keyring, "set_password", lambda *a: None)
    db = tmp_path / "m.db"
    open_cipher(db, answers("pw", "pw"))
    assert mode_of(db) == b"passphrase"
