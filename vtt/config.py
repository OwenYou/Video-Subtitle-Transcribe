"""Settings (config.json, editable in the GUI) and secrets (apikey.json, never in the GUI file)."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
APIKEY_PATH = ROOT / "apikey.json"
CACHE_DIR = ROOT / "cache"


@dataclass
class Settings:
    ffmpeg_dir: str = "C:\\Program Files\\ffmpeg-8.0.1-full_build-shared"
    asr_url: str = "https://openrouter.ai/api/v1/audio/transcriptions"
    asr_model: str = "microsoft/mai-transcribe-2"
    # Free-form JSON merged into the ASR request body (e.g. provider passthrough options).
    asr_extra: dict = field(default_factory=lambda: {"provider": {"options": {"azure": {
        "enhancedMode": {"modelOptions": {"transcribeStyle": "clean"}}}}}})
    diarize: bool = True
    # Long audio is sent in overlapping chunks (the API rejects request bodies over 50 MiB, base64 included).
    asr_chunk_seconds: int = 1800
    asr_overlap_seconds: int = 30
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-flash"
    source_lang: str = ""  # empty = auto-detect
    target_lang: str = "zh"
    close_gaps: bool = True  # export: extend a subtitle to the next one when the gap between them is small
    gap_threshold: float = 0.2  # seconds; gaps <= this are closed
    autosave: bool = True  # write the project file after every change / on close

    @classmethod
    def load(cls) -> "Settings":
        if CONFIG_PATH.exists():
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            return cls(**known)
        return cls()

    def save(self) -> None:
        CONFIG_PATH.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


def load_keys() -> dict[str, str]:
    """apikey.json, overridden by env vars VTT_ASR_API_KEY / VTT_LLM_API_KEY."""
    keys = {"asr_api_key": "", "llm_api_key": ""}
    if APIKEY_PATH.exists():
        keys.update(json.loads(APIKEY_PATH.read_text(encoding="utf-8")))
    for name, env in (("asr_api_key", "VTT_ASR_API_KEY"), ("llm_api_key", "VTT_LLM_API_KEY")):
        if os.environ.get(env):
            keys[name] = os.environ[env]
    return keys
