"""LLM prompts live in prompts.toml (project root); re-read on every call so edits apply immediately."""
from __future__ import annotations

import re
import tomllib

from .config import ROOT

PROMPTS_PATH = ROOT / "prompts.toml"


def get(section: str, name: str, **values: str) -> str:
    """Fetch a prompt and substitute {key} placeholders in one pass; other braces stay untouched."""
    with open(PROMPTS_PATH, "rb") as f:
        text = tomllib.load(f)[section][name]
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]) if m[1] in values else m[0], text)
