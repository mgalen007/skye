import asyncio
from collections.abc import Callable

from ui.console import SkyeUI

EXIT_WORDS = {"exit", "quit", ":q", "/exit", "/quit"}


def repl(ui: SkyeUI, run_turn: Callable[[str, list], object]) -> None:
    """Interactive loop. `run_turn(prompt, history)` returns an object with
    .output, .all_messages() and .usage. Ctrl+C never produces a traceback:

    - at the prompt: first press shows a hint, a second consecutive press exits
    - during a turn: the turn is cancelled and you are back at the prompt
    """
    message_history: list = []
    interrupted_once = False

    while True:
        try:
            prompt = ui.ask()
        except EOFError:
            break
        except KeyboardInterrupt:
            if interrupted_once:
                ui.console.print()
                break
            interrupted_once = True
            ui.console.print()
            ui.info("Press Ctrl+C again or type /exit to quit.")
            continue
        interrupted_once = False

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
                result = run_turn(prompt, message_history)
        except KeyboardInterrupt:
            ui.console.print()
            ui.info("Interrupted. That request was cancelled; your conversation is intact.")
            continue
        except Exception as e:  # keep the session alive on API/tool errors
            from agent.errors import describe_error

            ui.error(describe_error(e))
            continue

        message_history = result.all_messages()
        usage = result.usage
        tokens = usage.input_tokens + usage.output_tokens
        ui.answer(result.output, elapsed(), f"{tokens:,} tokens · {ui.tool_calls} tool calls")

    ui.info("Goodbye.")


def main() -> None:
    ui = SkyeUI()

    # Heavy imports (pydantic_ai, trafilatura, ...) take a few seconds; show a loader meanwhile.
    with ui.console.status("[skye]Initializing Skye…[/skye]", spinner="dots") as status:
        status.update("[skye]Loading agent framework…[/skye]")
        from pydantic_ai import UsageLimits

        from agent.core import API_KEY, MAX_REQUESTS, MODEL_NAME, skye

        status.update("[skye]Loading tools…[/skye]")
        import tools.fetch  # noqa: F401  (registers tools on the agent)
        import tools.files  # noqa: F401
        from agent.deps import SkyeDeps

        deps = SkyeDeps()

    if not API_KEY:
        ui.error("OPENROUTER_API_KEY is not set. Copy .env.example to .env and add your key.")
        return

    ui.banner(MODEL_NAME, str(deps.workspace_root))

    # One persistent event loop so the HTTP client is reused across turns, while each turn
    # is still interruptible with Ctrl+C (Runner.run turns SIGINT into KeyboardInterrupt).
    with asyncio.Runner() as runner:

        def run_turn(prompt: str, history: list):
            return runner.run(
                skye.run(
                    prompt,
                    deps=deps,
                    message_history=history,
                    usage_limits=UsageLimits(request_limit=MAX_REQUESTS),
                    event_stream_handler=ui.event_handler,
                )
            )

        repl(ui, run_turn)


if __name__ == "__main__":
    main()
