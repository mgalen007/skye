import os
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_path

from memory.store import MemoryStore

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE = PROJECT_ROOT / "workspace"


def memory_db_path() -> Path:
    """SKYE_MEMORY_DB if set, else memory.db in the OS's per-user data directory.

    Windows: %LOCALAPPDATA%\\skye, Linux: $XDG_DATA_HOME/skye (~/.local/share/skye),
    macOS: ~/Library/Application Support/skye. A function, not a constant, so that a value
    from .env (loaded after this module is imported) is honoured.
    """
    override = os.getenv("SKYE_MEMORY_DB")
    if override:
        return (PROJECT_ROOT / Path(override).expanduser()).resolve()
    return user_data_path("skye", appauthor=False) / "memory.db"


@dataclass
class SkyeDeps:
    workspace_root: Path = DEFAULT_WORKSPACE
    memory: MemoryStore | None = None
    history_trimmed: bool = False  # set when a request left older messages out

    def __post_init__(self):
        self.workspace_root = Path(self.workspace_root).expanduser().resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)
