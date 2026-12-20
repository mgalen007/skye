import pytest

from memory.embedder import EmbedderUnavailable, LocalEmbedder
from memory.store import MAX_FACT_CHARS, MemoryStore
from tests.fakes import FakeEmbedder

FACTS = ["My dog is called Rex", "I live in Kigali", "I prefer Python over JavaScript"]


def filled(path=":memory:", embedder=None):
    store = MemoryStore(path, embedder or FakeEmbedder())
    for fact in FACTS:
        store.add(fact)
    return store


def test_search_ranks_the_relevant_fact_first():
    assert filled().search("what is my dog called", k=1)[0].text == FACTS[0]


def test_facts_persist_across_instances(tmp_path):
    filled(tmp_path / "data" / "m.db").close()
    store = MemoryStore(tmp_path / "data" / "m.db", FakeEmbedder())
    assert [m.text for m in store.all()] == FACTS


def test_duplicates_are_not_stored_twice():
    store = filled()
    assert store.add("  My dog   is called Rex ") == (1, False)
    assert store.count() == 3


@pytest.mark.parametrize("bad", ["", "   ", "x" * (MAX_FACT_CHARS + 1)])
def test_rejects_empty_and_oversized(bad):
    with pytest.raises(ValueError):
        filled().add(bad)


def test_delete_removes_from_both_indexes():
    embedder = FakeEmbedder()
    store = filled(embedder=embedder)
    assert store.delete(1) and not store.delete(1)
    embedder.available = False
    assert store.search("dog") == []


def test_empty_store_never_loads_the_model():
    embedder = FakeEmbedder()
    assert MemoryStore(":memory:", embedder).search("anything") == []
    assert embedder.calls == 0


def test_keyword_fallback_then_backfill():
    embedder = FakeEmbedder(available=False)
    store = filled(embedder=embedder)
    assert store.search('where do I live? "Kigali"')[0].text == FACTS[1]
    assert store.search("?!") == []
    embedder.available = True
    assert store.search("dog called", k=1)[0].text == FACTS[0]  # vectors were filled in


def test_model_change_reembeds(tmp_path):
    filled(tmp_path / "m.db", FakeEmbedder("old")).close()
    store = MemoryStore(tmp_path / "m.db", FakeEmbedder("new"))
    assert len(store.search("dog")) == 3


def test_failed_model_load_is_not_retried(monkeypatch):
    embedder = LocalEmbedder()
    attempts = []

    def boom():
        attempts.append(1)
        raise OSError("no network")

    monkeypatch.setattr(embedder, "_load", boom)
    for _ in range(2):
        with pytest.raises(EmbedderUnavailable):
            embedder(["x"])
    assert len(attempts) == 1
