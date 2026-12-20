"""Only computes paths; nothing is created on disk."""

import sys
from pathlib import Path

import pytest

from agent.deps import PROJECT_ROOT, memory_db_path


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("SKYE_MEMORY_DB", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)


def test_default_is_per_user_and_outside_the_project():
    path = memory_db_path()
    assert path.name == "memory.db" and path.parent.name == "skye"
    assert path.is_absolute() and not path.is_relative_to(PROJECT_ROOT)


def test_override(monkeypatch, tmp_path):
    monkeypatch.setenv("SKYE_MEMORY_DB", str(tmp_path / "x.db"))
    assert memory_db_path() == (tmp_path / "x.db").resolve()


def test_relative_override_is_anchored_to_the_project(monkeypatch):
    monkeypatch.setenv("SKYE_MEMORY_DB", "data/x.db")
    assert memory_db_path() == PROJECT_ROOT / "data" / "x.db"


def test_empty_override_uses_the_default(monkeypatch):
    monkeypatch.setenv("SKYE_MEMORY_DB", "")
    assert memory_db_path().parent.name == "skye"


@pytest.mark.skipif(sys.platform != "linux", reason="XDG paths are Linux-specific")
def test_linux_follows_xdg(monkeypatch, tmp_path):
    assert memory_db_path() == Path.home() / ".local/share/skye/memory.db"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert memory_db_path() == tmp_path / "skye" / "memory.db"
