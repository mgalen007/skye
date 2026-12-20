"""Keep what is sent to the model within a size budget.

Only the outgoing request is trimmed. The conversation itself (and the saved session) stays
whole, which is why this wraps the model request instead of using a history processor:
processors overwrite the stored history.
"""

from dataclasses import dataclass, replace

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, ModelRequest

OMITTED = "[Older tool result left out to save space. Call the tool again if you need it.]"
CUT = "\n[cut to fit the model's context]"
SHORT_RESULT = 500  # results this small are not worth replacing


def _part_size(part) -> int:
    fields = ("content", "args", "signature", "provider_details")
    return sum(len(str(value)) for name in fields if (value := getattr(part, name, None)))


def size(messages: list[ModelMessage]) -> int:
    """Approximate characters sent, at roughly 4 per token."""
    return sum(_part_size(part) for message in messages for part in message.parts)


def _starts_turn(message: ModelMessage) -> bool:
    kinds = {part.part_kind for part in message.parts}
    # A request that also answers a tool call can't be cut before: its call would be lost.
    return "user-prompt" in kinds and not kinds & {"tool-return", "retry-prompt"}


def _shorten_results(message: ModelMessage) -> ModelMessage:
    if not isinstance(message, ModelRequest):
        return message
    parts = [
        replace(p, content=OMITTED)
        if p.part_kind == "tool-return" and _part_size(p) > SHORT_RESULT
        else p
        for p in message.parts
    ]
    return replace(message, parts=parts)


def _cap_results(message: ModelMessage, limit: int) -> ModelMessage:
    if not isinstance(message, ModelRequest):
        return message
    # Parallel calls answer in one request, so they share the limit.
    limit //= sum(p.part_kind == "tool-return" for p in message.parts) or 1
    parts = [
        replace(p, content=str(p.content)[:limit] + CUT)
        if p.part_kind == "tool-return" and _part_size(p) > limit + len(CUT)
        else p
        for p in message.parts
    ]
    return replace(message, parts=parts)


def cap_results(messages: list[ModelMessage], limit: int) -> list[ModelMessage]:
    """Cut each request's tool results, the current turn's included, to about `limit` characters."""
    if limit <= 0:
        return messages
    out = [_cap_results(m, limit) for m in messages]
    return messages if out == messages else out


def trim(messages: list[ModelMessage], budget: int) -> list[ModelMessage]:
    """Return `messages` itself if it fits (or budget is 0), else a smaller copy.

    Old tool results are shortened first, then the oldest whole turns are dropped, so a tool
    call is never separated from its result. The current turn and the system prompt are always
    kept, even if they alone exceed the budget.
    """
    if budget <= 0 or size(messages) <= budget:
        return messages
    starts = [i for i, message in enumerate(messages) if _starts_turn(message)]
    if not starts:
        return messages
    current = starts[-1]
    out = [_shorten_results(m) for m in messages[:current]] + messages[current:]

    if size(out) > budget:
        system = [p for p in messages[0].parts if p.part_kind == "system-prompt"]
        reserved = sum(map(_part_size, system))
        first = next((i for i in starts if size(out[i:]) + reserved <= budget), current)
        if first > 0:
            out = out[first:]
            kept = [p for p in out[0].parts if p.part_kind != "system-prompt"]
            out[0] = replace(out[0], parts=[*system, *kept])

    return messages if out == messages else out


@dataclass
class TrimHistory(AbstractCapability):
    budget: int
    max_result_chars: int = 0  # for small local contexts; 0 leaves results whole

    async def wrap_model_request(self, ctx, *, request_context, handler):
        capped = cap_results(request_context.messages, self.max_result_chars)
        trimmed = trim(capped, self.budget)
        if self.max_result_chars and size(trimmed) > self.budget:
            # A small context can overflow within one turn: keep only the newest results.
            older = [_shorten_results(m) for m in trimmed[:-1]]
            if older != trimmed[:-1]:
                trimmed = older + trimmed[-1:]
        if trimmed is not request_context.messages:
            request_context.messages = trimmed
            ctx.deps.history_trimmed = True
        return await handler(request_context)
