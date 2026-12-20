from dataclasses import dataclass
from pathlib import Path

from memory.store import MemoryStore

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE = PROJECT_ROOT / "workspace"
# Deliberately outside the workspace so the file tools cannot read or overwrite it.
MEMORY_DB = PROJECT_ROOT / "data" / "memory.db"


@dataclass
class SkyeDeps:
    workspace_root: Path = DEFAULT_WORKSPACE
    memory: MemoryStore | None = None

    def __post_init__(self):
        self.workspace_root = Path(self.workspace_root).expanduser().resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)
