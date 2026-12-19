from typing import Annotated

from pydantic import Field
from pydantic_ai import ModelRetry
from trafilatura import extract, fetch_url

from agent.core import skye

MAX_CHARS = 20_000


@skye.tool_plain
def fetch_page(
    url: Annotated[str, Field(description="The URL of the page you want to fetch")],
) -> str:
    """Fetch a webpage and return its main content as markdown."""
    if not url.startswith(("http://", "https://")):
        raise ModelRetry("URL must start with http:// or https://")
    try:
        downloaded = fetch_url(url)
        if not downloaded:
            raise ModelRetry(f"Could not download {url}. Try a different source.")
        text = extract(
            downloaded,
            include_links=True,
            include_comments=False,
            include_images=False,
            output_format="markdown",
        )
    except ModelRetry:
        raise
    except Exception as e:
        raise ModelRetry(f"Failed to fetch {url}: {e}") from e
    if not text:
        raise ModelRetry(f"No readable content extracted from {url}.")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n\n[truncated at {MAX_CHARS} characters]"
    return text
