from main import maybe_onboard, repl
from memory.recall import recall_instructions
from tests.fakes import make_store
from tests.test_main import fake_result, make_ui
from ui.onboarding import onboard


def ui_with_replies(*replies):
    ui, buf = make_ui([])
    queue = list(replies)

    def reply():
        item = queue.pop(0)
        if isinstance(item, type):
            raise item
        return item

    ui.reply = reply
    return ui, buf


def test_answers_are_saved_encrypted(tmp_path):
    db = tmp_path / "m.db"
    store = make_store(db)
    ui, _ = ui_with_replies("Zanzibarwalrus", "", "short", "")
    assert not store.onboarded
    onboard(ui, store)
    store.close()
    reopened = make_store(db)
    assert reopened.onboarded
    assert reopened.profile() == {"name": "Zanzibarwalrus", "style": "short"}
    assert b"zanzibarwalrus" not in db.read_bytes().lower()


def test_profile_is_always_recalled_even_if_unrelated():
    store = make_store()
    store.save_profile({"name": "Ada"})
    assert "- Name: Ada" in recall_instructions(store, "draft an email")


def test_ctrl_c_skips_everything_and_does_not_nag():
    store = make_store()
    ui, _ = ui_with_replies("Ada", KeyboardInterrupt)
    onboard(ui, store)
    assert store.profile() == {} and store.onboarded


def test_editing_keeps_clears_and_replaces():
    store = make_store()
    store.save_profile({"name": "Ada", "occupation": "dev", "style": "short"})
    ui, _ = ui_with_replies("", "-", "long", "")
    onboard(ui, store)
    assert store.profile() == {"name": "Ada", "style": "long"}


def test_profile_command_shows_markup_literally():
    store = make_store()
    ui, buf = ui_with_replies("[bold]Ada", "", "", "")
    inputs = iter(["/profile", "/onboard", "/profile", "exit"])
    ui.ask = lambda: next(inputs)
    repl(ui, lambda p, h: fake_result(), memory=store)
    out = buf.getvalue()
    assert "No profile yet" in out and "[bold]Ada" in out


def test_first_interactive_launch_asks_once():
    store = make_store()
    ui, buf = ui_with_replies("Ada", "", "", "")
    maybe_onboard(ui, store, interactive=True)
    maybe_onboard(ui, store, interactive=True)  # no replies left: asking again would fail
    assert store.profile() == {"name": "Ada"}
    assert buf.getvalue().count("What should I call you?") == 1


def test_not_asked_when_piped_or_memory_is_off():
    store = make_store()
    ui, buf = ui_with_replies()
    maybe_onboard(ui, store, interactive=False)
    maybe_onboard(ui, None, interactive=True)
    assert buf.getvalue() == "" and not store.onboarded
