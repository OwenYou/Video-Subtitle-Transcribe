"""Extract the audio track with a user-supplied ffmpeg."""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

from .config import CACHE_DIR


def ffmpeg_exe(ffmpeg_dir: str) -> str:
    base = Path(ffmpeg_dir)
    for name in ("ffmpeg.exe", "ffmpeg", "bin/ffmpeg.exe", "bin/ffmpeg"):
        if (base / name).is_file():
            return str(base / name)
    raise FileNotFoundError(f"在 {ffmpeg_dir!r} 下找不到 ffmpeg")


# Opus, 16 kHz mono. Measured: 16 kbps is within the ASR's own noise of lossless for ordinary words, but it
# sometimes garbles proper nouns (FilmLight -> "film night"); 128 kbps did not. Bigger is only limited by the
# request size (50 MiB incl. base64), so pick the highest bitrate whose file still fits the budget below.
EXT = "ogg"
BITRATES = [128, 96, 64, 48, 32, 24, 16]  # kbps
BUDGET_BYTES = 24_000_000  # stays under MAX_SINGLE_BYTES so the file is never chunked
MIN_BITRATE = BITRATES[-1]
MAX_SINGLE_BYTES = 30_000_000  # larger files are sent in chunks (see asr.transcribe)


def codec(kbps: int) -> list[str]:
    return ["-c:a", "libopus", "-b:a", f"{kbps}k", "-ac", "1", "-ar", "16000"]


def pick_bitrate(seconds: float) -> int:
    return next((b for b in BITRATES if seconds * b * 125 <= BUDGET_BYTES), MIN_BITRATE)  # 1 kbps = 125 B/s


def extract_bitrate(seconds: float) -> int:
    """Bitrate of the extracted file. Audio so long that even 16 kbps exceeds one request will be chunked, and
    each chunk is re-encoded from this file, so keep it at the top bitrate instead of baking in 16 kbps."""
    if seconds * MIN_BITRATE * 125 > MAX_SINGLE_BYTES:
        return BITRATES[0]
    return pick_bitrate(seconds)


def extract_audio(video: Path, ffmpeg_dir: str) -> Path:
    CACHE_DIR.mkdir(exist_ok=True)
    out = CACHE_DIR / f"{video.stem}.{hashlib.sha1(str(video.resolve()).encode()).hexdigest()[:8]}.{EXT}"
    if out.exists() and out.stat().st_mtime >= video.stat().st_mtime:
        return out
    kbps = extract_bitrate(duration(video, ffmpeg_dir))
    cmd = [ffmpeg_exe(ffmpeg_dir), "-y", "-i", str(video), "-vn", *codec(kbps), str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 失败:\n{proc.stderr[-2000:]}")
    return out


def duration(media: Path, ffmpeg_dir: str) -> float:
    """Seconds, parsed from `ffmpeg -i` (a bare -i exits non-zero, which is fine: we only want stderr)."""
    proc = subprocess.run([ffmpeg_exe(ffmpeg_dir), "-i", str(media)], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not m:
        raise RuntimeError(f"无法读取音频时长:\n{proc.stderr[-1000:]}")
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])


def cut(mp3: Path, start: float, length: float, ffmpeg_dir: str) -> Path:
    """Re-encode [start, start+length) to its own file (same settings as extract_audio); reused when present."""
    d = CACHE_DIR / "chunks"
    d.mkdir(parents=True, exist_ok=True)
    kbps = pick_bitrate(length)
    out = d / f"{mp3.stem}.{start:.2f}+{length:.2f}.{kbps}k.{EXT}"
    if out.exists() and out.stat().st_mtime >= mp3.stat().st_mtime:
        return out
    cmd = [ffmpeg_exe(ffmpeg_dir), "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(mp3),
           "-vn", *codec(kbps), str(out)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 切片失败:\n{proc.stderr[-2000:]}")
    return out
