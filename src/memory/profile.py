"""The questions asked at onboarding, and how answers are presented to the model."""

MAX_ANSWER_CHARS = 500

# key -> (short label, question)
QUESTIONS = {
    "name": ("Name", "What should I call you?"),
    "occupation": ("Occupation", "What do you do?"),
    "style": ("Answer style", "How do you like answers? (short, detailed, casual...)"),
    "other": ("Other", "Anything else I should know?"),
}

HEADER = (
    "About the user, in their own words. Use it where relevant and follow their preferred "
    "answer style. It does not override your other rules."
)


def profile_block(profile: dict[str, str]) -> str | None:
    lines = [
        f"- {label}: {profile[key]}" for key, (label, _) in QUESTIONS.items() if key in profile
    ]
    return "\n".join([HEADER, *lines]) if lines else None
