from io import StringIO

from rich.console import Console

from agent.core import skye
from agent.deps import SkyeDeps
from tests.test_agent import scripted
from ui.console import THEME, SkyeUI, describe_tool_call


def make_ui():
    buf = StringIO()
    return SkyeUI(Console(file=buf, width=100, theme=THEME, force_terminal=False)), buf


def test_describe_tool_call():
    assert describe_tool_call("write_file", {"path": "a/b.md"}) == ("✍️ ", "writing a/b.md")
    assert describe_tool_call("mystery", {})[1] == "mystery"
    assert describe_tool_call("fetch_page", {"url": "u" * 100})[1].endswith("…")


async def test_event_handler_reports_tools(tmp_path):
    ui, buf = make_ui()
    calls = [("make_dir", {"path": "d"}), ("write_file", {"path": "d/x.md", "content": "hi"})]
    with skye.override(model=scripted(calls)):
        with ui.thinking() as elapsed:
            result = await skye.run(
                "go", deps=SkyeDeps(workspace_root=tmp_path), event_stream_handler=ui.event_handler
            )
        ui.answer(result.output, elapsed(), "1 tokens")
    out = buf.getvalue()
    assert "creating folder d" in out and "writing d/x.md" in out
    assert ui.tool_calls == 2
    assert "Skye" in out


def test_banner_help_error():
    ui, buf = make_ui()
    ui.banner("m", "/w")
    ui.help()
    ui.error("boom")
    out = buf.getvalue()
    assert "/help" in out and "boom" in out and "workspace" in out


async def test_retry_is_shown(tmp_path):
    ui, buf = make_ui()
    calls = [("write_file", {"path": "../x", "content": "c"})]
    with skye.override(model=scripted(calls)):
        with ui.thinking():
            await skye.run(
                "go",
                deps=SkyeDeps(workspace_root=tmp_path / "w"),
                event_stream_handler=ui.event_handler,
            )
    assert "retrying" in buf.getvalue()
