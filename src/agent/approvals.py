"""Run a turn, pausing to ask the user before any tool that needs approval."""

from collections.abc import Callable

from pydantic_ai import DeferredToolRequests, DeferredToolResults, ToolDenied

DENIED = "The user declined. Do not try again unless they ask."


def run_with_approvals(step: Callable, confirm: Callable, history: list, prompt: str):
    """`step(prompt, history, approvals, usage)` performs one agent run.

    `confirm(tool_name, args)` returns True to allow a call. It runs between runs, outside
    the event loop, so Ctrl+C there cancels the whole turn like anywhere else.
    """
    result = step(prompt, history, None, None)
    while isinstance(result.output, DeferredToolRequests):
        decisions = {
            call.tool_call_id: True
            if confirm(call.tool_name, call.args_as_dict())
            else ToolDenied(DENIED)
            for call in result.output.approvals
        }
        # Passing usage on keeps one set of limits and totals for the whole turn.
        result = step(
            None, result.all_messages(), DeferredToolResults(approvals=decisions), result.usage
        )
    return result
