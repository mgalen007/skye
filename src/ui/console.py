"""Rich-powered terminal UI for Skye."""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager

from rich.align import Align
from rich.console import Console, Group
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

THEME = Theme(
    {
        "skye": "bold bright_cyan",
        "user": "bold bright_magenta",
        "tool": "bright_blue",
        "ok": "green",
        "warn": "yellow",
        "err": "bold red",
        "muted": "dim",
    }
)

LOGO = r"""
 ___ _
/ __| |___  _ ___
\__ \ / / || / -_)
|___/_\_\\_, \___|
         |__/
"""

# tool name -> (icon, verb, argument to show)
TOOL_LABELS: dict[str, tuple[str, str, str | None]] = {
    "fetch_page": ("📄", "reading", "url"),
    "write_file": ("✍️ ", "writing", "path"),
    "read_file": ("📖", "reading file", "path"),
    "make_dir": ("📁", "creating folder", "path"),
    "edit_file": ("✏️ ", "editing", "path"),
    "delete_file": ("🗑️ ", "wants to delete", "path"),
    "list_dir": ("🗂️ ", "listing", "path"),
    "get_cwd": ("📍", "checking workspace", None),
    "remember_fact": ("🧠", "remembering", "fact"),
}

COMMANDS = {
    "/help": "show this help",
    "/clear": "start a new conversation",
    "/sessions": "list saved conversations",
    "/resume <id>": "continue a saved conversation",
    "/delete <id>": "delete a saved conversation",
    "/profile": "show what you told Skye about yourself",
    "/onboard": "answer or edit the profile questions",
    "/memory": "list what Skye remembers about you",
    "/forget <id>": "delete one remembered fact",
    "/exit": "quit (also: exit, quit, Ctrl+C)",
}


# tool name -> (question verb, what didn't happen without a terminal)
CONFIRM_VERBS = {
    "write_file": ("overwrite", "overwriting"),
    "edit_file": ("edit", "editing"),
    "delete_file": ("delete", "deleting"),
}
PREVIEW_LINES, PREVIEW_CHARS = 6, 300


def printable(text: str) -> str:
    """Model-written text must not be able to send terminal escapes and disguise a prompt."""
    return "".join(c if c.isprintable() or c in "\n\t" else "�" for c in text)


def preview(text: str, marker: str) -> str:
    """The start of `text`, each line prefixed with `marker`."""
    lines = printable(text[:PREVIEW_CHARS]).split("\n")
    shown = [f"  {marker} {line}" for line in lines[:PREVIEW_LINES]]
    if len(lines) > PREVIEW_LINES or len(text) > PREVIEW_CHARS:
        shown.append(f"  {marker} …")
    return "\n".join(shown)


def describe_tool_call(name: str, args: dict | None) -> tuple[str, str]:
    """Return (icon, label) for a tool call, e.g. ('✍️', 'writing notes/a.md')."""
    icon, verb, key = TOOL_LABELS.get(name, ("🔧", name, None))
    detail = ""
    if key and args and args.get(key) is not None:
        detail = str(args[key])
        if len(detail) > 60:
            detail = detail[:57] + "…"
    return icon, f"{verb} {detail}".strip()


