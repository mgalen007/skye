from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from agent.approvals import run_with_approvals
from agent.core import skye
from agent.deps import SkyeDeps
from agent.trimming import OMITTED, TrimHistory, size, trim


def turn(n, result_chars=0, text_chars=0, system=False):
    """One past turn: prompt, tool call, tool result, reply."""
    first = [SystemPromptPart("SYSTEM RULES")] if system else []
    return [
        ModelRequest(parts=[*first, UserPromptPart(f"question {n}" + "q" * text_chars)]),
        ModelResponse(parts=[ToolCallPart("read_file", {"path": "a"}, tool_call_id=f"c{n}")]),
        ModelRequest(parts=[ToolReturnPart("read_file", "r" * result_chars, f"c{n}")]),
        ModelResponse(parts=[TextPart(f"answer {n}")]),
    ]


def prompts(messages):
    return [p.content[:10] for m in messages for p in m.parts if p.part_kind == "user-prompt"]


def assert_pairs_intact(messages):
    calls, returns = [
        {p.tool_call_id for m in messages for p in m.parts if p.part_kind == kind}
        for kind in ("tool-call", "tool-return")
    ]
    assert calls == returns


def test_small_history_is_returned_unchanged():
    messages = turn(1, 100, system=True) + turn(2, 100)
    assert trim(messages, 10_000) is messages
    assert trim(messages, 0) is messages


def test_old_tool_results_are_shortened_before_any_turn_is_dropped():
    messages = turn(1, 5_000, system=True) + turn(2, 5_000)
    out = trim(messages, 7_000)
    assert prompts(out) == ["question 1", "question 2"]
    assert out[2].parts[0].content == OMITTED
    assert len(out[6].parts[0].content) == 5_000  # the current turn is untouched
    assert len(messages[2].parts[0].content) == 5_000  # and so is the original


def test_oldest_turns_are_dropped_keeping_the_system_prompt():
    messages = turn(1, text_chars=3_000, system=True) + turn(2, text_chars=3_000) + turn(3)
    out = trim(messages, 4_000)
    assert prompts(out) == ["question 2", "question 3"]
    assert out[0].parts[0].content == "SYSTEM RULES"
    assert size(out) <= 4_000
    assert_pairs_intact(out)


def test_current_turn_is_kept_even_when_over_budget():
    messages = turn(1, text_chars=500, system=True) + turn(2, 9_000)
    out = trim(messages, 1_000)
    assert prompts(out) == ["question 2"]
    assert out[0].parts[0].content == "SYSTEM RULES"
    assert len(out[2].parts[0].content) == 9_000
    assert_pairs_intact(out)


async def test_model_gets_the_trimmed_history_and_the_conversation_stays_whole(tmp_path):
    sent = []

    async def stream(messages, info):
        sent.append(messages)
        yield "done"

    async def ignore_events(ctx, events):
        async for _ in events:
            pass

    history = turn(1, text_chars=90_000, system=True) + turn(2)
    deps = SkyeDeps(workspace_root=tmp_path)
    with skye.override(model=FunctionModel(stream_function=stream)):
        result = await skye.run(
            "next", deps=deps, message_history=history, event_stream_handler=ignore_events
        )

    assert prompts(sent[0]) == ["question 2", "next"]
    assert sent[0][0].parts[0].content == "SYSTEM RULES"
    assert deps.history_trimmed
    assert prompts(result.all_messages())[0] == "question 1"
    assert len(result.all_messages()) == len(history) + 2


def test_approval_resume_keeps_the_whole_current_turn(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("x")
    sent = []

    async def stream(messages, info):
        sent.append(messages)
        if len(sent) == 1:
            yield {0: DeltaToolCall("delete_file", '{"path": "a.txt"}', tool_call_id="d1")}
        else:
            yield "done"

    async def ignore_events(ctx, events):
        async for _ in events:
            pass

    import tools.files  # noqa: F401  (registers delete_file)

    trimmer = next(c for c in skye.root_capability.capabilities if isinstance(c, TrimHistory))
    monkeypatch.setattr(trimmer, "budget", 10)
    deps = SkyeDeps(workspace_root=tmp_path)

    def step(prompt, messages, approvals, usage):
        return skye.run_sync(
            prompt,
            deps=deps,
            message_history=messages,
            deferred_tool_results=approvals,
            usage=usage,
            event_stream_handler=ignore_events,
        )

    with skye.override(model=FunctionModel(stream_function=stream)):
        history = turn(1, system=True)
        run_with_approvals(step, lambda *a: True, history, "remove it")

    assert not (tmp_path / "a.txt").exists()
    assert prompts(sent[-1]) == ["remove it"]
    assert sent[-1][0].parts[0].content == "SYSTEM RULES"
    assert_pairs_intact(sent[-1])
