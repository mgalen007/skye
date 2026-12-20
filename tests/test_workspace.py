from pathlib import Path

import pytest

from agent.deps import DEFAULT_WORKSPACE, PROJECT_ROOT, workspace_path


@pytest.fixture(autouse=True)
def memory_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYE_MEMORY_DB", str(tmp_path / "data" / "memory.db"))
    monkeypatch.delenv("SKYE_WORKSPACE", raising=False)


def test_default_workspace():
    assert workspace_path() == DEFAULT_WORKSPACE


def test_existing_folder_is_used(tmp_path, monkeypatch):
    (tmp_path / "notes").mkdir()
    monkeypatch.setenv("SKYE_WORKSPACE", str(tmp_path / "notes"))
    assert workspace_path() == (tmp_path / "notes").resolve()


def test_home_and_relative_paths_are_expanded(tmp_path, monkeypatch):
    (tmp_path / "notes").mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("SKYE_WORKSPACE", "~/notes")
    assert workspace_path() == (tmp_path / "notes").resolve()
    monkeypatch.setenv("SKYE_WORKSPACE", "tests")
    assert workspace_path() == PROJECT_ROOT / "tests"


@pytest.mark.parametrize("name", ["missing", "a-file"])
def test_a_typo_or_a_file_is_refused_and_nothing_is_created(tmp_path, monkeypatch, name):
    (tmp_path / "a-file").write_text("x")
    monkeypatch.setenv("SKYE_WORKSPACE", str(tmp_path / name))
    with pytest.raises(ValueError, match="not an existing folder"):
        workspace_path()
    assert not (tmp_path / "missing").exists()


@pytest.mark.parametrize("folder", [".", "data"])
def test_folder_holding_the_memory_database_is_refused(tmp_path, monkeypatch, folder):
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SKYE_WORKSPACE", str(tmp_path / folder))
    with pytest.raises(ValueError, match="memory.db"):
        workspace_path()


@pytest.mark.parametrize("folder", [PROJECT_ROOT, Path(PROJECT_ROOT.anchor)])
def test_folder_holding_the_api_key_is_refused(monkeypatch, folder):
    monkeypatch.setenv("SKYE_WORKSPACE", str(folder))
    with pytest.raises(ValueError, match="Choose a narrower folder"):
        workspace_path()
