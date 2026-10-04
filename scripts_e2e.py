import sys, time
from pathlib import Path
from vtt import asr, export, glossary, segment, translate
from vtt.config import Settings, load_keys
from vtt.llm import LLM
from vtt.models import sentences_from_breaks, speaker_text
mp3 = Path(sys.argv[1]); st = Settings.load(); keys = load_keys(); llm = LLM(st, keys["llm_api_key"])
words, _ = asr.transcribe(mp3, st, keys["asr_api_key"], [])
t = time.time(); terms = glossary.extract(llm, words, st.target_lang)
print(f"terms {len(terms)} ({time.time()-t:.0f}s)"); [print("  ", x) for x in terms[:25]]
breaks = segment.split(llm, words, lambda d, n: print(f"  split {d}/{n}"))
sents = sentences_from_breaks(words, breaks)
print("sentences", len(sents), "avg words", len(words)/len(sents), "max", max(map(len, sents)))
trs = translate.translate(llm, words, breaks, terms, st.target_lang, lambda d, n: print(f"  trans {d}/{n}"))
for s, tr in list(zip(sents, trs))[:12]: print("-", speaker_text(s), "\n ", tr)
paths = export.write_all(Path("output"), "depth_keyer", words, breaks, trs); print(paths)
