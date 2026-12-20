import tools.memory_tools  # noqa: F401
from agent.core import skye
from agent.deps import SkyeDeps
from memory.store import MemoryStore
from tests.fakes import FakeEmbedder
from tests.test_agent import scripted
from tests.test_ui import make_ui


async def run(deps, fact, **kwargs):
    with skye.override(model=scripted([("remember_fact", {"fact": fact})])):
        return await skye.run("hi", deps=deps, **kwargs)


def tool_returns(result):
    return [
        p.content for m in result.all_messages() for p in m.parts if p.part_kind == "tool-return"
    ]


async def test_remember_fact_saves_and_is_shown(tmp_path):
    store = MemoryStore(":memory:", FakeEmbedder())
    ui, buf = make_ui()
    deps = SkyeDeps(workspace_root=tmp_path, memory=store)
    with ui.thinking():
        # "[/x]" would raise a MarkupError if the label were not escaped.
        await run(deps, "User likes [/x] tags", event_stream_handler=ui.event_handler)
    assert [m.text for m in store.all()] == ["User likes [/x] tags"]
    assert "remembering User likes [/x] tags" in buf.getvalue()


async def test_remember_fact_without_memory(tmp_path):
    result = await run(SkyeDeps(workspace_root=tmp_path), "x")
    assert "not available" in tool_returns(result)[0]
