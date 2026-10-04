"""Bilingual glossary: extraction by LLM, JSON persistence, prompt/keyterm helpers."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from . import prompts
from .llm import LLM
from .models import Word, join_words


@dataclass
class Term:
    src: str
    tgt: str = ""
    note: str = ""


def save(terms: list[Term], path: Path) -> None:
    path.write_text(json.dumps([asdict(t) for t in terms], ensure_ascii=False, indent=2), encoding="utf-8")


def load(path: Path) -> list[Term]:
    return [Term(**{k: d.get(k, "") for k in ("src", "tgt", "note")})
            for d in json.loads(path.read_text(encoding="utf-8"))]


def keyterms(terms: list[Term]) -> list[str]:
    seen, out = set(), []
    for t in terms:
        s = t.src.strip()
        if s and s.lower() not in seen and len(s) <= 100:
            seen.add(s.lower())
            out.append(s)
    return out[:1000]


def as_prompt(terms: list[Term]) -> str:
    return "\n".join(f"- {t.src} => {t.tgt}" + (f" ({t.note})" if t.note else "")
                     for t in terms if t.src.strip() and t.tgt.strip()) or "(无)"


def extract(llm: LLM, words: list[Word], target_lang: str, existing: list[Term] | None = None) -> list[Term]:
    system = prompts.get("glossary", "system")
    user = prompts.get("glossary", "user", target=target_lang, text=join_words(words))
    if existing:
        user += prompts.get("glossary", "user_existing", existing=as_prompt(existing))
    data = llm.chat_json(system, user)
    return [Term(str(d.get("src", "")).strip(), str(d.get("tgt", "")).strip(), str(d.get("note", "")).strip())
            for d in data.get("terms", []) if str(d.get("src", "")).strip()]
