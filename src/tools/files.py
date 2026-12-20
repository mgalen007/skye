from pathlib import Path
from typing import Annotated

import aiofiles
from pydantic import Field
from pydantic_ai import ApprovalRequired, ModelRetry
from pydantic_ai.tools import RunContext

from agent.core import skye
from agent.deps import SkyeDeps

ENCODING = "utf-8"
MAX_READ_CHARS = 50_000

OUTSIDE_MSG = (
    "'{path}' is outside the workspace. Paths must be relative to the "
    "workspace root, with no leading '/' or '\\' and no drive letter. "
    "Example: 'README.md' or 'src/main.py'."
)


def resolve_safe(root: Path, user_path: Path | str) -> Path:
    user_path = Path(user_path)
    if user_path.is_absolute():
        raise ValueError(f"Absolute paths not allowed: {user_path}")
    candidate = (root / user_path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"Path not in workspace: {user_path}")
    return candidate


def _safe(ctx: RunContext[SkyeDeps], path: Path | str) -> Path:
    try:
        return resolve_safe(ctx.deps.workspace_root, path)
    except ValueError as e:
        raise ModelRetry(OUTSIDE_MSG.format(path=path)) from e


@skye.tool
async def write_file(
    ctx: RunContext[SkyeDeps],
    path: Annotated[Path, Field(description="Workspace-relative path of the file to write")],
    content: Annotated[str, Field(description="The content of the file")],
) -> str:
    """Write a text file in the workspace. The user is asked before one is overwritten."""
    safe_path = _safe(ctx, path)
    if safe_path.is_dir():
        raise ModelRetry(f"{path} is a directory.")
    if safe_path.exists() and not ctx.tool_call_approved:
        raise ApprovalRequired
    try:
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(safe_path, "w", encoding=ENCODING) as f:
            await f.write(content)
        return f"Wrote {len(content)} characters to {path}"
    except OSError as e:
        raise ModelRetry(f"Failed to write {path}: {e}") from e


@skye.tool
async def read_file(
    ctx: RunContext[SkyeDeps],
    path: Annotated[Path, Field(description="Workspace-relative path of the file to read")],
) -> str:
    """Read a text file from the workspace."""
    safe_path = _safe(ctx, path)
    try:
        async with aiofiles.open(safe_path, encoding=ENCODING) as f:
            text = await f.read()
    except UnicodeDecodeError as e:
        raise ModelRetry(f"{path} is not a UTF-8 text file.") from e
    except OSError as e:  # includes missing file, directory, permissions
        raise ModelRetry(f"Failed to read {path}: {e.strerror or e}") from e
    if len(text) > MAX_READ_CHARS:
        return text[:MAX_READ_CHARS] + f"\n\n[truncated: file has {len(text)} characters]"
    return text


@skye.tool
async def edit_file(
    ctx: RunContext[SkyeDeps],
    path: Annotated[Path, Field(description="Workspace-relative path of the file to edit")],
    old_text: Annotated[str, Field(description="Exact text to replace; must occur exactly once")],
    new_text: Annotated[str, Field(description="Replacement text (empty to delete old_text)")],
) -> str:
    """Replace one exact piece of text in a file. The user is asked to confirm first."""
    safe_path = _safe(ctx, path)
    try:
        # newline="" keeps the file's own line endings.
        async with aiofiles.open(safe_path, encoding=ENCODING, newline="") as f:
            text = await f.read()
    except UnicodeDecodeError as e:
        raise ModelRetry(f"{path} is not a UTF-8 text file.") from e
    except OSError as e:
        raise ModelRetry(f"Failed to read {path}: {e.strerror or e}") from e

    if "\r\n" in text:  # the model writes \n; match this file's style
        old_text = old_text.replace("\r\n", "\n").replace("\n", "\r\n")
        new_text = new_text.replace("\r\n", "\n").replace("\n", "\r\n")
    if not old_text:
        raise ModelRetry("old_text must not be empty.")
    count = text.count(old_text)
    if count != 1:
        raise ModelRetry(
            f"old_text occurs {count} times in {path}; it must occur exactly once. "
            "Read the file and include more surrounding text."
        )
    if not ctx.tool_call_approved:  # only now, so a failing edit never prompts
        raise ApprovalRequired
    try:
        async with aiofiles.open(safe_path, "w", encoding=ENCODING, newline="") as f:
            await f.write(text.replace(old_text, new_text))
    except OSError as e:
        raise ModelRetry(f"Failed to write {path}: {e.strerror or e}") from e
    return f"Edited {path}"


@skye.tool
async def delete_file(
    ctx: RunContext[SkyeDeps],
    path: Annotated[Path, Field(description="Workspace-relative file, or empty directory")],
) -> str:
    """Delete a file or empty directory. The user is asked to confirm first."""
    safe_path = _safe(ctx, path)
    if safe_path == ctx.deps.workspace_root:
        raise ModelRetry("The workspace root itself can't be deleted.")
    # Reject what would fail anyway, so the user is only asked about real deletions.
    if not safe_path.exists():
        raise ModelRetry(f"{path} does not exist.")
    if safe_path.is_dir() and any(safe_path.iterdir()):
        raise ModelRetry(f"{path} is not empty; only empty directories can be deleted.")
    if not ctx.tool_call_approved:
        raise ApprovalRequired
    try:
        if safe_path.is_dir():
            safe_path.rmdir()  # refuses non-empty directories
        else:
            safe_path.unlink()
    except OSError as e:
        raise ModelRetry(f"Failed to delete {path}: {e.strerror or e}") from e
    return f"Deleted {path}"


@skye.tool
async def make_dir(
    ctx: RunContext[SkyeDeps],
    path: Annotated[Path, Field(description="Workspace-relative directory to create")],
) -> str:
    """Create a directory (and parents) in the workspace."""
    safe_path = _safe(ctx, path)
    try:
        safe_path.mkdir(parents=True, exist_ok=True)
        return f"Created directory {path}"
    except OSError as e:
        raise ModelRetry(f"Failed to create {path}: {e.strerror or e}") from e


@skye.tool
async def list_dir(
    ctx: RunContext[SkyeDeps],
    path: Annotated[str, Field(description="Workspace-relative directory; '.' for the root")] = ".",
) -> str:
    """List files and subdirectories in a workspace directory."""
    safe_path = _safe(ctx, path)
    try:
        entries = sorted(safe_path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError as e:
        raise ModelRetry(f"Failed to list {path}: {e.strerror or e}") from e
    if not entries:
        return "(empty)"
    return "\n".join(f"{p.name}/" if p.is_dir() else p.name for p in entries)


@skye.tool
async def get_cwd(ctx: RunContext[SkyeDeps]) -> str:
    """Get the workspace root. All paths are relative to it."""
    return "."
