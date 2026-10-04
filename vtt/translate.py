"""Sentence-by-sentence subtitle translation with full-text and glossary context."""
from __future__ import annotations

from . import glossary as gl
from .llm import LLM
from .models import Word, join_words, sentences_from_breaks, speaker_text

BATCH = 25
CONTEXT_BEFORE = 4

SYSTEM = """你是专业的视频字幕翻译。把给定的原文句子逐句翻译成{target}。要求:
- 语序尊重原文语序,按观众观看时接收信息的先后顺序翻译,不要把后半句的信息提前;
- 句子可能是被断开的长句的一部分,翻译时只翻译本句已出现的内容,不要提前透露下一句的信息,也不必为了通顺而补全未说完的部分;
- 语气、口吻与原文一致,口语就用口语,不要书面化、不要扩写或解释;字幕要简洁易读;
- 严格使用术语表中的译名;
- 原文以 '-' 开头表示不同说话人的对话,译文中保留相同的 '-' 结构;
- 译文条数必须与原文句子数相同,一一对应。
只输出 JSON:{{"translations": [{{"id": 句子编号, "text": "译文"}}, ...]}}"""


def translate(llm: LLM, words: list[Word], breaks: list[int], glossary: list[gl.Term],
              target_lang: str, progress=lambda done, total: None) -> list[str]:
    sents = [speaker_text(s) for s in sentences_from_breaks(words, breaks)]
    out: list[str] = [""] * len(sents)
    system = SYSTEM.format(target=target_lang)
    full = join_words(words)
    for lo in range(0, len(sents), BATCH):
        hi = min(lo + BATCH, len(sents))
        ctx_lo = max(0, lo - CONTEXT_BEFORE)
        user = (f"术语表:\n{gl.as_prompt(glossary)}\n\n全文转写(仅供理解上下文):\n{full}\n\n"
                + "已翻译的前文(仅供衔接,不要重复输出):\n"
                + "\n".join(f"{i}. {sents[i]}  =>  {out[i]}" for i in range(ctx_lo, lo)) + "\n\n"
                + "请翻译以下句子:\n" + "\n".join(f"{i}. {sents[i]}" for i in range(lo, hi)))
        got = {int(t["id"]): str(t["text"]).strip() for t in llm.chat_json(system, user).get("translations", [])}
        for i in range(lo, hi):
            out[i] = got.get(i, "")
        missing = [i for i in range(lo, hi) if not out[i]]
        if missing:
            raise RuntimeError(f"LLM 漏译了句子 {missing}")
        progress(hi, len(sents))
    return out
