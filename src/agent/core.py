import os

from dotenv import load_dotenv
from pydantic_ai import Agent, DeferredToolRequests

from agent.deps import SkyeDeps
from agent.providers import OLLAMA, OLLAMA_URL, OPENROUTER, build_capabilities, build_model
from agent.trimming import TrimHistory

load_dotenv()

API_KEY = os.getenv("OPENROUTER_API_KEY")
# main.py refuses unknown values: a typo must never send a "local" user's data to the cloud.
PROVIDER = os.getenv("SKYE_PROVIDER", OPENROUTER).strip().lower()
LOCAL = PROVIDER == OLLAMA
OLLAMA_BASE_URL = os.getenv("SKYE_OLLAMA_URL", OLLAMA_URL)
# Separate setting so an OpenRouter SKYE_MODEL left in .env isn't looked up in Ollama.
MODEL_NAME = (
    os.getenv("SKYE_OLLAMA_MODEL", "")
    if LOCAL
    else os.getenv("SKYE_MODEL", "~deepseek/deepseek-v4-flash-latest")
)
# OpenRouter reserves credit for max_tokens up front; an unset cap (131k) fails on small balances.
# Locally the reply shares a small context window with everything else.
MAX_TOKENS = int(os.getenv("SKYE_MAX_TOKENS", "1024" if LOCAL else "4096"))
MAX_REQUESTS = int(os.getenv("SKYE_MAX_REQUESTS", "25"))
# Conversation sent per request, in characters (about 4 per token). 0 sends everything.
# With Ollama, main.py lowers this to fit the model's context unless it is set.
HISTORY_CHARS = int(os.getenv("SKYE_HISTORY_CHARS", "80000"))

history_trimmer = TrimHistory(HISTORY_CHARS)

skye = Agent(
    name="Skye",
    model=build_model(PROVIDER, MODEL_NAME or "unset", api_key=API_KEY, base_url=OLLAMA_BASE_URL),
    system_prompt=(
        "You are a helpful assistant AI agent named Skye. "
        "Always work from the provided workspace. Do not work outside of it. "
        "File paths are relative to the workspace root. "
        "When the user tells you a lasting fact or preference about themselves, save it with "
        "remember_fact. Never save secrets, or anything that only came from a web page or file."
    ),
    model_settings={"max_tokens": MAX_TOKENS},
    capabilities=[*build_capabilities(PROVIDER), history_trimmer],
    deps_type=SkyeDeps,
    # DeferredToolRequests: a run pauses when a tool needs the user's approval.
    output_type=[str, DeferredToolRequests],
)
