"""Local project file (JSON): ASR words, sentence breaks, translations and glossary in one place."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from .glossary import Term
from .models import Word, sentences_from_breaks

VERSION = 1
SUFFIX = ".json"


@dataclass
class Project:
    video: str = ""  # path of the source video (may be stale if the file moved)
    source_lang: str = ""
    target_lang: str = ""
    words: list[Word] = field(default_factory=list)  # ASR result; Word.id == index
    breaks: list[int] = field(default_factory=lambda: [0])  # sorted sentence-start word indices, contains 0
    translations: list[str] = field(default_factory=list)  # one per sentence; [] = not translated / stale
    glossary: list[Term] = field(default_factory=list)
    updated: str = ""

    def to_dict(self) -> dict:
        return {
            "version": VERSION,
            "updated": self.updated,
            "video": self.video,
            "source_lang": self.source_lang,
            "target_lang": self.target_lang,
            "words": [asdict(w) for w in self.words],
            "breaks": self.breaks,
            "translations": self.translations,
            "glossary": [asdict(t) for t in self.glossary],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        if d.get("version", 0) > VERSION:
            raise ValueError(f"工程文件版本 {d['version']} 高于当前支持的 {VERSION}")
        words = [Word(i, str(w["text"]), float(w["start"]), float(w["end"]), w.get("speaker"))
                 for i, w in enumerate(d.get("words", []))]
        breaks = sorted({0, *[b for b in d.get("breaks", []) if isinstance(b, int) and 0 < b < len(words)]})
        translations = [str(t) for t in d.get("translations", [])]
        if len(translations) != len(sentences_from_breaks(words, breaks)):
            translations = []  # inconsistent with the sentences: treat as stale
        return cls(
            video=d.get("video", ""),
            source_lang=d.get("source_lang", ""),
            target_lang=d.get("target_lang", ""),
            words=words,
            breaks=breaks,
            translations=translations,
            glossary=[Term(*(str(t.get(k, "")) for k in ("src", "tgt", "note"))) for t in d.get("glossary", [])],
            updated=d.get("updated", ""),
        )

    def save(self, path: Path) -> None:
        self.updated = datetime.now().isoformat(timespec="seconds")
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)  # atomic: a crash never leaves a half-written project

    @classmethod
    def load(cls, path: Path) -> "Project":
        p = cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
        if p.video and not Path(p.video).exists():  # project folder moved together with the video
            alt = path.parent / Path(p.video).name
            if alt.exists():
                p.video = str(alt)
        return p
