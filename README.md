# Skye

Skye is a small CLI assistant built with PydanticAI. The rebuild is moving Skye from a narrow demo agent into a general-purpose command-line assistant that can answer natural-language requests, search the web through the model provider, and work with files inside a local sandboxed workspace.

## Current Status

Implemented:

- PydanticAI agent named `Skye`
- OpenRouter-backed model configuration through `OPENROUTER_API_KEY`
- Rich-powered interactive CLI loop
- In-session conversation history via `result.all_messages()`
- Sandboxed file tools:
  - `write_file`
  - `read_file`
  - `edit_file` (exact text replacement)
  - `delete_file` (asks you to confirm first)
  - `make_dir`
  - `list_dir`
  - `get_cwd`
- `fetch_page` web fetch/extraction tool using `trafilatura`
- Rich CLI: banner, live tool-call status, Markdown answers, `/help` `/clear` `/exit`
- Offline test suite (`uv run pytest`) that needs no API key
- Long-term memory in SQLite with local embeddings (see [Memory](#memory))
- Workspace path protection that rejects absolute paths and path traversal outside `./workspace`
- PydanticAI `WebSearch` capability enabled on the agent

Scaffolded or planned:

- History trimming for long sessions
- Open-source release polish, including `.env.example`, tests, license, and contribution docs

## Project Layout

```text
src/
  main.py              # Interactive CLI entry point
  agent/
    core.py            # Skye agent definition and model/provider setup
    deps.py            # Runtime dependencies passed into tools
  tools/
    files.py           # Sandboxed workspace file tools
    fetch.py           # fetch_page web extraction tool
    memory_tools.py    # remember_fact tool
  memory/              # SQLite memory store, local embedder, recall
  session/             # Planned session/history helpers
  ui/                  # Rich console UI

workspace/             # Files Skye is allowed to read/write at runtime
PLAN.md                # Rebuild roadmap
```

## Requirements

- Python `>=3.14`
- `uv`
- An OpenRouter API key

Dependencies are managed in `pyproject.toml` and locked in `uv.lock`.

## Setup

Install dependencies:

```powershell
uv sync
```

Create a `.env` file in the project root:

```env
OPENROUTER_API_KEY=your_openrouter_key_here
# optional
SKYE_MODEL=~deepseek/deepseek-v4-flash-latest
SKYE_MAX_TOKENS=4096     # per-response cap; OpenRouter reserves credit for this up front
SKYE_MAX_REQUESTS=25     # model requests allowed per user turn
SKYE_HISTORY_CHARS=80000 # conversation sent per request (about 4 chars per token); 0 = all
```

The current model is configured in `src/agent/core.py`:

```python
model_name = "~deepseek/deepseek-v4-flash-latest"
```

## Running Skye

Start the CLI:

```powershell
uv run python src/main.py
```

You will get a prompt like:

```text
User:
```

Try requests such as:

```text
Write a short note in notes/hello.txt
Read notes/hello.txt back to me
Search the web for recent Python packaging news and summarize it
```

## Memory

Skye saves lasting facts you tell it (you'll see a `remembering …` line each time) and recalls
the most relevant ones in later sessions.

- `/memory` lists what is stored; `/forget <id>` deletes a fact.
- Facts are stored encrypted in `memory.db` in your per-user data folder, outside the project:
  - Windows: `%LOCALAPPDATA%\skye\`
  - Linux: `~/.local/share/skye/` (or `$XDG_DATA_HOME/skye/`)
  - macOS: `~/Library/Application Support/skye/`
  - Set `SKYE_MEMORY_DB` to use a different file.
- Search runs on your machine with [`potion-base-8M`](https://huggingface.co/minishlab/potion-base-8M).
  It is downloaded once (about 30 MB) the first time it is needed, and costs no API credits.
  If it can't be loaded, Skye falls back to keyword search.
- Recalled facts are sent to the chat model (OpenRouter) along with your prompt.

### Encryption

Fact text and embedding vectors are encrypted with AES-256-GCM.

- The key is kept in your OS keychain (Windows Credential Manager, macOS Keychain or the Linux
  Secret Service). Where there is no keychain, Skye asks you for a passphrase instead.
- **If the keychain entry or passphrase is lost, the memories cannot be recovered.** Deleting
  `memory.db` starts afresh.
- This protects a copied, synced, backed-up or stolen database file. It does not protect against
  software running as you, which can read the keychain too.
- The number of facts, when each was saved and the embedding model name are not encrypted.

## Profile

On first launch Skye asks four optional questions (your name, what you do, how you like answers,
anything else). Unlike other memories, the answers are included in every message, and are
encrypted in the same database. `/profile` shows them and `/onboard` edits them.

## Saved Sessions

Conversations are saved after each reply, encrypted with the same key as memory.

- `/sessions` lists them, `/resume <id>` continues one and `/delete <id>` removes it.
- `/clear` starts a new conversation; the old one stays saved.
- A saved session includes what tools returned, such as file contents and fetched pages.
- `/forget` does not edit saved conversations that mention the fact; delete those too.
- Set `SKYE_SAVE_SESSIONS=0` to turn saving off. It is also off when memory is off.

## Long Conversations

Each request sends at most about `SKYE_HISTORY_CHARS` of the conversation. Past that, results of
older tool calls are shortened first, then the oldest turns are left out, and Skye tells you.
The current turn and Skye's instructions are always sent, even if they alone exceed the limit.
Only the request is trimmed: saved sessions keep the whole conversation.

## Workspace Safety

Skye's file tools resolve all paths against `./workspace`.

Allowed examples:

```text
notes/hello.txt
research/top-10-richest/person-01.md
```

Rejected examples:

```text
C:\Users\HP\secret.txt
/etc/passwd
../../outside-workspace.txt
```

This keeps agent-written files contained to the project workspace.

## Development Roadmap

The next practical steps are:

1. Add GitHub Actions CI (lint + offline tests) before merging to `main`.
2. Add history trimming once long sessions show context strain.

## Notes

This repo is still in an early rebuild phase. The README reflects the current code rather than the full intended product, so planned modules may exist as empty scaffolds until their checkpoint is implemented.
