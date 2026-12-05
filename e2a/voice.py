"""The book's narrator voice: find the author speaking on YouTube, cut a reference clip, and keep the owner's
choice in voice.json in the book's work folder. States: pending (a clip waits for the owner's ear), approved,
george (Kokoro, as before), none (nothing usable found; only George or the owner's own voice.wav)."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from e2a.pronounce import fold
from e2a.xtts import voice_id

STATE, CLIP = "voice.json", "voice.wav"
START, LENGTH, SPAN = 60, 25, 240   # skip the intro; the cleanest 25 s of the next 4 minutes is the clip
CLEAN = 25.0     # dB from the speech down to the pauses between phrases; under this, music or noise fills them
TARGET = -18.0   # dBFS the speech is brought to, so a quiet recording plays (and clones) at a normal level
TRIES = 4        # noisy candidates downloaded before settling for the cleanest of them
MULTI = re.compile(r"\b(interviews?|conversations?|podcast|dialogue|discuss\w*|with|ft|feat)\b|&", re.I)
NOT_THEM = re.compile(r"\b(reads?|reading|audiobook|chapter|ep\.|episode|book review)", re.I)
MIN_S, MAX_S = 3 * 60, 90 * 60


def rank(entries: list[dict], author: str) -> list[dict]:
    """Recordings most likely to be the author talking. Name-only matches are not enough: most hits for an author
    are other people reading their books aloud, so those titles go, and the author's own channel or a title that
    has them speaking ("K. Dowman: ...", "Ann Author on ...", "interview with ...") goes first."""
    surname = fold(author).split()[-1]
    speaker = re.compile(rf"^[\w. ]*\b{re.escape(surname)}\b\s*(:|-|\bon\b)", re.I)
    keep = [e for e in entries
            if surname in fold(f"{e.get('title', '')} {e.get('channel', '')}")
            and not NOT_THEM.search(e.get("title", ""))
            and (e.get("duration") is None or MIN_S <= e["duration"] <= MAX_S)]
    return sorted(keep, key=lambda e: (surname not in fold(e.get("channel", "")),   # their own channel: solo talks
                                       bool(MULTI.search(e.get("title", ""))),        # two voices blend in the clone
                                       not speaker.search(fold(e.get("title", "")))))


def _ydl(extra: dict):
    import yt_dlp
    return yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noprogress": True,
                             "js_runtimes": {"node": {}}, **extra})


def search(author: str) -> list[dict]:
    seen, out = set(), []
    with _ydl({"extract_flat": True}) as y:
        for q in (f'ytsearch10:"{author}" talk', f'ytsearch10:"{author}" lecture', f'ytsearch10:"{author}" interview'):
            for e in y.extract_info(q, download=False).get("entries") or []:
                if e and e.get("id") not in seen:
                    seen.add(e["id"])
                    out.append({"id": e["id"], "url": f"https://www.youtube.com/watch?v={e['id']}",
                                "title": e.get("title") or "", "channel": e.get("channel") or e.get("uploader") or "",
                                "duration": e.get("duration")})
    return out


FRAME = 0.05   # seconds


def _levels(a: np.ndarray, sr: int) -> np.ndarray:
    n = int(sr * FRAME)
    k = len(a) // n
    return 20 * np.log10(np.sqrt((a[:k * n].reshape(k, n) ** 2).mean(1)) + 1e-9)


def best_window(a: np.ndarray, sr: int, length: float = LENGTH) -> tuple[int, float]:
    """Start sample and score of the cleanest stretch: dB from the speech (90th percentile) down to the pauses
    (10th). Music or noise under the voice fills the pauses and shrinks it. A window that isn't mostly speech
    (digital silence, a long pause) is passed over, and the score is capped so a dead-silent gap can't win."""
    db, per = _levels(a, sr), int(length / FRAME)
    best = (0, 0.0)
    for i in range(0, max(1, len(db) - per + 1), int(1 / FRAME)):
        w = db[i:i + per]
        hi = np.percentile(w, 90)
        if (w > hi - 20).mean() < 0.35:   # slow speakers pause a lot; a long silence still fails
            continue
        live = w[w > -100]   # true digital zero (an edit, a gap in the upload) says nothing about the room
        if len(live) < per // 2:
            continue
        score = min(hi - np.percentile(live, 10), 50.0)
        if score > best[1]:
            best = (i, score)
    return int(best[0] * sr * FRAME), float(best[1])


