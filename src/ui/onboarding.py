"""A few optional questions, asked directly by the CLI (no model calls)."""

from memory.profile import MAX_ANSWER_CHARS, QUESTIONS
from ui.console import SkyeUI

NOTICE = (
    "Answers are stored encrypted on this computer and sent to the chat model with each "
    "message. Press Enter to skip a question, or Ctrl+C to skip them all."
)


def onboard(ui: SkyeUI, store) -> None:
    """Ask the questions and save the answers. Also used by /onboard to edit them."""
    current = store.profile()
    ui.info(NOTICE)
    if current:
        ui.info("Enter keeps the current answer; type - to clear it.")
    answers = dict(current)
    try:
        for key, (_, question) in QUESTIONS.items():
            ui.question(question, current.get(key))
            reply = " ".join(ui.reply().split())[:MAX_ANSWER_CHARS]
            if reply == "-":
                answers.pop(key, None)
            elif reply:
                answers[key] = reply
    except EOFError, KeyboardInterrupt:
        ui.console.print()
        ui.info("Skipped. Run /onboard any time.")
    else:
        store.save_profile(answers)
        ui.info("Saved. See /profile, or change it with /onboard." if answers else "Skipped.")
    store.mark_onboarded()  # asked once; never nag
