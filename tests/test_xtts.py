from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import e2a.xtts as xtts
from e2a.model import Segment
from e2a.tts import cache_key, spoken_len

XTTS_DIR = next(Path.home().glob(".cache/huggingface/hub/models--tts-hub--XTTS-v2/snapshots/*"), Path("missing"))


class FakeModel:
    def __init__(self):
        self.said: list[tuple[str, float]] = []

    def get_conditioning_latents(self, audio_path):
        return "latent", "embedding"

    def inference(self, text, language, gpt_cond_latent, speaker_embedding, speed=1.0, **k):
        assert (language, gpt_cond_latent, speaker_embedding) == ("en", "latent", "embedding")
        self.said.append((text, speed))
        return {"wav": np.zeros(240, np.float32)}


@pytest.fixture
def clone(tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(xtts, "_load_model", lambda d: model)
    wav = tmp_path / "voice.wav"
    sf.write(wav, np.zeros(2400, np.float32), 24000)
    return xtts.CloneNarrator(tmp_path, wav, speed=1.1, threads=3), model, wav


def test_voice_id_follows_file_content(tmp_path):
    a = tmp_path / "a.wav"
    a.write_bytes(b"one")
    first = xtts.voice_id(a)
    assert first == xtts.voice_id(a) and first.startswith("xtts:") and len(first) == 21
    a.write_bytes(b"two")
    assert xtts.voice_id(a) != first


def test_synth_chunks_to_xtts_limit(clone):
    n, model, wav = clone
    text = " ".join(["The ākāśa of mind is open and clear."] * 55)   # ~2,000 characters
    out = n.synth(text)
    assert all(spoken_len(t) <= 240 for t, _ in model.said) and len(model.said) > 1
    assert " ".join(t for t, _ in model.said).split() == text.replace("ākāśa", "akasa").split()
    assert {s for _, s in model.said} == {1.1} and out.dtype == np.float32
    assert n.sid == xtts.voice_id(wav) and n.max_chars == 240


def test_cache_key_separates_voices():
    segs = [Segment("a", 0.5)]
    keys = {cache_key(segs, "xtts:" + "a" * 16, 1.0), cache_key(segs, "xtts:" + "b" * 16, 1.0), cache_key(segs, 26, 1.0)}
    assert len(keys) == 3


def test_set_threads_sets_torch_threads(clone):
    import torch
    before = torch.get_num_threads()
    try:
        clone[0].set_threads(2)
        assert torch.get_num_threads() == 2
    finally:
        torch.set_num_threads(before)


@pytest.mark.slow
def test_real_clone_renders(tmp_path):
    if not (XTTS_DIR / "model.pth").exists():
        pytest.skip("XTTS model not downloaded")
    ref = tmp_path / "ref.wav"
    sf.write(ref, 0.1 * np.sin(np.linspace(0, 2000, 24000 * 6)).astype(np.float32), 24000)
    out = xtts.CloneNarrator(XTTS_DIR, ref, threads=8).synth("Hello there.")
    assert len(out) > 2400
