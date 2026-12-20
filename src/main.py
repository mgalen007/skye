import asyncio
import os
import sys
from collections.abc import Callable

from memory.profile import QUESTIONS
from ui.console import SkyeUI
from ui.onboarding import onboard

EXIT_WORDS = {"exit", "quit", ":q", "/exit", "/quit"}


def repl(ui: SkyeUI, run_turn: Callable[[str, list], object], memory=None, sessions=None) -> None:
    """Interactive loop. `run_turn(prompt, history)` returns an object with
    .output, .all_messages() and .usage. Ctrl+C never produces a traceback:

    - at the prompt: first press shows a hint, a second consecutive press exits
    - during a turn: the turn is cancelled and you are back at the prompt
    """
    message_history: list = []
    session_id: int | None = None  # the saved session this conversation belongs to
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
            message_history, session_id = [], None
            ui.info("Conversation cleared.")
            continue
        command, _, argument = prompt.partition(" ")
        if command in ("/memory", "/forget", "/profile", "/onboard"):
            memory_command(ui, memory, command, argument.strip())
            continue
        if command in ("/sessions", "/resume", "/delete"):
            try:
                message_history, session_id = session_command(
                    ui, sessions, command, argument.strip(), message_history, session_id
                )
            except KeyboardInterrupt:
                ui.info("Interrupted.")
            except Exception as e:  # e.g. a session this version can't read
                ui.error(f"Could not do that: {type(e).__name__}")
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
        if sessions is not None:
            try:
                session_id = sessions.save(session_id, message_history)
            except KeyboardInterrupt:
                ui.info("Interrupted. The last reply was not saved.")
            except Exception as e:  # losing autosave must not end the conversation
                ui.info(f"Could not save this session: {e}")

    ui.info("Goodbye.")


def memory_command(ui: SkyeUI, memory, command: str, argument: str) -> None:
    if memory is None:
        ui.info("Memory is not available.")
    elif command == "/profile":
        profile = memory.profile()
        ui.profile(
            [(label, profile[key]) for key, (label, _) in QUESTIONS.items() if key in profile]
        )
    elif command == "/onboard":
        onboard(ui, memory)
    elif command == "/memory":
        ui.memories(memory.all())
    elif not argument.isdecimal():
        ui.info("Usage: /forget <id>  (see /memory for ids)")
    elif memory.delete(int(argument)):
        # The fact may still be in this conversation's history.
        ui.info(
            f"Forgot memory {argument}. Use /clear to drop it from this conversation, "
            "and /delete any saved sessions that mention it."
        )
    else:
        ui.info(f"No memory with id {argument}.")


def session_command(ui: SkyeUI, sessions, command: str, argument: str, history: list, current):
    """Handle /sessions, /resume and /delete. Returns the (history, session id) to use."""
    if sessions is None:
        ui.info("Saved sessions are off.")
    elif command == "/sessions":
        ui.sessions(sessions.all(), current)
    elif not argument.isdecimal():
        ui.info(f"Usage: {command} <id>  (see /sessions for ids)")
    elif command == "/resume":
        loaded = sessions.load(int(argument))
        if loaded is None:
            ui.info(f"No session with id {argument}.")
        else:
            ui.resumed(argument, loaded)
            return loaded, int(argument)
    elif not sessions.delete(int(argument)):
        ui.info(f"No session with id {argument}.")
    elif int(argument) == current:
        # Keeping the history would save the deleted conversation again next turn.
        ui.info(f"Deleted session {argument} and started a new conversation.")
        return [], None
    else:
        ui.info(f"Deleted session {argument}.")
    return history, current


def open_sessions(ui: SkyeUI, memory):
    """Saved sessions need the memory key. Set SKYE_SAVE_SESSIONS=0 to turn them off."""
    if memory is None or os.getenv("SKYE_SAVE_SESSIONS", "1") == "0":
        return None
    try:
        from session.history import SessionStore

        return SessionStore(memory.path, memory.cipher)
    except Exception as e:
        ui.info(f"Saved sessions disabled: {e}")
        return None


def open_memory(ui: SkyeUI, interactive: bool):
    """Return an unlocked MemoryStore, or None (with a message saying why).

    Call outside any spinner: it may prompt for a passphrase.
    """
    from agent.deps import memory_db_path
    from memory.embedder import LocalEmbedder
    from memory.store import MemoryStore
    from memory.vault import VaultLocked, open_cipher

    def ask(message: str) -> str | None:
        try:
            return ui.console.input(f"{message}: ", password=True, markup=False)
        except EOFError, KeyboardInterrupt:
            ui.console.print()
            return None

    def on_download():
        ui.info("Downloading the memory model (about 30 MB, one time)…")

    path = memory_db_path()
    try:
        cipher = open_cipher(path, ask if interactive else None)
        return MemoryStore(path, LocalEmbedder(on_download), cipher)
    except VaultLocked as e:
        ui.info(f"Memory is off for this session. {e}")
    except Exception as e:
        ui.info(f"Memory disabled: {e}")
    return None


def maybe_onboard(ui: SkyeUI, memory, interactive: bool) -> None:
    """Offer the profile questions once. Piped runs don't use up that one offer."""
    if memory is not None and interactive and not memory.onboarded:
        onboard(ui, memory)


def main() -> None:
    ui = SkyeUI()

    # Heavy imports (pydantic_ai, trafilatura, ...) take a few seconds; show a loader meanwhile.
    with ui.console.status("[skye]Initializing Skye…[/skye]", spinner="dots") as status:
        status.update("[skye]Loading agent framework…[/skye]")
        from pydantic_ai import UsageLimits

        from agent.approvals import run_with_approvals
        from agent.core import API_KEY, MAX_REQUESTS, MODEL_NAME, skye

        status.update("[skye]Loading tools…[/skye]")
        import tools.fetch  # noqa: F401  (registers tools on the agent)
        import tools.files  # noqa: F401
        import tools.memory_tools  # noqa: F401
        from agent.deps import SkyeDeps
        from memory.recall import recall_instructions

    if not API_KEY:
        ui.error("OPENROUTER_API_KEY is not set. Copy .env.example to .env and add your key.")
        return

    deps = SkyeDeps(memory=open_memory(ui, interactive=sys.stdin.isatty()))

    ui.banner(MODEL_NAME, str(deps.workspace_root))

    maybe_onboard(ui, deps.memory, interactive=sys.stdin.isatty())

    # One persistent event loop so the HTTP client is reused across turns, while each turn
    # is still interruptible with Ctrl+C (Runner.run turns SIGINT into KeyboardInterrupt).
    with asyncio.Runner() as runner:

        def run_turn(prompt: str, history: list):
            # The first memory search loads the embedding model (blocking is fine here:
            # nothing else is running between turns).
            recalled = recall_instructions(deps.memory, prompt)

            def step(user_prompt, messages, approvals, usage):
                return runner.run(
                    skye.run(
                        user_prompt,
                        deps=deps,
                        message_history=messages,
                        deferred_tool_results=approvals,
                        instructions=recalled,
                        usage=usage,
                        usage_limits=UsageLimits(request_limit=MAX_REQUESTS),
                        event_stream_handler=ui.event_handler,
                    )
                )

            deps.history_trimmed = False
            result = run_with_approvals(step, ui.confirm, history, prompt)
            if deps.history_trimmed:
                ui.info("Long conversation: older parts were left out of this request.")
            return result

        repl(ui, run_turn, memory=deps.memory, sessions=open_sessions(ui, deps.memory))


if __name__ == "__main__":
    main()
