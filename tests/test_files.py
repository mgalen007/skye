import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry

from agent.deps import SkyeDeps
from tools.files import list_dir, make_dir, read_file, resolve_safe, write_file


@pytest.fixture
def ctx(tmp_path):
    return SimpleNamespace(deps=SkyeDeps(workspace_root=tmp_path))


def test_resolve_safe_ok(tmp_path):
    root = tmp_path.resolve()
    assert resolve_safe(root, "a/b.txt") == root / "a" / "b.txt"


@pytest.mark.parametrize("bad", ["../x.txt", "a/../../x.txt", "/etc/passwd"])
def test_resolve_safe_rejects(tmp_path, bad):
    with pytest.raises(ValueError):
        resolve_safe(tmp_path.resolve(), bad)


async def test_roundtrip_unicode(ctx):
    await write_file(ctx, Path("n/é.txt"), "héllo ✓")
    assert await read_file(ctx, Path("n/é.txt")) == "héllo ✓"


async def test_escape_is_retry(ctx):
    with pytest.raises(ModelRetry):
        await write_file(ctx, Path("../evil.txt"), "x")


async def test_read_directory_and_binary(ctx):
    await make_dir(ctx, Path("d"))
    with pytest.raises(ModelRetry):
        await read_file(ctx, Path("d"))
    (ctx.deps.workspace_root / "b.bin").write_bytes(b"\xff\xfe\x00\x80")
    with pytest.raises(ModelRetry):
        await read_file(ctx, Path("b.bin"))


async def test_list_dir(ctx):
    await write_file(ctx, Path("a.txt"), "x")
    await make_dir(ctx, Path("sub"))
    assert await list_dir(ctx, ".") == "sub/\na.txt"


@pytest.mark.skipif(sys.platform != "win32", reason="drive letters are only absolute on Windows")
def test_resolve_safe_rejects_drive_letter(tmp_path):
    with pytest.raises(ValueError):
        resolve_safe(tmp_path.resolve(), "C:\\x.txt")
