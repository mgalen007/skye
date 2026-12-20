import pytest
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    NativeToolCallPart,
    NativeToolReturnPart,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

import main
from agent.core import skye
from agent.deps import SkyeDeps
from session.history import SessionStore
from tests.fakes import CIPHER, make_store
from tests.test_agent import scripted
from tests.test_main import make_ui

SECRET = "Zanzibarwalrus"


@pytest.fixture
def db(tmp_path):
    return tmp_path / "m.db"


async def converse(tmp_path, prompt, history=None, instructions=None):
    with skye.override(model=scripted([("list_dir", {"path": "."})])):
        return await skye.run(
            prompt,
            deps=SkyeDeps(workspace_root=tmp_path),
            message_history=history,
            instructions=instructions,
        )


async def test_roundtrip_is_encrypted_and_drops_instructions(db, tmp_path):
    result = await converse(tmp_path, f"hi {SECRET}", instructions="- Name: Quokkaperson")
    store = SessionStore(db, CIPHER)
    session_id = store.save(None, result.all_messages())
    store.close()
    raw = db.read_bytes()
    assert SECRET.encode() not in raw

    store = SessionStore(db, CIPHER)
    # Look inside the decrypted blob: the encrypted file would hide it either way.
    (blob,) = store._db.execute("SELECT messages FROM sessions").fetchone()
    plain = CIPHER.decrypt(blob, "session-messages")
    assert SECRET.encode() in plain and b"Quokkaperson" not in plain
    loaded = store.load(session_id)
    assert all(m.instructions is None for m in loaded if isinstance(m, ModelRequest))
    assert len(loaded) == len(result.all_messages())
    assert [(s.title, s.turns) for s in store.all()] == [(f"hi {SECRET}", 1)]
    again = await converse(tmp_path, "and again", history=loaded)  # still a usable history
    assert store.save(session_id, again.all_messages()) == session_id
    assert store.all()[0].turns == 2
    assert store.delete(session_id) and not store.delete(session_id)
    assert store.load(session_id) is None


async def test_repl_autosaves_resumes_and_deletes(db, tmp_path):
    first = await converse(tmp_path, "[bold]first")
    store = SessionStore(db, CIPHER)
    ui, buf = make_ui(
        ["one", "/clear", "two", "/sessions", "/resume 1", "three", "/delete 1", "four", "exit"]
    )
    histories = []

    def run_turn(prompt, history):
        histories.append(len(history))
        result = type("R", (), {})()
        result.output, result.all_messages = "ok", lambda: history + first.all_messages()
        result.usage = type("U", (), {"input_tokens": 1, "output_tokens": 1})()
        return result

    main.repl(ui, run_turn, sessions=store)
    size = len(first.all_messages())
    assert histories == [0, 0, size, 0]  # resume restores; deleting the current one resets
    assert [s.id for s in store.all()] == [2, 3]
    assert "Resumed session 1" in buf.getvalue() and "[bold]first" in buf.getvalue()


def test_bad_arguments_and_disabled():
    ui, buf = make_ui([])
    store = SessionStore(":memory:", CIPHER)
    for command, argument in [("/resume", ""), ("/resume", "9"), ("/delete", "x")]:
        assert main.session_command(ui, store, command, argument, ["h"], 1) == (["h"], 1)
    main.session_command(ui, None, "/sessions", "", [], None)
    out = buf.getvalue()
    assert "Usage: /resume" in out and "No session with id 9" in out and "are off" in out


def test_saving_can_be_turned_off(monkeypatch, db):
    ui, _ = make_ui([])
    memory = make_store(db)
    assert main.open_sessions(ui, memory) is not None
    monkeypatch.setenv("SKYE_SAVE_SESSIONS", "0")
    assert main.open_sessions(ui, memory) is None
    assert main.open_sessions(ui, None) is None


def test_unreadable_session_does_not_crash_the_cli():
    store = SessionStore(":memory:", CIPHER)
    store._db.execute("INSERT INTO sessions (title, messages, turns) VALUES (x'00', x'00', 1)")
    ui, buf = make_ui(["/sessions", "/resume 1", "exit"])
    main.repl(ui, lambda p, h: None, sessions=store)
    assert buf.getvalue().count("Could not do that") == 2 and "Goodbye" in buf.getvalue()


def provider_history():
    """What real providers send; FunctionModel only makes text and tool calls."""
    return [
        ModelRequest(parts=[SystemPromptPart("system"), UserPromptPart("hi")]),
        ModelResponse(
            parts=[
                ThinkingPart("hmm", id="rs_1", signature="sig", provider_name="openai"),
                NativeToolCallPart("web_search", {"q": "x"}, "n1", provider_name="openai"),
                NativeToolReturnPart("web_search", {"hits": [1]}, "n1", provider_name="openai"),
                ToolCallPart("write_file", '{"path": "../x"}', "c1", id="fc_1"),
                ToolCallPart("delete_file", {"path": "a"}, "c2", provider_details={"k": "v"}),
            ],
            provider_response_id="resp_1",
        ),
        ModelRequest(
            parts=[
                RetryPromptPart("outside workspace", tool_name="write_file", tool_call_id="c1"),
                ToolReturnPart("delete_file", "declined", "c2", outcome="denied"),
            ]
        ),
        ModelResponse(parts=[TextPart("done")]),
    ]


def test_every_part_type_a_real_session_holds_survives():
    history = provider_history()
    store = SessionStore(":memory:", CIPHER)
    assert store.load(store.save(None, history)) == history


def test_ctrl_c_while_saving_or_resuming_is_handled():
    class Interrupting(SessionStore):
        def save(self, *args):
            raise KeyboardInterrupt

        def load(self, *args):
            raise KeyboardInterrupt

    ui, buf = make_ui(["hello", "/resume 1", "exit"])
    usage = type("U", (), {"input_tokens": 1, "output_tokens": 1})()
    result = type("R", (), {"output": "ok", "usage": usage, "all_messages": lambda self: []})()
    main.repl(ui, lambda p, h: result, sessions=Interrupting(":memory:", CIPHER))
    assert buf.getvalue().count("Interrupted") == 2 and "Goodbye" in buf.getvalue()
