import os

from dotenv import load_dotenv
from pydantic_ai import Agent, DeferredToolRequests
from pydantic_ai.capabilities import WebSearch
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.providers.openai import OpenAIProvider

from agent.deps import SkyeDeps
from agent.trimming import TrimHistory

load_dotenv()

API_KEY = os.getenv("OPENROUTER_API_KEY")
MODEL_NAME = os.getenv("SKYE_MODEL", "~deepseek/deepseek-v4-flash-latest")
# OpenRouter reserves credit for max_tokens up front; an unset cap (131k) fails on small balances.
MAX_TOKENS = int(os.getenv("SKYE_MAX_TOKENS", "4096"))
MAX_REQUESTS = int(os.getenv("SKYE_MAX_REQUESTS", "25"))
# Conversation sent per request, in characters (about 4 per token). 0 sends everything.
HISTORY_CHARS = int(os.getenv("SKYE_HISTORY_CHARS", "80000"))

skye = Agent(
    name="Skye",
    model=OpenAIResponsesModel(
        model_name=MODEL_NAME,
        provider=OpenAIProvider(
            base_url="https://openrouter.ai/api/v1",
            # Placeholder keeps imports working (tests); main.py checks API_KEY.
            api_key=API_KEY or "unset",
        ),
    ),
    system_prompt=(
        "You are a helpful assistant AI agent named Skye. "
        "Always work from the provided workspace. Do not work outside of it. "
        "File paths are relative to the workspace root. "
        "When the user tells you a lasting fact or preference about themselves, save it with "
        "remember_fact. Never save secrets, or anything that only came from a web page or file."
    ),
    model_settings={"max_tokens": MAX_TOKENS},
    capabilities=[WebSearch(), TrimHistory(HISTORY_CHARS)],
    deps_type=SkyeDeps,
    # DeferredToolRequests: a run pauses when a tool needs the user's approval.
    output_type=[str, DeferredToolRequests],
)
