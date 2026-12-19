import asyncio

from pydantic_ai import UsageLimits

import tools.fetch  # noqa: F401  (registers tools on the agent)
import tools.files  # noqa: F401
from agent.core import API_KEY, MAX_REQUESTS, MODEL_NAME, skye
from agent.deps import SkyeDeps
from agent.errors import describe_error
from ui.console import SkyeUI

EXIT_WORDS = {"exit", "quit", ":q", "/exit", "/quit"}


async def loop(ui: SkyeUI | None = None):
    ui = ui or SkyeUI()
    if not API_KEY:
        ui.error("OPENROUTER_API_KEY is not set. Copy .env.example to .env and add your key.")
        return

    deps = SkyeDeps()
    message_history = []
    ui.banner(MODEL_NAME, str(deps.workspace_root))

    while True:
        try:
            prompt = ui.ask()
        except (EOFError, KeyboardInterrupt):
            break
        if not prompt:
            continue
        if prompt.lower() in EXIT_WORDS:
            break
        if prompt == "/help":
            ui.help()
            continue
        if prompt == "/clear":
            message_history = []
            ui.info("Conversation cleared.")
            continue
        try:
            with ui.thinking() as elapsed:
                result = await skye.run(
                    prompt,
                    deps=deps,
                    message_history=message_history,
                    usage_limits=UsageLimits(request_limit=MAX_REQUESTS),
                    event_stream_handler=ui.event_handler,
                )
        except Exception as e:  # keep the session alive on API/tool errors
            ui.error(describe_error(e))
            continue
        message_history = result.all_messages()
        usage = result.usage
        tokens = usage.input_tokens + usage.output_tokens
        ui.answer(result.output, elapsed(), f"{tokens:,} tokens · {ui.tool_calls} tool calls")

    ui.info("Goodbye.")


if __name__ == "__main__":
    asyncio.run(loop())
