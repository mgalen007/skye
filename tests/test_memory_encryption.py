import sqlite3

import pytest
from cryptography.exceptions import InvalidTag

from memory.crypto import Cipher
from tests.fakes import FakeEmbedder, make_store
from tests.legacy_schema import SCHEMA as PLAINTEXT_SCHEMA

SECRET = "Zanzibarwalrus is allergic to peanuts"


def assert_not_readable(path):
    raw = path.read_bytes().lower()
    for word in (b"zanzibarwalrus", b"peanuts", b"allergic"):
        assert word not in raw


def test_nothing_readable_on_disk(tmp_path):
    db = tmp_path / "m.db"
    store = make_store(db)
    store.add(SECRET)
    assert store.search("peanuts")[0].text == SECRET
    store.close()
    assert_not_readable(db)


def test_plaintext_database_is_migrated_and_scrubbed(tmp_path):
    db = tmp_path / "m.db"
    vector = FakeEmbedder()([SECRET])[0].tobytes()
    old = sqlite3.connect(db)
    old.executescript(PLAINTEXT_SCHEMA)
    old.execute(
        "INSERT INTO memories (id, text, model, vector) VALUES (7, ?, 'fake', ?)", (SECRET, vector)
    )
    old.commit()
    old.close()
    assert b"Zanzibarwalrus" in db.read_bytes()

    store = make_store(db)
    assert [(m.id, m.text) for m in store.all()] == [(7, SECRET)]
    assert store.add(SECRET) == (7, False)
    assert store.search("peanuts")[0].id == 7
    store.close()

    assert_not_readable(db)
    assert vector not in db.read_bytes()
    check = sqlite3.connect(db)
    names = [row[0] for row in check.execute("SELECT name FROM sqlite_master")]
    check.close()
    assert not any("fts" in name or name == "plaintext" for name in names)
    assert make_store(db).count() == 1  # reopening does not migrate again


def test_wrong_key_cannot_read(tmp_path):
    db = tmp_path / "m.db"
    make_store(db).add(SECRET)
    with pytest.raises(InvalidTag):
        make_store(db, cipher=Cipher(b"z" * 32)).all()
