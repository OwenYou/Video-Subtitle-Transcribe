from vtt import export, segment
from vtt.asr import parse_words
from vtt.models import Word, sentences_from_breaks, speaker_text


def words(n=8, spk=None):
    return [Word(i, f"w{i}", i * 1.0, i * 1.0 + 0.5, (spk or {}).get(i)) for i in range(n)]


def test_starts_tolerates_bad_llm_output():
    # duplicated id 2, missing id 5, out-of-range 99, non-int
    out = segment._starts([[0, 1, 2], [2, 3], [4, 6, 99], ["x"]], 0, 8)
    assert out == [0, 2, 4]


def test_sentences_cover_all_words_exactly_once():
    w = words()
    sents = sentences_from_breaks(w, [3, 3, 6, 100, -1])
    assert [x.id for s in sents for x in s] == list(range(8))


def test_srt_timelines_identical():
    w = words()
    times = export.timeline(w, [4])
    a = export.srt(times, ["a", "b"])
    b = export.srt(times, ["甲", "乙"])
    assert [l for l in a.splitlines() if "-->" in l] == [l for l in b.splitlines() if "-->" in l]
    assert "00:00:00,000 --> 00:00:03,500" in a


def test_speaker_dash():
    w = words(4, {0: 1, 1: 1, 2: 2, 3: 2})
    assert speaker_text(w) == "-w0 w1 -w2 w3"
    assert speaker_text(w[:2]) == "w0 w1"


def test_parse_words_skips_audio_events():
    r = {"words": [{"word": "Hi", "start": 0, "end": 1, "speaker": 0},
                   {"word": "(laughter)", "start": 1, "end": 2, "type": "audio_event"},
                   {"word": "there", "start": 2, "end": 3}]}
    ws = parse_words(r)
    assert [w.text for w in ws] == ["Hi", "there"] and [w.id for w in ws] == [0, 1]


def test_prompts_render_and_keep_json_braces():
    from vtt import prompts
    s = prompts.get("translate", "system", target="简体中文")
    assert "翻译成简体中文" in s and '{"translations"' in s and "{target}" not in s
    u = prompts.get("translate", "user", glossary="G", full="F", previous="P", sentences="S")
    assert all(x in u for x in ("G", "F", "P", "S")) and "{" not in u
    g = prompts.get("glossary", "user", target="zh", text="{target}")  # values are not re-substituted
    assert "{target}" in g
    assert '{"terms"' in prompts.get("glossary", "system")
    assert '{"sentences"' in prompts.get("segment", "system")
    assert "{existing}" not in prompts.get("glossary", "user_existing", existing="E")


def test_project_roundtrip_and_sanitizing(tmp_path):
    from vtt.glossary import Term
    from vtt.project import Project
    w = words(6, {0: 1, 1: 1})
    p = Project("v.mp4", "en", "zh", w, [0, 3], ["甲", "乙"], [Term("a", "b", "c")])
    f = tmp_path / "x.json"
    p.save(f)
    q = Project.load(f)
    assert q.words == w and q.breaks == [0, 3] and q.translations == ["甲", "乙"] and q.glossary == p.glossary
    d = p.to_dict()
    d["breaks"] = [3, 3, 99, -1]  # sanitized -> still 2 sentences
    d["translations"] = ["only one"]  # mismatch -> dropped as stale
    r = Project.from_dict(d)
    assert r.breaks == [0, 3] and r.translations == []
    assert not list(tmp_path.glob("*.tmp"))


def test_delete_word_shifts_breaks_and_ids():
    from vtt.models import delete_word
    w = words(6)
    nw, nb = delete_word(w, [0, 2, 3, 5], 1)
    assert [x.id for x in nw] == list(range(5)) and [x.text for x in nw] == ["w0", "w2", "w3", "w4", "w5"]
    assert nb == [0, 1, 2, 4]
    nw, nb = delete_word(w, [0, 2, 3, 5], 2)  # w2 starts a sentence; next word takes over
    assert nb == [0, 2, 4]
    nw, nb = delete_word(w, [0, 2, 3, 5], 5)  # sole word of the last sentence: sentence disappears
    assert nb == [0, 2, 3]


def test_close_gaps():
    t = [(0.0, 1.0), (1.2, 2.0), (2.5, 3.0), (2.9, 4.0)]  # gaps: 0.2 (close), 0.5 (keep), -0.1 overlap (keep)
    assert export.close_gaps(t, 0.2) == [(0.0, 1.2), (1.2, 2.0), (2.5, 3.0), (2.9, 4.0)]
    assert export.close_gaps(t, 0.5)[1] == (1.2, 2.5)
    w = words(4)  # words 1s apart, 0.5s long -> 0.5s gaps between 2-word sentences
    assert export.timeline(w, [2]) == [(0.0, 1.5), (2.0, 3.5)]
    assert export.timeline(w, [1, 2, 3], 0.5)[0] == (0.0, 1.0)
