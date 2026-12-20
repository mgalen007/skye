# Contributing to Skye

Bug reports, fixes and small features are welcome. For a larger change, open an issue first so we
can agree on the approach.

## Setup

You need Python 3.14 and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/mgalen007/skye.git
cd skye
uv sync
```

Tests need no API key. To run Skye itself, copy `.env.example` to `.env` and add your own
OpenRouter key.

## Checks

CI runs these on every pull request, and both its `Lint` and `Tests` jobs must pass:

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

## Tests

- No test may call a model, the network or your OS keychain. `tests/conftest.py` blocks all three.
- Drive the agent with PydanticAI's `FunctionModel`, and use the fakes in `tests/fakes.py` for
  embeddings and encryption.
- Add a test with each fix or feature.

## Adding a tool

1. Add an `@skye.tool` function under `src/tools/`. A new module also needs importing in
   `src/main.py`, which is what registers it.
2. For files, resolve paths with `resolve_safe` so the tool stays inside the workspace.
3. Raise `ModelRetry` for mistakes the model can correct.
4. If it destroys or changes something, raise `ApprovalRequired` so the user is asked first, and
   give it a verb in `CONFIRM_VERBS`.
5. Give it a label in `TOOL_LABELS` in `src/ui/console.py`.

## Pull requests

- Branch from `main`; changes reach it only through pull requests.
- Keep commits small, one logical change each, with messages like `feat(cli): …`, `fix: …`,
  `test: …` or `docs: …`.
- Say what you verified and what you didn't.
- Never commit `.env`, keys, or anything from your own memory database or workspace.

## Reporting a security problem

Please don't open a public issue. Use "Report a vulnerability" under the repository's Security tab.
