"""Core data model. Everything downstream of ASR refers to words by index (= word id)."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


@dataclass
class Word:
    id: int
    text: str
    start: float  # seconds
    end: float
    speaker: int | None = None


def join_words(words: list[Word]) -> str:
    """Join word texts, inserting a space only between non-CJK neighbours."""
    out = ""
    for w in words:
        t = w.text.strip()
        if not t:
            continue
        if out and not (_CJK.match(out[-1]) or _CJK.match(t[0])) and not re.match(r"[,.!?;:%)\]}’”]", t):
            out += " "
        out += t
    return out


def speaker_text(words: list[Word]) -> str:
    """Sentence text; if several speakers talk inside it, prefix each turn with '-'."""
    turns: list[list[Word]] = []
    for w in words:
        if turns and turns[-1][0].speaker == w.speaker:
            turns[-1].append(w)
        else:
            turns.append([w])
    if len(turns) == 1:
        return join_words(turns[0])
    return " ".join("- " + join_words(t) for t in turns)


def delete_word(words: list[Word], breaks: list[int], i: int) -> tuple[list[Word], list[int]]:
    """Remove word `i`, renumber ids and shift breaks. A sentence that loses its only word disappears."""
    new = [replace(w, id=k) for k, w in enumerate(words[:i] + words[i + 1:])]
    shifted = {b - 1 if b > i else b for b in breaks}
    return new, sorted({0, *[b for b in shifted if 0 < b < len(new)]})


def sentences_from_breaks(words: list[Word], breaks: list[int]) -> list[list[Word]]:
    """`breaks` = sorted word indices at which a new sentence starts (0 implied)."""
    starts = sorted({0, *[b for b in breaks if 0 < b < len(words)]})
    ends = starts[1:] + [len(words)]
    return [words[s:e] for s, e in zip(starts, ends)]
