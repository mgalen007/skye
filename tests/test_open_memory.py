import main
from memory import vault
from tests.test_main import make_ui


def test_unlocks_with_the_keychain(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYE_MEMORY_DB", str(tmp_path / "m.db"))
    ui, _ = make_ui([])
    assert main.open_memory(ui, interactive=False) is not None


def test_no_keychain_and_no_terminal_turns_memory_off(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYE_MEMORY_DB", str(tmp_path / "m.db"))
    monkeypatch.setattr(vault, "_keychain", lambda: None)
    ui, buf = make_ui([])
    assert main.open_memory(ui, interactive=False) is None
    assert "Memory is off" in buf.getvalue()


def test_ctrl_c_at_the_passphrase_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("SKYE_MEMORY_DB", str(tmp_path / "m.db"))
    monkeypatch.setattr(vault, "_keychain", lambda: None)
    ui, buf = make_ui([])

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(ui.console, "input", interrupt)
    assert main.open_memory(ui, interactive=True) is None
    assert "Memory is off" in buf.getvalue()
