"""Which model Skye talks to: OpenRouter (default) or, opt-in, a local Ollama server."""

from pydantic_ai.capabilities import WebSearch
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.providers.openai import OpenAIProvider

OPENROUTER = "openrouter"
OLLAMA = "ollama"
PROVIDERS = (OPENROUTER, OLLAMA)
OLLAMA_URL = "http://localhost:11434/v1"


def build_model(provider: str, name: str, *, api_key: str = "", base_url: str = OLLAMA_URL):
    if provider == OLLAMA:
        return OllamaModel(name, provider=OllamaProvider(base_url=base_url))
    return OpenAIResponsesModel(
        model_name=name,
        provider=OpenAIProvider(
            base_url="https://openrouter.ai/api/v1",
            # Placeholder keeps imports working (tests); main.py checks the real key.
            api_key=api_key or "unset",
        ),
    )


def build_capabilities(provider: str) -> list:
    # Ollama has no built-in web search, and asking for it raises on every request.
    return [] if provider == OLLAMA else [WebSearch()]
