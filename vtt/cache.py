"""Tiny content-addressed JSON cache for expensive remote calls."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .config import CACHE_DIR


def key_of(*parts) -> str:
    blob = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load(kind: str, key: str):
    p = CACHE_DIR / kind / f"{key}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def store(kind: str, key: str, value) -> None:
    d = CACHE_DIR / kind
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