class SkyeUI:
    def __init__(self, console: Console | None = None):
        self.console = console or Console(theme=THEME)
        self.interactive = sys.stdin.isatty()  # can we ask the user questions?
        self._status = None
        self.tool_calls = 0
        self._announced: set[str] = set()

    # ---- static screens -------------------------------------------------
    def banner(self, model: str, workspace: str) -> None:
        info = Table.grid(padding=(0, 1))
        info.add_row(Text("model", style="muted"), Text(model))
        info.add_row(Text("workspace", style="muted"), Text(workspace))
        info.add_row(Text("help", style="muted"), Text("type /help for commands"))
        body = Group(Align.center(Text(LOGO, style="skye")), Align.center(info))
        self.console.print(Panel(body, border_style="skye", padding=(0, 2)))

    def help(self) -> None:
        table = Table(show_header=False, box=None, padding=(0, 2))
        for cmd, desc in COMMANDS.items():
            table.add_row(Text(cmd, style="skye"), desc)
        self.console.print(Panel(table, title="commands", border_style="muted"))

    def error(self, message: str) -> None:
        self.console.print(Panel(message, title="error", border_style="err"))

    def info(self, message: str) -> None:
        self.console.print(Text(message, style="muted"))

    def memories(self, items) -> None:
        if not items:
            self.info("Nothing remembered yet.")
            return
        table = Table(box=None, padding=(0, 2))
        table.add_column("id", style="skye", justify="right")
        table.add_column("fact")
        table.add_column("saved (UTC)", style="muted")
        for m in items:
            table.add_row(str(m.id), Text(m.text), m.created_at[:10])
        self.console.print(Panel(table, title="memory", border_style="muted"))

    def question(self, text: str, current: str | None = None) -> None:
        self.console.print(Text(text, style="skye"))
        if current:
            self.info(f"  current: {current}")

    def reply(self) -> str:
        return self.console.input("[user]❯[/user] ").strip()

    def profile(self, rows: list[tuple[str, str]]) -> None:
        if not rows:
            self.info("No profile yet. Run /onboard to create one.")
            return
        table = Table(show_header=False, box=None, padding=(0, 2))
        for label, value in rows:
            table.add_row(Text(label, style="skye"), Text(value))
        self.console.print(Panel(table, title="profile", border_style="muted"))

    def confirm(self, tool_name: str, args: dict) -> bool:
        """Ask before a tool destroys or changes a file. Anything but y/yes means no.

        Ctrl+C propagates, cancelling the turn.
        """
        target = printable(str(args.get("path", "")))
        verb, doing = CONFIRM_VERBS.get(tool_name, ("run " + tool_name + " on", "running"))
        if not self.interactive:  # piped input must not be read as the answer
            self.console.print(Text(f"Not {doing} {target}: no terminal to confirm on.", "warn"))
            return False
        if self._status is not None:
            self._status.stop()  # the spinner would redraw over the question
        try:
            if tool_name == "edit_file":  # show the change being approved
                self.console.print(Text(preview(str(args.get("old_text", "")), "-"), style="err"))
                self.console.print(Text(preview(str(args.get("new_text", "")), "+"), style="ok"))
            self.console.print(Text(f"Allow Skye to {verb} {target}?", style="warn"))
            try:
                reply = self.console.input("[user]❯[/user] (y/N) ")
            except EOFError:
                reply = ""
            allowed = reply.strip().lower() in ("y", "yes")
            self.console.print(Text("  approved" if allowed else "  declined", style="muted"))
        finally:
            if self._status is not None:
                self._status.start()
        return allowed

    def sessions(self, items, current: int | None) -> None:
        if not items:
            self.info("No saved conversations yet.")
            return
        table = Table(box=None, padding=(0, 2))
        table.add_column("id", style="skye", justify="right")
        table.add_column("started with")
        table.add_column("turns", justify="right")
        table.add_column("updated (UTC)", style="muted")
        for s in items:
            marker = "▸ " if s.id == current else ""
            table.add_row(f"{marker}{s.id}", Text(s.title), str(s.turns), s.updated_at[:16])
        self.console.print(Panel(table, title="sessions", border_style="muted"))

    def resumed(self, session_id: str, messages: list) -> None:
        """Confirm which conversation was loaded, showing its last exchange."""
        self.info(f"Resumed session {session_id}.")
        for kind, label in (("user-prompt", "you"), ("text", "Skye")):
            for message in reversed(messages):
                found = [p.content for p in message.parts if p.part_kind == kind]
                if found:
                    text = " ".join(str(found[-1]).split())
                    self.info(f"  {label}: {text[:200]}")
                    break

    def ask(self) -> str:
        return self.console.input("[user]❯ you[/user] ").strip()

    def answer(self, text: str, elapsed: float | None = None, usage: str | None = None) -> None:
        subtitle = " · ".join(
            s for s in (f"{elapsed:.1f}s" if elapsed is not None else None, usage) if s
        )
        self.console.print(
            Panel(
                Markdown(text),
                title="Skye",
                title_align="left",
                subtitle=subtitle or None,
                subtitle_align="right",
                border_style="skye",
            )
        )

    # ---- live status ----------------------------------------------------
    @contextmanager
    def thinking(self):
        self.tool_calls = 0
        self._announced.clear()
        start = time.perf_counter()
        with self.console.status("[muted]thinking…[/muted]", spinner="dots") as status:
            self._status = status
            try:
                yield lambda: time.perf_counter() - start
            finally:
                self._status = None

    def _set_status(self, label: str) -> None:
        if self._status is not None:
            self._status.update(f"[tool]{label}[/tool]")

    async def event_handler(self, ctx, events) -> None:
        """PydanticAI event_stream_handler: surfaces tool activity while the model works."""
        # Imported lazily so the UI (and the startup spinner) loads without pydantic_ai.
        from pydantic_ai.messages import (
            FunctionToolCallEvent,
            FunctionToolResultEvent,
            NativeToolCallPart,
            PartStartEvent,
            RetryPromptPart,
        )

        async for event in events:
            if isinstance(event, PartStartEvent) and isinstance(event.part, NativeToolCallPart):
                self.tool_calls += 1
                self._set_status("🔍 searching the web…")
                self.console.print("  [tool]🔍 searching the web[/tool]")
            elif isinstance(event, FunctionToolCallEvent):
                # A run resumed after approval announces the same call again.
                if event.part.tool_call_id in self._announced:
                    continue
                self._announced.add(event.part.tool_call_id)
                self.tool_calls += 1
                icon, label = describe_tool_call(event.part.tool_name, event.part.args_as_dict())
                label = escape(label)
                self._set_status(f"{icon} {label}…")
                self.console.print(f"  [tool]{icon} {label}[/tool]")
            elif isinstance(event, FunctionToolResultEvent):
                if isinstance(event.part, RetryPromptPart):
                    self.console.print("  [warn]↻ retrying (tool rejected the call)[/warn]")
                self._set_status("thinking…")
