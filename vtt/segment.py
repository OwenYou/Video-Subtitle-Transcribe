"""LLM sentence splitting. The LLM only returns word ids; text/timestamps are rebuilt from them."""
from __future__ import annotations

from .llm import LLM
from .models import Word

CHUNK = 500  # words per request

SYSTEM = """你是字幕断句助手。输入是带编号的单词序列,形如 [12]word,说话人切换处会出现 <说话人N> 标记。
请把序列切分成适合做视频字幕的句子。要求:
- 每句尽量在语义/语法完整处结束,通常 6~20 个词(CJK 文本约 12~30 字),最长不要超过 25 词;
- 不要打乱顺序,不要丢词、重复词;
- 尽量在自然停顿、标点、从句边界处断开;
- 说话人切换时，如果双方说话内容都很短促，可以不断句。
只输出 JSON:{"sentences": [[id, id, ...], [id, ...]]},id 为输入中的编号整数,每句列出该句包含的全部 id。"""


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
        data = llm.chat_json(SYSTEM, _render(words[pos:hi]))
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