def tighten(a: np.ndarray, sr: int, keep: float = 0.25) -> np.ndarray:
    """Every pause cut to its first `keep` seconds, so the clip is speech the clone can learn from. A pause is
    any stretch 20 dB under the speech; the cuts land in it, so they don't click."""
    n, db = int(sr * FRAME), _levels(a, sr)
    quiet, out, run = db < np.percentile(db, 90) - 20, [], 0
    for k, q in enumerate(quiet):
        run = run + 1 if q else 0
        if run * FRAME <= keep:
            out.append(a[k * n:(k + 1) * n])
    return np.concatenate(out) if out else a


def cut_clip(url: str, out: Path) -> float:
    """Download, take the cleanest 25 s of 4 minutes, bring the speech to TARGET, write atomically. Returns its score."""
    with tempfile.TemporaryDirectory() as td:
        with _ydl({"format": "bestaudio/best", "noplaylist": True, "outtmpl": str(Path(td) / "src.%(ext)s")}) as y:
            y.download([url])
        src, span = next(Path(td).glob("src.*")), Path(td) / "span.wav"
        for start in (START, 0):   # a short video has no 4 minutes after the intro: use all of it
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(start), "-t", str(SPAN), "-i", str(src),
                            "-ac", "1", "-ar", "24000", str(span)], check=True, capture_output=True)
            a, sr = sf.read(span, dtype="float32")
            if len(a) >= LENGTH * sr:
                break
        i, score = best_window(a, sr)   # scored with its pauses: they're where music and noise show
        clip = tighten(a[i:], sr)[:LENGTH * sr]
        if len(clip) < LENGTH * sr:   # the best stretch was near the end: the last 25 s, pauses cut
            clip = tighten(a, sr)[-LENGTH * sr:]
        speech = np.percentile(_levels(clip, sr), 90)
        clip = clip * min(10 ** ((TARGET - speech) / 20), 0.97 / max(float(np.abs(clip).max()), 1e-9))
        tmp = Path(out).with_suffix(".tmp.wav")
        sf.write(tmp, clip, sr, subtype="PCM_16")
        os.replace(tmp, out)
    return score


