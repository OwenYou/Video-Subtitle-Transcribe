"""LLM sentence splitting. The LLM only returns word ids; text/timestamps are rebuilt from them."""
from __future__ import annotations

from . import prompts
from .llm import LLM
from .models import Word

CHUNK = 500  # words per request


def _render(words: list[Word]) -> str:
    parts, last = [], object()
    for w in words:
        if w.speaker != last and w.speaker is not None:
            parts.append(f"<说话人{w.speaker}>")
        last = w.speaker
        parts.append(f"[{w.id}]{w.text.strip()}")
    return " ".join(parts)


def _starts(sentences, lo: int, hi: int) -> list[int]:
    """Reduce LLM output to valid sentence-start ids in [lo, hi). Tolerates dropped/duplicated ids."""
    starts = {lo}
    for s in sentences:
        ids = [i for i in s if isinstance(i, int) and lo <= i < hi]
        if ids:
            starts.add(min(ids))
    return sorted(starts)


def split(llm: LLM, words: list[Word], progress=lambda done, total: None) -> list[int]:
    """Returns sorted sentence-start word indices (always contains 0)."""
    breaks: list[int] = []
    pos = 0
    while pos < len(words):
        hi = min(pos + CHUNK, len(words))
        data = llm.chat_json(prompts.get("segment", "system"), _render(words[pos:hi]))
        starts = _starts(data.get("sentences", []), pos, hi)
        if hi < len(words) and len(starts) > 1:
            # the last sentence may be cut by the chunk boundary: redo it with the next chunk
            breaks += starts[:-1]
            pos = starts[-1]
        else:
            breaks += starts
            pos = hi
        progress(pos, len(words))
    return sorted(set(breaks))
