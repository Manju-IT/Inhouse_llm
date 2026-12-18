"""Model-specific settings for short agent decisions, not ordinary chat."""
import re


def planner_think(model: str) -> bool | None:
    # Qwen3 and Qwen3.5 have an optional thinking mode. Structured tool selection
    # uses non-thinking generation; avoid sending unsupported flags to older Qwen.
    return False if re.match(r"^qwen3(?:[.:_-]|$)", model.casefold()) else None
