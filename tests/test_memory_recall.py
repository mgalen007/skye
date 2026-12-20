from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

import tools.memory_tools  # noqa: F401
from agent.core import skye
from agent.deps import SkyeDeps
from main import repl
from memory.recall import recall_instructions
from memory.store import MemoryStore
from tests.fakes import FakeEmbedder
from tests.test_main import fake_result, make_ui


def recording_model(seen, calls=()):
    queue = list(calls)

    def fn(messages, info):
        seen.append(info.instructions or "")
        if queue:
            return ModelResponse(parts=[ToolCallPart(*queue.pop(0))])
        return ModelResponse(parts=[TextPart("ok")])

    return FunctionModel(fn)


async def turn(deps, prompt, history, model):
    with skye.override(model=model):
        return await skye.run(
            prompt,
            deps=deps,
            message_history=history,
            instructions=recall_instructions(deps.memory, prompt),
        )


async def test_saved_fact_reaches_a_later_session(tmp_path):
    db = tmp_path / "m.db"
    deps = SkyeDeps(workspace_root=tmp_path, memory=MemoryStore(db, FakeEmbedder()))
    save = [("remember_fact", {"fact": "The user's dog is Rex"})]
    await turn(deps, "my dog is Rex", [], recording_model([], save))
    deps.memory.close()

    seen = []
    deps = SkyeDeps(workspace_root=tmp_path, memory=MemoryStore(db, FakeEmbedder()))
    await turn(deps, "what is my dog called?", [], recording_model(seen))
    assert "- The user's dog is Rex" in seen[0]


async def test_recalled_facts_do_not_accumulate_across_turns(tmp_path):
    store = MemoryStore(":memory:", FakeEmbedder())
    store.add("alpha fact")
    deps = SkyeDeps(workspace_root=tmp_path, memory=store)
    seen = []
    first = await turn(deps, "alpha", [], recording_model(seen))
    store.delete(1)
    store.add("beta fact")
    await turn(deps, "beta", first.all_messages(), recording_model(seen))
    assert "alpha fact" in seen[0]
    assert "beta fact" in seen[1] and "alpha fact" not in seen[1]


def test_recall_is_silent_when_empty_or_broken():
    assert recall_instructions(None, "x") is None
    store = MemoryStore(":memory:", FakeEmbedder())
    assert recall_instructions(store, "x") is None
    store.close()
    assert recall_instructions(store, "x") is None


def test_memory_commands():
    store = MemoryStore(":memory:", FakeEmbedder())
    store.add("I like [bold]tea")
    ui, buf = make_ui(["/memory", "/forget", "/forget 9", "/forget 1", "/memory", "exit"])
    repl(ui, lambda p, h: fake_result(), memory=store)
    out = buf.getvalue()
    assert "I like [bold]tea" in out and "Usage: /forget" in out
    assert "No memory with id 9" in out and "Forgot memory 1" in out
    assert "Nothing remembered yet" in out and store.count() == 0


def test_memory_commands_without_memory():
    ui, buf = make_ui(["/memory", "exit"])
    repl(ui, lambda p, h: fake_result())
    assert "Memory is not available" in buf.getvalue()
