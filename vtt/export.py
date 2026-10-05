"""Outputs: two SRTs sharing one timeline, plus source/target full transcripts."""
from __future__ import annotations

from pathlib import Path

from .models import Word, sentences_from_breaks, speaker_text


def _ts(t: float) -> str:
    ms = max(0, round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def close_gaps(times: list[tuple[float, float]], threshold: float) -> list[tuple[float, float]]:
    """Extend each block to the start of the next one when the gap is positive and <= threshold seconds."""
    out = list(times)
    for i in range(len(out) - 1):
        gap = out[i + 1][0] - out[i][1]
        if 0 < gap <= threshold + 1e-9:  # epsilon: 0.2 must still count as <= 0.2 after float subtraction
            out[i] = (out[i][0], out[i + 1][0])
    return out


def timeline(words: list[Word], breaks: list[int], gap_threshold: float = 0.0) -> list[tuple[float, float]]:
    """Sentence time spans; gap_threshold > 0 closes small gaps between neighbours."""
    times = [(s[0].start, s[-1].end) for s in sentences_from_breaks(words, breaks)]
    return close_gaps(times, gap_threshold) if gap_threshold > 0 else times


def srt(times: list[tuple[float, float]], texts: list[str]) -> str:
    return "\n".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n{t}\n" for i, ((a, b), t) in enumerate(zip(times, texts), 1))


def transcript(words: list[Word], breaks: list[int], texts: list[str]) -> str:
    """Full text; consecutive sentences by the same speaker share a paragraph."""
    paras: list[str] = []
    prev = object()
    for s, t in zip(sentences_from_breaks(words, breaks), texts):
        if paras and s[0].speaker == prev:
            sep = " " if paras[-1][-1:].isascii() and t[:1].isascii() else ""
            paras[-1] += sep + t
        else:
            paras.append(t)
        prev = s[-1].speaker
    return "\n\n".join(paras) + "\n"


def write_all(out_dir: Path, stem: str, words: list[Word], breaks: list[int], translations: list[str],
              gap_threshold: float = 0.0) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    src = [speaker_text(s) for s in sentences_from_breaks(words, breaks)]
    times = timeline(words, breaks, gap_threshold)
    files = {
        f"{stem}.src.srt": srt(times, src),
        f"{stem}.tgt.srt": srt(times, translations),
        f"{stem}.src.txt": transcript(words, breaks, src),
        f"{stem}.tgt.txt": transcript(words, breaks, translations),
    }
    paths = []
    for name, content in files.items():
        p = out_dir / name
        p.write_text(content, encoding="utf-8")
        paths.append(p)
    return paths
