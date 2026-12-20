"""Startup check for the local provider, so problems show up before the first message."""

import re

import httpx

DEFAULT_CONTEXT = 4096  # Ollama's default on machines without a large GPU
# Room taken by the system prompt, tool definitions and recalled memory.
OVERHEAD_TOKENS = 1800
CHARS_PER_TOKEN = 3  # deliberately low: overflowing is silent, under-filling is harmless
MIN_CHARS, MAX_CHARS = 1_000, 80_000
TOOL_CALL_TEXT = re.compile(r'\{\s*"name"\s*:\s*"\w+"\s*,\s*"arguments"\s*:')


class OllamaNotReady(Exception):
    pass


def check(url: str, model: str, client: httpx.Client | None = None) -> int:
    """Load `model` and return the context length Ollama gave it.

    Raises OllamaNotReady if the server is down, or the model is missing or can't call tools.
    """
    root = url.rstrip("/").removesuffix("/v1")
    client = client or httpx.Client(timeout=300)  # a first load can take minutes on a CPU
    try:
        with client:
            shown = client.post(f"{root}/api/show", json={"model": model})
            if shown.status_code == 404:
                raise OllamaNotReady(f"Model '{model}' is not installed. Run: ollama pull {model}")
            shown.raise_for_status()
            if "tools" not in shown.json().get("capabilities", []):
                raise OllamaNotReady(f"Model '{model}' can't call tools. Pick another one.")
            client.post(f"{root}/api/generate", json={"model": model}).raise_for_status()
            loaded = client.get(f"{root}/api/ps").raise_for_status().json()["models"]
    except httpx.ConnectError as e:
        raise OllamaNotReady(f"Can't reach Ollama at {root}. Start it with: ollama serve") from e
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise OllamaNotReady(f"Ollama did not answer as expected: {e}") from e

    names = {model, f"{model}:latest"}
    return next(
        (m["context_length"] for m in loaded if m["name"] in names and m.get("context_length")),
        DEFAULT_CONTEXT,
    )


def history_budget(context: int, max_output: int) -> int:
    """Characters of conversation that fit beside the fixed overhead and the reply."""
    chars = (context - max_output - OVERHEAD_TOKENS) * CHARS_PER_TOKEN
    return max(MIN_CHARS, min(chars, MAX_CHARS))


def looks_like_tool_call(text: str) -> bool:
    """Some local models write a tool call as plain text, so nothing runs."""
    return TOOL_CALL_TEXT.search(text) is not None
