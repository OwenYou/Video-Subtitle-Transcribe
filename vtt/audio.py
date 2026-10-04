"""Extract the audio track with a user-supplied ffmpeg."""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from .config import CACHE_DIR


def ffmpeg_exe(ffmpeg_dir: str) -> str:
    base = Path(ffmpeg_dir)
    for name in ("ffmpeg.exe", "ffmpeg", "bin/ffmpeg.exe", "bin/ffmpeg"):
        if (base / name).is_file():
            return str(base / name)
    raise FileNotFoundError(f"在 {ffmpeg_dir!r} 下找不到 ffmpeg")


def extract_mp3(video: Path, ffmpeg_dir: str) -> Path:
    CACHE_DIR.mkdir(exist_ok=True)
    out = CACHE_DIR / f"{video.stem}.{hashlib.sha1(str(video.resolve()).encode()).hexdigest()[:8]}.mp3"
    if out.exists() and out.stat().st_mtime >= video.stat().st_mtime:
        return out
    # 16 kHz mono, 64 kbps: plenty for speech and keeps the base64 payload small.
    cmd = [ffmpeg_exe(ffmpeg_dir), "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
           "-b:a", "64k", str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 失败:\n{proc.stderr[-2000:]}")
    return out
