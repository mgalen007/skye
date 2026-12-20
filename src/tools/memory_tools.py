import asyncio
from typing import Annotated

from pydantic import Field
from pydantic_ai import ModelRetry
from pydantic_ai.tools import RunContext

from agent.core import skye
from agent.deps import SkyeDeps


@skye.tool
async def remember_fact(
    ctx: RunContext[SkyeDeps],
    fact: Annotated[
        str, Field(description="One self-contained sentence, e.g. 'The user's dog is Rex.'")
    ],
) -> str:
    """Save a lasting fact or preference the user stated, for future sessions."""
    if ctx.deps.memory is None:
        return "Memory is not available in this session; the fact was not saved."
    try:
        memory_id, created = await asyncio.to_thread(ctx.deps.memory.add, fact)
    except ValueError as e:
        raise ModelRetry(str(e)) from e
    return f"Saved as memory {memory_id}." if created else f"Already remembered ({memory_id})."
