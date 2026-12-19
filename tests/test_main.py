from io import StringIO
from types import SimpleNamespace

from rich.console import Console

from main import repl
from ui.console import THEME, SkyeUI


def make_ui(inputs):
    buf = StringIO()
    ui = SkyeUI(Console(file=buf, width=100, theme=THEME, force_terminal=False))
    it = iter(inputs)

    def ask():
        item = next(it)
        is_exc = isinstance(item, BaseException) or (
            isinstance(item, type) and issubclass(item, BaseException)
        )
        if is_exc:
            raise item
        return item

    ui.ask = ask
    return ui, buf


def fake_result(text="hi"):
    usage = SimpleNamespace(input_tokens=1, output_tokens=2)
    return SimpleNamespace(output=text, usage=usage, all_messages=lambda: ["m"])


def test_ctrl_c_once_hints_twice_exits():
    ui, buf = make_ui([KeyboardInterrupt, KeyboardInterrupt])
    repl(ui, lambda p, h: fake_result())
    out = buf.getvalue()
    assert "Press Ctrl+C again" in out and "Goodbye" in out


def test_ctrl_c_counter_resets_after_input():
    ui, buf = make_ui([KeyboardInterrupt, "/help", KeyboardInterrupt, "exit"])
    repl(ui, lambda p, h: fake_result())
    assert buf.getvalue().count("Press Ctrl+C again") == 2


def test_ctrl_c_during_turn_cancels_only_that_turn():
    ui, buf = make_ui(["slow", "ok", "exit"])
    seen = []

    def run_turn(prompt, history):
        seen.append((prompt, list(history)))
        if prompt == "slow":
            raise KeyboardInterrupt
        return fake_result("answer")

    repl(ui, run_turn)
    out = buf.getvalue()
    assert "Interrupted" in out and "answer" in out
    assert seen[1] == ("ok", [])  # interrupted turn left history untouched


def test_eof_exits_and_errors_dont_kill_session():
    ui, buf = make_ui(["boom", EOFError])

    def run_turn(prompt, history):
        raise RuntimeError("kaput")

    repl(ui, run_turn)
    assert "kaput" in buf.getvalue() and "Goodbye" in buf.getvalue()


def test_clear_resets_history():
    ui, _ = make_ui(["a", "/clear", "b", "exit"])
    seen = []

    def run_turn(prompt, history):
        seen.append(list(history))
        return fake_result()

    repl(ui, run_turn)
    assert seen == [[], []]
