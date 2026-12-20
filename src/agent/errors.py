from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)


def describe_error(e: Exception) -> str:
    """Turn provider/runtime errors into a short, actionable message."""
    if isinstance(e, ModelHTTPError):
        if e.status_code == 402:
            return (
                "Out of OpenRouter credits (or the request is too large for your balance). "
                "Add credits, pick a cheaper model with SKYE_MODEL, or lower SKYE_MAX_TOKENS."
            )
        if e.status_code == 401:
            return "OpenRouter rejected the API key. Check OPENROUTER_API_KEY in .env."
        if e.status_code == 429:
            return "Rate limited by the provider. Wait a moment and try again."
        return f"Provider error {e.status_code}."
    if isinstance(e, ModelAPIError):
        return f"Could not reach the model server: {e.message}"
    if isinstance(e, UsageLimitExceeded):
        return f"Stopped: the run exceeded its usage limit ({e})."
    if isinstance(e, UnexpectedModelBehavior):
        return f"The model returned an unusable response: {e}"
    return f"{type(e).__name__}: {e}"
