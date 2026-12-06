from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from e2a.model import Segment
from e2a.tts import SAMPLE_RATE, Narrator, cache_key, chunk_text, ensure_model, render_chapter, render_segments

MODEL = Path("models") / "kokoro-multi-lang-v1_0"


def test_chunk_text_keeps_every_word():
    text = ("word " * 300).strip() + ". Short one."
    chunks = chunk_text(text, max_chars=400)
    assert all(len(c) <= 400 for c in chunks) and " ".join(chunks).split() == text.split()


def test_chunk_text_prefers_sentence_ends():
    assert chunk_text("One two. Three four.", max_chars=12) == ["One two.", "Three four."]


def test_cache_key_changes_with_inputs():
    s = [Segment("a", 0.75)]
    assert cache_key(s, 26, 1.0) != cache_key(s, 26, 1.1) != cache_key([Segment("b", 0.75)], 26, 1.0)
    assert cache_key(s, 26, 1.0) != cache_key([Segment("a", 0.45)], 26, 1.0)


def test_render_chapter_reuses_cache(tmp_path):
    class Fake:
        calls = 0
        sid, speed, max_chars = 26, 1.0, 400

        def synth(self, t):
            Fake.calls += 1
            return np.zeros(2400, np.float32)

    segs = [Segment("a", 0.5)]
    p1 = render_chapter(Fake(), segs, tmp_path)
    p2 = render_chapter(Fake(), segs, tmp_path)
    assert p1 == p2 and Fake.calls == 1
    assert sf.info(p1).duration == pytest.approx(0.1 + 0.5)
    assert not list(tmp_path.glob("*.tmp.wav"))


def test_ensure_model_skips_download_when_present(tmp_path, monkeypatch):
    (tmp_path / "kokoro-multi-lang-v1_0").mkdir()
    (tmp_path / "kokoro-multi-lang-v1_0" / "model.onnx").write_bytes(b"x")
    monkeypatch.setattr("urllib.request.urlretrieve", lambda *a, **k: pytest.fail("should not download"))
    assert ensure_model(tmp_path) == tmp_path / "kokoro-multi-lang-v1_0"


@pytest.mark.skipif(not MODEL.exists(), reason="model not downloaded")
def test_real_narrator_speaks():
    n = Narrator(MODEL)
    assert len(n.synth("Hello there.")) > SAMPLE_RATE * 0.3
    assert len(n.synth("HŪṂ!")) > 0   # diacritics stripped, not crashing


def test_number_heavy_text_is_chunked_on_spoken_length():   # Kokoro hard-exits past 510 tokens (Protein Book ch. 7)
    from e2a.tts import spoken_len
    s = "Data suggested 1.2-1.4 g/kg (0.54-0.63 g/lb) for endurance and 1.2-1.7 g/kg (0.54-0.77 g/lb) for strength. " * 4
    chunks = chunk_text(s)
    assert all(spoken_len(c) <= 400 for c in chunks) and " ".join(chunks) == " ".join(s.split())


def test_tick_runs_before_every_chunk():
    events = []

    class Fake:
        max_chars = 12

        def synth(self, t):
            events.append(("synth", t))
            return np.zeros(24, np.float32)

    render_segments(Fake(), [Segment("One two. Three four.", 0.1)], tick=lambda: events.append(("tick", "")))
    assert events == [("tick", ""), ("synth", "One two."), ("tick", ""), ("synth", "Three four.")]


def test_chunk_joins_get_a_pause():   # chunks were glued with no gap: "…itself.Therefore" at ~0.17 s
    class Fake:
        max_chars = 20

        def synth(self, t):
            return np.ones(10, np.float32)

    long = "One two three, four five six. Seven eight."
    out = render_segments(Fake(), [Segment(long, 0.0)])
    gaps = [len(g) / SAMPLE_RATE for g in "".join("1" if v else "0" for v in out).strip("0").split("1") if g]
    assert gaps == [0.2, 0.5]   # comma split, then sentence end; no gap after the segment's last chunk
