"""XTTS v2 voice cloning (the engine inside ebook2audiobook), driven through the same render path as Kokoro."""
import hashlib
import os
from pathlib import Path

import numpy as np

from e2a.tts import chunk_text, plain

MODEL_NAME = "tts_models/multilingual/multi-dataset/xtts_v2"


def voice_id(voice_wav: Path) -> str:
    """Cache identity of a cloned voice: a new clip is a new voice, so no chapter of the old one is reused."""
    return "xtts:" + hashlib.sha256(Path(voice_wav).read_bytes()).hexdigest()[:16]


def ensure_xtts(models_dir: Path) -> Path:
    """The XTTS model folder, downloaded once (~1.8 GB). coqui-tts keeps it in the Hugging Face cache
    (~/.cache/huggingface), not under models/; models_dir is kept for symmetry with tts.ensure_model."""
    os.environ["COQUI_TOS_AGREED"] = "1"   # Coqui Public Model License: non-commercial, fine for a private library
    from TTS.utils.manage import ModelManager
    return Path(ModelManager().download_model(MODEL_NAME)[0]).parent


def _soundfile_load(path, sampling_rate):
    """XTTS's loader goes through torchcodec, which needs FFmpeg DLLs this PC doesn't have."""
    import soundfile as sf
    import torch
    import torchaudio
    a, sr = sf.read(path, dtype="float32", always_2d=True)
    a = torch.from_numpy(a.mean(1)).unsqueeze(0)
    return torchaudio.functional.resample(a, sr, sampling_rate) if sr != sampling_rate else a


def _load_model(model_dir: Path):
    import TTS.tts.models.xtts as xtts_mod
    from TTS.tts.configs.xtts_config import XttsConfig
    xtts_mod.load_audio = _soundfile_load
    config = XttsConfig()
    config.load_json(str(Path(model_dir) / "config.json"))
    model = xtts_mod.Xtts.init_from_config(config)
    model.load_checkpoint(config, checkpoint_dir=str(model_dir), eval=True)
    return model


class CloneNarrator:
    max_chars = 240   # XTTS warns past 250 characters of English and starts dropping words

    def __init__(self, model_dir: Path, voice_wav: Path, speed: float = 1.0, threads: int = 8):
        self.sid, self.speed = voice_id(voice_wav), speed
        self.set_threads(threads)
        self._model = _load_model(model_dir)
        self._latent, self._embedding = self._model.get_conditioning_latents(audio_path=[str(voice_wav)])

    def set_threads(self, n: int) -> None:
        import torch
        torch.set_num_threads(n)
        self.threads = n

    def synth(self, text: str) -> np.ndarray:
        parts = [np.asarray(self._model.inference(c, "en", self._latent, self._embedding, speed=self.speed)["wav"],
                            np.float32) for c in chunk_text(plain(text), self.max_chars)]
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)
