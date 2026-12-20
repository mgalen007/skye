"""Offline agent tests: a scripted FunctionModel stands in for the LLM (no API key, no cost)."""

import json

import pytest
from pydantic_ai import ModelRetry
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel

import tools.fetch as fetch_mod
import tools.files  # noqa: F401
from agent.core import skye
from agent.deps import SkyeDeps
from agent.errors import describe_error


def scripted(calls):
    """Model that emits the given tool calls one per request, then a final text answer."""
    queue = list(calls)

    def fn(messages, info: AgentInfo):
        if queue:
            name, args = queue.pop(0)
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(parts=[TextPart("done")])

    async def stream_fn(messages, info: AgentInfo):
        if queue:
            name, args = queue.pop(0)
            yield {0: DeltaToolCall(name=name, json_args=json.dumps(args))}
        else:
            yield "done"

    return FunctionModel(fn, stream_function=stream_fn)


async def test_north_star_workflow_writes_one_file_per_person(tmp_path):
    people = ["alice", "bob", "carol"]
    calls = [("make_dir", {"path": "top-3-richest"})] + [
        ("write_file", {"path": f"top-3-richest/{p}.md", "content": f"# {p}"}) for p in people
    ]
    deps = SkyeDeps(workspace_root=tmp_path)
    with skye.override(model=scripted(calls)):
        result = await skye.run("research the richest", deps=deps)
    assert result.output == "done"
    written = sorted(f.name for f in (tmp_path / "top-3-richest").iterdir())
    assert written == [f"{p}.md" for p in people]


async def test_model_cannot_escape_workspace(tmp_path):
    deps = SkyeDeps(workspace_root=tmp_path / "ws")
    calls = [("write_file", {"path": "../evil.txt", "content": "x"})]
    with skye.override(model=scripted(calls)):
        await skye.run("go", deps=deps)  # ModelRetry is fed back to the model, run completes
    assert not (tmp_path / "evil.txt").exists()


def test_fetch_page_handles_failures(monkeypatch):
    with pytest.raises(ModelRetry):
        fetch_mod.fetch_page("ftp://nope")
    monkeypatch.setattr(fetch_mod, "fetch_url", lambda url: None)
    with pytest.raises(ModelRetry):
        fetch_mod.fetch_page("https://example.com")
    monkeypatch.setattr(fetch_mod, "fetch_url", lambda url: "<html/>")
    monkeypatch.setattr(fetch_mod, "extract", lambda *a, **k: None)
    with pytest.raises(ModelRetry):
        fetch_mod.fetch_page("https://example.com")


def test_fetch_page_truncates(monkeypatch):
    monkeypatch.setattr(fetch_mod, "fetch_url", lambda url: "<html/>")
    monkeypatch.setattr(fetch_mod, "extract", lambda *a, **k: "x" * (fetch_mod.MAX_CHARS + 10))
    out = fetch_mod.fetch_page("https://example.com")
    assert out.endswith("[truncated at 20000 characters]")


def test_describe_error_402():
    e = ModelHTTPError(402, "m", body={"message": "credits"})
    assert "credits" in describe_error(e).lower()
