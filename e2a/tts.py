"""Kokoro narration via sherpa-onnx, with a per-chapter WAV cache."""
import hashlib
import json
import os
import re
import tarfile
import unicodedata
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

from e2a.model import Segment

MODEL_NAME = "kokoro-multi-lang-v1_0"
MODEL_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{MODEL_NAME}.tar.bz2"
SID = 26
VOICE_NAME = "bm_george"
SAMPLE_RATE = 24000


def ensure_model(models_dir: Path) -> Path:
    target = Path(models_dir) / MODEL_NAME
    if (target / "model.onnx").exists():
        return target
    Path(models_dir).mkdir(parents=True, exist_ok=True)
    archive = Path(models_dir) / f"{MODEL_NAME}.tar.bz2"
    print(f"Downloading voice model (~333 MB) to {models_dir} ...", flush=True)
    urllib.request.urlretrieve(MODEL_URL, archive)
    with tarfile.open(archive) as t:
        t.extractall(models_dir, filter="data")
    archive.unlink()
    return target


def spoken_len(s: str) -> int:
    """Rough length once read aloud: "1.2-1.4 g/kg" becomes "one point two to one point four grams per kilogram".
    Kokoro hard-exits the whole process past 510 phoneme tokens, so chunks are sized on this, not raw characters."""
    return len(s) + sum(5 * c.isdigit() + 8 * (c in "%/=+<>~&@#$") for c in s)


def _split(piece: str, max_chars: int, seps: list[str]) -> list[str]:
    if spoken_len(piece) <= max_chars:
        return [piece]
    if not seps:  # hard split on spaces
        out, cur = [], ""
        for w in piece.split():
            if cur and spoken_len(f"{cur} {w}") > max_chars:
                out.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}" if cur else w
        return out + ([cur] if cur else [])
    parts = [p for p in re.split(seps[0], piece) if p.strip()]
    return [c for p in parts for c in _split(p.strip(), max_chars, seps[1:])]


def plain(text: str) -> str:
    """Accents dropped (ākāśa -> akasa): the respellings carry the pronunciation, not the diacritics."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def chunk_text(text: str, max_chars: int = 400) -> list[str]:
    pieces = _split(" ".join(text.split()), max_chars, [r"(?<=[.!?])\s+", r"(?<=[;:,])\s+"])
    chunks, cur = [], ""
    for p in pieces:
        if cur and spoken_len(f"{cur} {p}") > max_chars:
            chunks.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}" if cur else p
    return chunks + ([cur] if cur else [])


class Narrator:
    max_chars = 400

    def __init__(self, model_dir: Path, sid: int = SID, speed: float = 1.0, threads: int = 8):
        self.sid, self.speed, self._dir, self.threads = sid, speed, Path(model_dir), None
        self.set_threads(threads)

    def set_threads(self, n: int) -> None:
        """sherpa-onnx fixes its thread count when built, so a change rebuilds the engine (a second or two)."""
        if n == self.threads:
            return
        import sherpa_onnx as so
        d, self.threads = self._dir, n
        self._tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
            kokoro=so.OfflineTtsKokoroModelConfig(
                model=str(d / "model.onnx"), voices=str(d / "voices.bin"), tokens=str(d / "tokens.txt"),
                data_dir=str(d / "espeak-ng-data"), lexicon=f"{d / 'lexicon-us-en.txt'},{d / 'lexicon-gb-en.txt'}"),
            num_threads=n)))

    def synth(self, text: str) -> np.ndarray:
        parts = [np.asarray(self._tts.generate(c, sid=self.sid, speed=self.speed).samples, np.float32)
                 for c in chunk_text(plain(text))]
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)


SENTENCE_GAP, CLAUSE_GAP = 0.5, 0.2   # silence added between chunks of one segment


def render_segments(n, segs: list[Segment], tick=None) -> np.ndarray:
    """tick() runs before every chunk, so a long chapter can change threads mid-way (night starts at 22:00)."""
    parts = []
    for s in segs:
        chunks = chunk_text(s.text, n.max_chars) if s.text else []
        for i, c in enumerate(chunks):
            if tick:
                tick()
            parts.append(n.synth(c))
            if i < len(chunks) - 1:   # the engine leaves ~0.17 s at a join, so sentences across it ran together
                parts.append(np.zeros(int(SAMPLE_RATE * (SENTENCE_GAP if c[-1] in ".!?\"'”’" else CLAUSE_GAP)), np.float32))
        parts.append(np.zeros(int(SAMPLE_RATE * s.pause), np.float32))
    return np.concatenate(parts) if parts else np.zeros(0, np.float32)


def cache_key(segs: list[Segment], sid: int, speed: float) -> str:
    payload = json.dumps([sid, speed, [[s.text, s.pause] for s in segs]], ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def render_chapter(n, segs: list[Segment], cache_dir: Path, tick=None) -> Path:
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"{cache_key(segs, n.sid, n.speed)}.wav"
    if out.exists():
        return out
    tmp = out.with_suffix(".tmp.wav")
    sf.write(tmp, render_segments(n, segs, tick), SAMPLE_RATE, subtype="PCM_16")
    os.replace(tmp, out)
    return out
