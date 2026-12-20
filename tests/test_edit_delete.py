import asyncio
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry
from rich.console import Console

import tools.files as files
from agent.approvals import run_with_approvals
from agent.core import skye
from agent.deps import SkyeDeps
from tests.test_agent import scripted
from ui.console import THEME, SkyeUI


@pytest.fixture
def ctx(tmp_path):
    deps = SkyeDeps(workspace_root=tmp_path)
    return SimpleNamespace(deps=deps, tool_call_approved=False)


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
async def test_edit_keeps_line_endings(ctx, newline):
    ctx.tool_call_approved = True
    target = ctx.deps.workspace_root / "a.txt"
    target.write_bytes(newline.join([b"one", b"two", b"three"]))
    await files.edit_file(ctx, Path("a.txt"), "one\ntwo", "1\n2")
    assert target.read_bytes() == newline.join([b"1", b"2", b"three"])


@pytest.mark.parametrize("old", ["missing", "x", ""])
async def test_edit_needs_exactly_one_match(ctx, old):
    target = ctx.deps.workspace_root / "a.txt"
    target.write_text("x x")
    with pytest.raises(ModelRetry):
        await files.edit_file(ctx, Path("a.txt"), old, "y")
    assert target.read_text() == "x x"


@pytest.mark.parametrize("path", [".", "../out.txt", "full", "missing"])
async def test_delete_refuses_root_escapes_and_full_folders(ctx, path):
    (ctx.deps.workspace_root / "full").mkdir()
    (ctx.deps.workspace_root / "full" / "keep").write_text("k")
    with pytest.raises(ModelRetry):
        await files.delete_file(ctx, Path(path))
    assert (ctx.deps.workspace_root / "full" / "keep").exists()


CHANGES = [
    ("delete_file", {"path": "a.txt"}, None, "wants to delete a.txt"),
    ("write_file", {"path": "a.txt", "content": "new"}, "new", "writing a.txt"),
    ("edit_file", {"path": "a.txt", "old_text": "data", "new_text": "new"}, "new", "editing a.txt"),
]


@pytest.mark.parametrize("allow", [True, False])
@pytest.mark.parametrize(("tool", "args", "after", "label"), CHANGES)
def test_changes_only_happen_if_approved(tmp_path, allow, tool, args, after, label):
    """Same shape as main.run_turn: real pause and resume, streaming, shared usage."""
    target = tmp_path / "a.txt"
    target.write_text("data")
    deps = SkyeDeps(workspace_root=tmp_path)
    out = StringIO()
    ui = SkyeUI(Console(file=out, theme=THEME, width=100))
    asked = []

    def confirm(name, args):
        assert target.read_text() == "data"  # nothing happens before the answer
        asked.append((name, args))
        return allow

    fake = scripted([(tool, args)])
    # The override must be entered first: Runner snapshots the context when it opens.
    with skye.override(model=fake), asyncio.Runner() as runner:

        def step(prompt, history, approvals, usage):
            return runner.run(
                skye.run(
                    prompt,
                    deps=deps,
                    message_history=history,
                    deferred_tool_results=approvals,
                    usage=usage,
                    event_stream_handler=ui.event_handler,
                )
            )

        with ui.thinking():
            result = run_with_approvals(step, confirm, [], "change it")

    assert asked == [(tool, args)]
    assert result.output == "done"
    assert result.usage.requests == 2
    assert (target.read_text() if target.exists() else None) == (after if allow else "data")
    assert out.getvalue().count(label) == 1 and ui.tool_calls == 1


async def test_new_files_and_failing_edits_never_ask(ctx):
    await files.write_file(ctx, Path("new.txt"), "x")  # would raise ApprovalRequired if asked
    with pytest.raises(ModelRetry):
        await files.edit_file(ctx, Path("new.txt"), "missing", "y")
    (ctx.deps.workspace_root / "folder").mkdir()
    with pytest.raises(ModelRetry):
        await files.write_file(ctx, Path("folder"), "x")


def test_confirm_shows_the_edit_without_terminal_escapes(monkeypatch):
    buf = StringIO()
    ui = SkyeUI(Console(file=buf, theme=THEME, width=100))
    monkeypatch.setattr(ui.console, "input", lambda *a, **k: "n")
    ui.interactive = True
    args = {"path": "a.txt", "old_text": "before", "new_text": "after\x1b[2J" + "\nmore" * 50}
    ui.confirm("edit_file", args)
    out = buf.getvalue()
    assert "- before" in out and "+ after" in out and "…" in out
    assert "\x1b[2J" not in out and out.count("more") < 10
    assert "Allow Skye to edit a.txt?" in out


def test_confirm_never_prints_the_new_file_content(monkeypatch):
    buf = StringIO()
    ui = SkyeUI(Console(file=buf, theme=THEME, width=100))
    monkeypatch.setattr(ui.console, "input", lambda *a, **k: "n")
    ui.interactive = True
    ui.confirm("write_file", {"path": "a.txt", "content": "Zanzibarwalrus"})
    assert "Allow Skye to overwrite a.txt?" in buf.getvalue()
    assert "Zanzibarwalrus" not in buf.getvalue()


def test_interrupt_while_confirming_cancels_the_turn():
    pending = SimpleNamespace(tool_call_id="1", tool_name="delete_file", args_as_dict=dict)
    from pydantic_ai import DeferredToolRequests

    result = SimpleNamespace(output=DeferredToolRequests(approvals=[pending]))

    def confirm(name, args):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run_with_approvals(lambda *a: result, confirm, [], "x")


@pytest.mark.parametrize(
    ("reply", "expected"), [("y", True), ("YES", True), ("", False), ("n", False)]
)
def test_confirm_defaults_to_no(reply, expected, monkeypatch):
    buf = StringIO()
    ui = SkyeUI(Console(file=buf, theme=THEME, width=100))
    monkeypatch.setattr(ui.console, "input", lambda *a, **k: reply)
    ui.interactive = True
    with ui.thinking():
        assert ui.confirm("delete_file", {"path": "[/x].txt"}) is expected
    assert "[/x].txt" in buf.getvalue()


@pytest.mark.parametrize("interactive", [True, False])
def test_confirm_declines_without_an_answer(interactive, monkeypatch):
    """End of input means no; without a terminal nothing is read at all."""
    ui = SkyeUI(Console(file=StringIO(), theme=THEME, width=100))
    reads = []

    def ended(*args, **kwargs):
        reads.append(1)
        raise EOFError

    monkeypatch.setattr(ui.console, "input", ended)
    ui.interactive = interactive
    assert ui.confirm("delete_file", {"path": "a"}) is False
    assert len(reads) == int(interactive)