def load(wd: Path) -> dict | None:
    try:
        return json.loads((Path(wd) / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(wd: Path, d: dict) -> dict:
    p = Path(wd) / STATE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)
    return d


def _cut(wd: Path, d: dict) -> dict:
    """Clip the candidate at d['index']. A noisy one (music or hiss in the pauses) is passed over; after TRIES of
    them, the cleanest is used. Past the end of the list with nothing usable, 'none'."""
    Path(wd).mkdir(parents=True, exist_ok=True)   # a new book: the lookup runs before prepare makes the folder
    tried = []   # (score, index) of the noisy ones
    while d["index"] < len(d["candidates"]) and len(tried) < TRIES:
        try:
            q = cut_clip(d["candidates"][d["index"]]["url"], Path(wd) / CLIP)
        except Exception as e:   # a 403 or a dead video: try the next candidate
            d = {**d, "index": d["index"] + 1, "error": repr(e)}
            continue
        if q is None or q >= CLEAN:
            return _pending(wd, d, q)
        tried.append((q, d["index"]))
        d = {**d, "index": d["index"] + 1}
    if tried:
        q, i = max(tried)
        try:
            cut_clip(d["candidates"][i]["url"], Path(wd) / CLIP)
            return _pending(wd, {**d, "index": i, "resume": d["index"]}, q)   # Try next goes past all of them
        except Exception as e:
            d = {**d, "error": repr(e)}
    return save(wd, {**d, "state": "none", "error": d.get("error") or "no recording of the author found"})


def _pending(wd: Path, d: dict, q: float | None) -> dict:
    return save(wd, {**d, "state": "pending", "error": None, "clip": voice_id(Path(wd) / CLIP), "quality": q})


def _lookup(wd: Path, d: dict) -> dict:
    try:
        d = {**d, "candidates": rank(search(d["author"]), d["author"]), "index": 0, "source": "search", "retry": False}
    except Exception as e:   # no network, a 403: the next run tries the search again
        return save(wd, {**d, "state": "none", "error": repr(e), "retry": True})
    return _cut(wd, d)


def ensure(wd: Path, author: str | None, file: str) -> tuple[dict, bool]:
    """The book's voice state, looking one up if there is none. True means it changed now."""
    wd, clip = Path(wd), Path(wd) / CLIP
    d = load(wd)
    if d:
        if clip.exists() and voice_id(clip) != d.get("clip"):   # the owner put their own clip in: theirs wins
            return save(wd, {**d, "state": "pending", "source": "owner", "clip": voice_id(clip), "hash": None,
                             "error": None, "retry": False}), True
        if d["state"] == "none" and d.get("retry"):
            new = _lookup(wd, d)
            return new, new["state"] != d["state"]
        return d, False
    d = {"file": file, "author": author, "state": "none", "source": "search", "candidates": [], "index": 0,
         "hash": None, "error": None, "clip": None, "retry": False}
    if clip.exists():
        return save(wd, {**d, "state": "pending", "source": "owner", "clip": voice_id(clip)}), True
    if not author:
        return save(wd, {**d, "error": "the book names no author"}), True
    return _lookup(wd, d), True


def next_candidate(wd: Path) -> dict:
    """Try next. On the owner's own clip there is no list yet, so this is the first search."""
    d = load(wd)
    if not d or d["state"] != "pending":
        raise ValueError(f"no clip waiting for approval ({d and d['state']!r})")
    if d["source"] == "owner":
        return _lookup(wd, d) if d.get("author") else save(wd, {**d, "state": "none", "error": "the book names no author"})
    return _cut(wd, {**d, "index": d.pop("resume", None) or d["index"] + 1})


YOUTUBE = re.compile(r"https://(www\.|m\.)?(youtube\.com|youtu\.be)/\S+$")


def use_link(wd: Path, url: str) -> dict:
    """The owner pasted a video because the found one is wrong. It goes in at the current spot, so Try next
    still walks the rest of the search list. YouTube only: the page is on localhost, but any site can post to it."""
    d, url = load(wd), url.strip()
    if not d or d["state"] not in ("pending", "none") or not YOUTUBE.match(url):
        raise ValueError(f"can't use {url!r} for a voice in state {d and d['state']!r}")
    try:
        q = cut_clip(url, Path(wd) / CLIP)   # atomic: a dead link leaves the old clip in place
    except Exception as e:
        return save(wd, {**d, "error": f"couldn't use that link: {e!r}"})
    i = d["index"]
    mine = {"id": None, "url": url, "title": url, "channel": "your link", "duration": None}
    return save(wd, {**d, "state": "pending", "source": "search", "candidates": d["candidates"][:i] + [mine] + d["candidates"][i:],
                     "error": None, "clip": voice_id(Path(wd) / CLIP), "hash": None, "retry": False, "quality": q,
                     "resume": None})


def choose(wd: Path, choice: str) -> dict:
    """Only what the status page offers in that state: Approve a waiting clip, George for a waiting or failed one.
    A click from a stale page (already approved) changes nothing."""
    d, clip = load(wd), Path(wd) / CLIP
    if choice == "approve" and d and d["state"] == "pending" and clip.exists():
        return save(wd, {**d, "state": "approved", "hash": voice_id(clip)})
    if choice == "george" and d and d["state"] in ("pending", "none"):
        return save(wd, {**d, "state": "george"})
    raise ValueError(f"can't {choice!r} a voice in state {d and d['state']!r}")


def clone_wav(wd: Path) -> Path | None:
    d, clip = load(wd), Path(wd) / CLIP
    if d and d["state"] == "approved" and clip.exists() and voice_id(clip) == d["hash"]:
        return clip
    return None
