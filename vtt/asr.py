"""ASR via OpenRouter /audio/transcriptions (MAI-Transcribe-2), with local caching."""
from __future__ import annotations

import base64
import hashlib
import time
from pathlib import Path

import httpx

from . import cache
from .config import Settings
from .models import Word


def _merge(dst: dict, src: dict) -> dict:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v
    return dst


MAX_PHRASE_WORDS = 6  # Azure phraseList: a phrase of 7+ words makes the provider return 400 (verified)


def usable_keyterms(keyterms: list[str]) -> list[str]:
    return [t for t in keyterms if len(t.split()) <= MAX_PHRASE_WORDS]


def build_request(audio: bytes, st: Settings, keyterms: list[str]) -> dict:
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
        "input_audio": {"data": base64.b64encode(audio).decode(), "format": "mp3"},
        "response_format": "verbose_json",
        "timestamp_granularities": ["word"],
        "provider": {"options": {"azure": azure}},
    }
    if st.source_lang:
        body["language"] = st.source_lang
    return _merge(body, st.asr_extra)


def parse_words(resp: dict) -> list[Word]:
    words = []
    for w in resp.get("words") or []:
        if w.get("type", "word") != "word":
            continue  # drop audio events like "(laughter)"
        words.append(Word(len(words), w["word"], float(w["start"]), float(w["end"]), w.get("speaker")))
    if not words:
        raise RuntimeError("ASR 响应中没有 word 级时间戳(检查 diarize/timestamp 参数是否被服务端支持)")
    return words


def transcribe(mp3: Path, st: Settings, api_key: str, keyterms: list[str]) -> tuple[list[Word], dict]:
    """Returns (words, raw_response). Cached by audio hash + request parameters."""
    audio = mp3.read_bytes()
    body = build_request(audio, st, keyterms)
    sanitized = {**body, "input_audio": {"sha256": hashlib.sha256(audio).hexdigest()}}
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
    return parse_words(raw), raw
