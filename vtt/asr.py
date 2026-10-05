"""ASR via OpenRouter /audio/transcriptions (MAI-Transcribe-2), with local caching."""
from __future__ import annotations

import base64
import hashlib
import time
from bisect import bisect_left
from dataclasses import replace
from pathlib import Path
from typing import Callable

import httpx

from . import audio, cache
from .config import Settings
from .models import Word


def _merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v
    return dst


# Measured against OpenRouter (microsoft/mai-transcribe-2): the request body (base64 included) is capped at
# 52428800 bytes (HTTP 413), i.e. ~39 MB of raw audio (~5 h of 16 kbps opus). No duration limit was hit: a 4 h
# file came back complete; 8 h died with a gateway 524 timeout. Stay under the size cap before chunking.
MAX_SINGLE_BYTES = audio.MAX_SINGLE_BYTES

MAX_PHRASE_WORDS = 6  # Azure phraseList: a phrase of 7+ words makes the provider return 400 (verified)


def usable_keyterms(keyterms: list[str]) -> list[str]:
    return [t for t in keyterms if len(t.split()) <= MAX_PHRASE_WORDS]


def build_request(audio_bytes: bytes, st: Settings, keyterms: list[str], fmt: str = "ogg") -> dict:
    # OpenRouter's top-level `diarize`/`keyterms` are rejected for this model (400); the Azure
    # passthrough (`provider.options.azure`) accepts diarization and phraseList (verified).
    azure: dict = {}
    if st.diarize:
        azure["diarization"] = {"enabled": True}
    keyterms = usable_keyterms(keyterms)
    if keyterms:
        azure["phraseList"] = {"phrases": keyterms}
    body: dict = {
        "model": st.asr_model,
        "input_audio": {"data": base64.b64encode(audio_bytes).decode(), "format": fmt},
        "response_format": "verbose_json",
        "timestamp_granularities": ["word"],
        "provider": {"options": {"azure": azure}},
    }
    if st.source_lang:
        body["language"] = st.source_lang
    return _merge(body, st.asr_extra)


def _words_of(resp: dict) -> list[Word]:
    words = []
    for w in resp.get("words") or []:
        if w.get("type", "word") != "word":
            continue  # drop audio events like "(laughter)"
        words.append(Word(len(words), w["word"], float(w["start"]), float(w["end"]), w.get("speaker")))
    return words


def parse_words(resp: dict) -> list[Word]:
    words = _words_of(resp)
    if not words:
        raise RuntimeError("ASR 响应中没有 word 级时间戳(检查 diarize/timestamp 参数是否被服务端支持)")
    return words


def _request(audio_bytes: bytes, fmt: str, st: Settings, api_key: str, keyterms: list[str]) -> dict:
    """One /audio/transcriptions call, cached by audio hash + request parameters."""
    body = build_request(audio_bytes, st, keyterms, fmt)
    sanitized = {**body, "input_audio": {"sha256": hashlib.sha256(audio_bytes).hexdigest()}}
    key = cache.key_of(st.asr_url, sanitized)
    raw = cache.load("asr", key)
    if raw is None:
        if not api_key:
            raise RuntimeError("未配置 asr_api_key(apikey.json)")
        for attempt in range(4):  # 429 = rate limited upstream; back off and retry
            r = httpx.post(st.asr_url, json=body, headers={"Authorization": f"Bearer {api_key}"},
                           timeout=httpx.Timeout(600, connect=30))
            if r.status_code != 429:
                break
            time.sleep(2 ** attempt)
        if r.status_code != 200:
            raise RuntimeError(f"ASR 请求失败 {r.status_code}: {r.text[:1000]}")
        raw = r.json()
        if raw.get("error"):  # OpenRouter can wrap an upstream failure in a 200; never cache it
            raise RuntimeError(f"ASR 请求失败: {raw['error']}")
        cache.store("asr", key, raw)
    return raw


# ---------- long audio: overlapping chunks ----------

def plan_chunks(total: float, chunk: float, overlap: float) -> list[tuple[float, float]]:
    """(start, end) windows; consecutive windows share `overlap` seconds. A short tail is absorbed."""
    if chunk < 4 * overlap:
        raise ValueError("asr_chunk_seconds 必须不小于 4 倍 asr_overlap_seconds")
    out, start = [], 0.0
    while True:
        end = start + chunk
        if total - end < 2 * overlap:  # the next chunk would add almost nothing new
            out.append((start, total))
            return out
        out.append((start, end))
        start = end - overlap


def _free(words: list[Word], lo: float, hi: float) -> list[tuple[float, float]]:
    """Sub-intervals of [lo, hi] not covered by any word."""
    out, t = [], lo
    for w in words:
        if w.end <= t:
            continue
        if w.start >= hi:
            break
        if w.start > t:
            out.append((t, w.start))
        t = max(t, w.end)
    if t < hi:
        out.append((t, hi))
    return out


