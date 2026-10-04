"""Bilingual glossary: extraction by LLM, JSON persistence, prompt/keyterm helpers."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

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
    system = ("你是视频字幕翻译的术语整理助手。从语音识别文本中提取人名、地名、机构名、产品名、专业术语、"
              "缩写等需要统一译法或容易被识别错的词条,并给出目标语言译名。ASR 文本中可能含有识别错误,"
              "src 请写你推断出的正确拼写。只输出 JSON:"
              '{"terms":[{"src":"原文","tgt":"译名","note":"可选备注,如类别/识别错误提示"}]}')
    user = f"目标语言: {target_lang}\n\n转写全文:\n{join_words(words)}"
    if existing:
        user += "\n\n已有术语表(不要重复,可补充):\n" + as_prompt(existing)
    data = llm.chat_json(system, user)
    return [Term(str(d.get("src", "")).strip(), str(d.get("tgt", "")).strip(), str(d.get("note", "")).strip())
            for d in data.get("terms", []) if str(d.get("src", "")).strip()]
