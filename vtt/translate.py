"""Sentence-by-sentence subtitle translation with full-text and glossary context."""
from __future__ import annotations

from . import glossary as gl
from . import log, prompts
from .llm import LLM
from .models import Word, join_words, sentences_from_breaks, speaker_text

logger = log.get("translate")
BATCH = 25
MAX_CONTEXT = 400  # translated sentences kept as consistency context; only very long videos hit this


def translate(llm: LLM, words: list[Word], breaks: list[int], glossary: list[gl.Term],
              target_lang: str, progress=lambda done, total: None) -> list[str]:
    sents = [speaker_text(s) for s in sentences_from_breaks(words, breaks)]
    out: list[str] = [""] * len(sents)
    system = prompts.get("translate", "system", target=target_lang)
    full = join_words(words)
    for lo in range(0, len(sents), BATCH):
        hi = min(lo + BATCH, len(sents))
        ctx_lo = max(0, lo - MAX_CONTEXT)
        previous = "\n".join(f"{i}. {sents[i]}  =>  {out[i]}" for i in range(ctx_lo, lo))
        user = prompts.get("translate", "user", glossary=gl.as_prompt(glossary), full=full, previous=previous,
                           sentences="\n".join(f"{i}. {sents[i]}" for i in range(lo, hi)))
        logger.info("翻译批次 %d-%d/%d,上下文 %d 句,全文 %d 字符", lo, hi - 1, len(sents), lo - ctx_lo, len(full))
        got = {int(t["id"]): str(t["text"]).strip() for t in llm.chat_json(system, user).get("translations", [])}
        for i in range(lo, hi):
            out[i] = got.get(i, "")
        missing = [i for i in range(lo, hi) if not out[i]]
        if missing:
            logger.error("批次 %d-%d 漏译句子 %s,LLM 返回 %d 条", lo, hi - 1, missing, len(got))
            raise RuntimeError(f"LLM 漏译了句子 {missing}")
        progress(hi, len(sents))
    return out