def _cut_point(prev: list[Word], nxt: list[Word], lo: float, hi: float) -> float:
    """Where to hand over from `prev` to `nxt` inside their overlap [lo, hi]: the middle of the longest pause
    that *both* transcripts agree on (so no word straddles it); otherwise the middle of the overlap."""
    m = min(5.0, (hi - lo) / 4)  # words close to a chunk edge are the least reliable
    lo, hi = lo + m, hi - m
    best = None
    for a0, a1 in _free(prev, lo, hi):
        for b0, b1 in _free(nxt, lo, hi):
            s, e = max(a0, b0), min(a1, b1)
            if e > s and (best is None or e - s > best[1] - best[0]):
                best = (s, e)
    return (best[0] + best[1]) / 2 if best else (lo + hi) / 2


def _align_speakers(prev: list[Word], cur: list[Word], lo: float, hi: float) -> None:
    """Diarization labels are per request. Relabel `cur` so speakers match `prev`, judged by who is speaking
    at the same time inside the overlap [lo, hi]. Labels with no evidence get fresh ids."""
    starts = [w.start for w in prev]
    votes: dict[tuple[int, int], float] = {}
    for w in cur:
        if w.speaker is None or w.end <= lo or w.start >= hi:
            continue
        k = max(bisect_left(starts, w.start - 10) - 1, 0)  # prev is sorted by start; only look near w
        while k < len(prev) and prev[k].start < w.end:
            p = prev[k]
            ov = min(w.end, p.end) - max(w.start, p.start)
            if ov > 0 and p.speaker is not None:
                votes[(w.speaker, p.speaker)] = votes.get((w.speaker, p.speaker), 0) + ov
            k += 1
    mapping: dict[int, int] = {}
    for (new, old), _ in sorted(votes.items(), key=lambda kv: -kv[1]):  # one-to-one, strongest evidence first
        if new not in mapping and old not in mapping.values():
            mapping[new] = old
    used = {w.speaker for w in prev if w.speaker is not None} | set(mapping.values())
    fresh = max(used, default=-1) + 1
    for w in cur:
        if w.speaker is not None and w.speaker not in mapping:
            mapping[w.speaker] = fresh
            fresh += 1
    for w in cur:
        if w.speaker is not None:
            w.speaker = mapping[w.speaker]


def merge_chunks(chunks: list[tuple[float, float, list[Word]]]) -> list[Word]:
    """chunks = [(start, end, words already on the global timeline)], in order. Each word is kept from exactly
    one chunk: the hand-over happens at a cut point inside every overlap."""
    cuts = []
    for k in range(1, len(chunks)):
        (_, prev_end, prev), (start, _, cur) = chunks[k - 1], chunks[k]
        _align_speakers(prev, cur, start, prev_end)  # relabel first: later chunks align against global labels
        cuts.append(_cut_point(prev, cur, start, prev_end))
    merged: list[Word] = []
    for k, (_, _, words) in enumerate(chunks):
        lo = cuts[k - 1] if k else float("-inf")
        hi = cuts[k] if k < len(cuts) else float("inf")
        merged += [w for w in words if lo <= (w.start + w.end) / 2 < hi]
    return [replace(w, id=i) for i, w in enumerate(merged)]


def transcribe(mp3: Path, st: Settings, api_key: str, keyterms: list[str],
               progress: Callable[[str], None] | None = None) -> tuple[list[Word], dict]:
    """Returns (words, raw_response). Cached by audio hash + request parameters.
    Audio too big for one request is cut into overlapping chunks and stitched back together."""
    if mp3.stat().st_size <= MAX_SINGLE_BYTES:
        raw = _request(mp3.read_bytes(), mp3.suffix[1:], st, api_key, keyterms)
        return parse_words(raw), raw
    say = progress or (lambda _: None)
    windows = plan_chunks(audio.duration(mp3, st.ffmpeg_dir), st.asr_chunk_seconds, st.asr_overlap_seconds)
    chunks, raws = [], []
    for i, (start, end) in enumerate(windows, 1):
        say(f"ASR 转写第 {i}/{len(windows)} 片({start / 60:.0f}–{end / 60:.0f} 分钟,命中缓存则立即返回)…")
        piece = audio.cut(mp3, start, end - start, st.ffmpeg_dir)
        raw = _request(piece.read_bytes(), audio.EXT, st, api_key, keyterms)
        words = [replace(w, start=w.start + start, end=w.end + start) for w in _words_of(raw)]  # empty = silence
        chunks.append((start, end, words))
        raws.append({"start": start, "end": end, "response": raw})
    words = merge_chunks(chunks)
    if not words:
        raise RuntimeError("ASR 响应中没有 word 级时间戳(检查 diarize/timestamp 参数是否被服务端支持)")
    return words, {"chunks": raws}
