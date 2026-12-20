# Skye

Skye is a small CLI assistant built with PydanticAI. It answers natural-language requests, searches the web through the model provider, and works with files inside a local sandboxed workspace.

## Features

- OpenRouter-backed models through `OPENROUTER_API_KEY`, or local ones through [Ollama](#running-locally-with-ollama)
- Web search (with OpenRouter)
- Sandboxed file tools:
  - `write_file` (asks before overwriting)
  - `read_file`
  - `edit_file` (exact text replacement; asks first)
  - `delete_file` (asks you to confirm first)
  - `make_dir`
  - `list_dir`
  - `get_cwd`
- `fetch_page` web fetch/extraction tool using `trafilatura`
- Terminal UI with live tool-call status and Markdown answers; `/help` lists the commands
- Offline test suite (`uv run pytest`) that needs no API key
- Long-term memory in SQLite with local embeddings (see [Memory](#memory))
- Workspace path protection that rejects absolute paths and path traversal outside the workspace
- Saved conversations you can resume (see [Saved Sessions](#saved-sessions))
- Memory and saved sessions are encrypted on disk

## Project Layout

```text
src/
  main.py              # Interactive CLI entry point
  agent/
    core.py            # Skye agent definition and model/provider setup
    deps.py            # Runtime dependencies passed into tools
    providers.py       # OpenRouter or Ollama model setup
    ollama.py          # Startup checks and sizing for local models
    trimming.py        # Keeps requests within a size budget
    approvals.py       # Asks you before destructive tools run
    errors.py          # Readable error messages
  tools/
    files.py           # Sandboxed workspace file tools
    fetch.py           # fetch_page web extraction tool
    memory_tools.py    # remember_fact tool
  memory/              # SQLite memory store, local embedder, recall
  session/             # Saved, encrypted conversations
  ui/                  # Rich console UI

tests/                 # Offline test suite
workspace/             # Files Skye is allowed to read/write at runtime
```

## Requirements

- Python `>=3.14`
- `uv`
- An OpenRouter API key, or Ollama to run locally

Dependencies are managed in `pyproject.toml` and locked in `uv.lock`.

## Setup

Clone the repository and install dependencies:

```sh
git clone https://github.com/mgalen007/skye.git
cd skye
uv sync
```

Copy `.env.example` to `.env` in the project root and add your key:

```env
OPENROUTER_API_KEY=your_openrouter_key_here
# optional
SKYE_MODEL=~deepseek/deepseek-v4-flash-latest
SKYE_MAX_TOKENS=4096     # per-response cap; OpenRouter reserves credit for this up front
SKYE_MAX_REQUESTS=25     # model requests allowed per user turn
# SKYE_WORKSPACE=~/projects/notes   # folder Skye works in (default: ./workspace)
SKYE_HISTORY_CHARS=80000 # conversation sent per request (about 4 chars per token); 0 = all
```

Set `SKYE_MODEL` to use a different OpenRouter model.

## Running Locally with Ollama

Skye can use a model on your own computer through [Ollama](https://ollama.com) instead of
OpenRouter. No API key is needed. In `.env`:

```env
SKYE_PROVIDER=ollama
SKYE_OLLAMA_MODEL=qwen2.5:7b   # must be able to call tools; `ollama pull` it first
# SKYE_OLLAMA_URL=http://localhost:11434/v1
```

**Choosing a model.** Listing tool support is not enough. In a short test, `qwen2.5-coder:7b`
wrote its tool call as plain text and `phi4-mini` sent broken arguments, so neither could do
anything. `qwen2.5:7b` above is a suggestion that has not been tested with Skye.

**Context size.** Ollama often gives a model only 4,096 tokens, and silently drops what doesn't
fit. Skye shortens what it sends to suit, so it forgets quickly. To raise it, set the
`OLLAMA_CONTEXT_LENGTH` environment variable (for example `16384`) for the Ollama server and
restart it. Skye shows the context it got at startup.

**What differs.** There is no web search. Replies are capped at 1,024 tokens (`SKYE_MAX_TOKENS`).

**What still uses the network.** `fetch_page` downloads the pages you or the model ask for, and
the memory model is downloaded once. Sessions and memories are shared between providers, so
switching back to OpenRouter sends what you recall or resume to the cloud.

## Running Skye

Start the CLI:

```powershell
uv run python src/main.py
```

You will get a prompt like:

```text
❯ you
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

## Confirmations

Skye asks before it overwrites, edits or deletes a file; creating one needs no approval. When
input is piped there is no one to ask, so those three are declined.

## Long Conversations

Each request sends at most about `SKYE_HISTORY_CHARS` of the conversation. Past that, results of
older tool calls are shortened first, then the oldest turns are left out, and Skye tells you.
The current turn and Skye's instructions are always sent, even if they alone exceed the limit.
Only the request is trimmed: saved sessions keep the whole conversation.

## Workspace Safety

Skye's file tools resolve all paths against the workspace: `./workspace` unless you set
`SKYE_WORKSPACE`. A folder you set must already exist, and may not contain Skye's `.env` or memory
database, which rules out your home folder and the Skye source folder. A relative path is relative
to the Skye folder, not to where you launch it. Skye can read anything inside the workspace, and
what it reads is sent to your model provider, so point it at a folder without secrets.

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

This keeps agent-written files contained to the workspace.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
