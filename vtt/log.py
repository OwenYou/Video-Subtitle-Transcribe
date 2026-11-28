"""Application logging: rotating file under logs/ plus stderr; also catches uncaught exceptions."""
from __future__ import annotations

import json
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

from .config import ROOT

LOG_DIR = ROOT / "logs"
DUMP_DIR = LOG_DIR / "dumps"  # full request/response of failed LLM calls
_FMT = "%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"
_configured = False


def setup(level: int = logging.DEBUG) -> None:
    """Idempotent. Call once at startup."""
    global _configured
    if _configured:
        return
    _configured = True
    LOG_DIR.mkdir(exist_ok=True)
    root = logging.getLogger("vtt")
    root.setLevel(level)
    fh = RotatingFileHandler(LOG_DIR / "vtt.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    fh.setFormatter(logging.Formatter(_FMT))
    sh = logging.StreamHandler()
    sh.setLevel(logging.INFO)
    sh.setFormatter(logging.Formatter(_FMT))
    root.addHandler(fh)
    root.addHandler(sh)
    for noisy in ("httpx", "httpcore", "openai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    def _hook(exc_type, exc, tb):
        root.critical("未捕获异常", exc_info=(exc_type, exc, tb))
    sys.excepthook = _hook
    threading.excepthook = lambda a: root.critical(
        "线程未捕获异常", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    root.info("日志启动,日志目录 %s", LOG_DIR)


def get(name: str) -> logging.Logger:
    return logging.getLogger(f"vtt.{name}")


def dump(kind: str, payload: dict) -> str:
    """Write a full diagnostic payload to logs/dumps/ and return its path."""
    DUMP_DIR.mkdir(parents=True, exist_ok=True)
    p = DUMP_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{kind}_{int(time.time() * 1000) % 1000:03d}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return str(p)
