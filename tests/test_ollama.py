import json
from types import SimpleNamespace

import httpx
import pytest
from pydantic_ai import Agent, models
from pydantic_ai.capabilities import WebSearch
from pydantic_ai.messages import (
    ModelRequest,
    ModelResponse,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)

import main
from agent import ollama
from agent.core import history_trimmer, skye
from agent.providers import OLLAMA, OPENROUTER, build_capabilities, build_model
from agent.trimming import CUT, OMITTED, TrimHistory, cap_results, size
from session.history import SessionStore
from tests.fakes import CIPHER
from tests.test_main import make_ui

URL = "http://localhost:11434/v1"


def server(capabilities=("completion", "tools"), installed=True, context=8192):
    def handle(request):
        if request.url.path == "/api/show":
            if not installed:
                return httpx.Response(404, json={"error": "not found"})
            return httpx.Response(200, json={"capabilities": list(capabilities)})
        if request.url.path == "/api/ps":
            return httpx.Response(
                200, json={"models": [{"name": "m:latest", "context_length": context}]}
            )
        return httpx.Response(200, json={})

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_check_returns_the_loaded_context_length():
    assert ollama.check(URL, "m", server(context=16384)) == 16384


@pytest.mark.parametrize(
    ("client", "message"),
    [
        (server(installed=False), "ollama pull m"),
        (server(capabilities=["completion"]), "can't call tools"),
    ],
)
def test_check_explains_unusable_models(client, message):
    with pytest.raises(ollama.OllamaNotReady, match=message):
        ollama.check(URL, "m", client)


def test_check_explains_a_stopped_server():
    def refuse(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(ollama.OllamaNotReady, match="ollama serve"):
        ollama.check(URL, "m", httpx.Client(transport=httpx.MockTransport(refuse)))


def test_history_budget_fits_the_context():
    assert ollama.history_budget(4096, 1024) == (4096 - 1024 - 1800) * 3
    assert ollama.history_budget(2048, 1024) == ollama.MIN_CHARS
    assert ollama.history_budget(1_000_000, 1024) == ollama.MAX_CHARS


@pytest.mark.parametrize("model", ["", "gpt-oss:120b-cloud"])
def test_local_mode_needs_a_local_model(model):
    ui, _ = make_ui([])
    assert main.use_ollama(ui, ollama, URL, model, 1024, TrimHistory(80_000)) is None


def test_current_tool_results_are_cut_without_touching_the_original():
    message = ModelRequest(parts=[ToolReturnPart("read_file", "r" * 5_000, "c1")])
    history = [ModelRequest(parts=[UserPromptPart("read it")]), message]
    out = cap_results(history, 1_000)
    assert out[1].parts[0].content == "r" * 1_000 + CUT
    assert len(message.parts[0].content) == 5_000
    assert cap_results(history, 0) is history


def test_web_search_is_only_offered_by_openrouter():
    assert build_capabilities(OLLAMA) == []
    assert isinstance(build_capabilities(OPENROUTER)[0], WebSearch)


async def test_a_session_saved_on_openrouter_can_be_sent_to_ollama(monkeypatch):
    """Offline: the real request mapping runs, against a fake HTTP server."""
    from tests.test_sessions import provider_history

    sent = []

    def handle(request):
        sent.append(json.loads(request.content))
        reply = {"index": 0, "finish_reason": "stop"}
        reply["message"] = {"role": "assistant", "content": "ok"}
        return httpx.Response(
            200,
            json={"id": "1", "object": "chat.completion", "created": 0, "model": "m"}
            | {"choices": [reply]},
        )

    store = SessionStore(":memory:", CIPHER)
    history = store.load(store.save(None, provider_history()))
    model = build_model(OLLAMA, "m", base_url=URL)
    model.client._client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", True)
    agent = Agent(model, capabilities=build_capabilities(OLLAMA))

    result = await agent.run("again", message_history=history)

    assert result.output == "ok"
    assert [m["role"] for m in sent[0]["messages"]][-1] == "user"
    assert not any("web_search" in json.dumps(m.get("tool_calls", [])) for m in sent[0]["messages"])


def test_tool_calls_written_as_text_are_spotted():
    assert ollama.looks_like_tool_call('{"name": "list_dir", "arguments": {}}')
    # Seen from phi4-mini: a greeting followed by a list of calls.
    assert ollama.looks_like_tool_call('Hi!\n\n[{"name": "read_file", "arguments": {}}]')
    assert not ollama.looks_like_tool_call('{"name": "Ada", "age": 36}')


class StubOllama:
    OllamaNotReady = ollama.OllamaNotReady
    history_budget = staticmethod(ollama.history_budget)

    def __init__(self, result):
        self.result = result

    def check(self, url, model):
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


@pytest.mark.parametrize("explicit", [None, "50000"])
def test_requests_are_sized_to_the_model(monkeypatch, explicit):
    monkeypatch.delenv("SKYE_HISTORY_CHARS", raising=False)
    if explicit:
        monkeypatch.setenv("SKYE_HISTORY_CHARS", explicit)
    trimmer = TrimHistory(50_000)
    ui, _ = make_ui([])

    assert main.use_ollama(ui, StubOllama(4096), URL, "m", 1024, trimmer) == 4096

    budget = ollama.history_budget(4096, 1024)
    assert trimmer.budget == (50_000 if explicit else budget)
    assert trimmer.max_result_chars == budget


def test_ctrl_c_while_loading_the_model_is_handled():
    ui, buf = make_ui([])
    stub = StubOllama(KeyboardInterrupt())
    assert main.use_ollama(ui, stub, URL, "m", 1024, TrimHistory(1)) is None
    assert "Cancelled" in buf.getvalue()


def test_the_trimmer_main_adjusts_is_the_one_the_agent_uses():
    assert history_trimmer in skye.root_capability.capabilities


async def test_several_reads_in_one_turn_stay_within_a_small_context():
    def step(n):
        return [
            ModelResponse(parts=[ToolCallPart("read_file", {"path": "a"}, f"c{n}")]),
            ModelRequest(parts=[ToolReturnPart("read_file", "r" * 5_000, f"c{n}")]),
        ]

    history = [ModelRequest(parts=[UserPromptPart("read them")]), *step(1), *step(2), *step(3)]
    sent = []

    async def handler(context):
        sent.append(context.messages)

    deps = SimpleNamespace(history_trimmed=False)
    await TrimHistory(3_000, 2_000).wrap_model_request(
        SimpleNamespace(deps=deps),
        request_context=SimpleNamespace(messages=history),
        handler=handler,
    )

    results = [p.content for m in sent[0] for p in m.parts if p.part_kind == "tool-return"]
    assert results == [OMITTED, OMITTED, "r" * 2_000 + CUT]
    assert size(sent[0]) <= 3_000
    assert len(history[2].parts[0].content) == 5_000 and deps.history_trimmed


def test_parallel_results_share_the_limit():
    parts = [ToolReturnPart("read_file", "r" * 5_000, f"c{n}") for n in range(2)]
    out = cap_results([ModelRequest(parts=parts)], 1_000)
    assert [p.content for p in out[0].parts] == ["r" * 500 + CUT] * 2
