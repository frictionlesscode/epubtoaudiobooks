"""The scanner: every audiobook folder in the library folders, whether it has a read-along EPUB, and the align jobs
that give it one. Alignment reads the audio and never writes it; only the folder's EPUB is replaced."""
import hashlib
import json
import os
import re
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

from e2a import power
from e2a.align import AlignError, align
from e2a.book import load_book

AUDIO = {".m4b", ".mp3", ".m4a", ".flac", ".opus", ".ogg", ".oga", ".aac", ".mp4", ".wma", ".wav", ".aiff", ".aif",
         ".webm", ".mka"}   # what Audiobookshelf plays: a human recording in any of them must be seen
MIN_FREE = 5 * 2**30
JOBS = "align"   # queue folder: one <id>.json per book waiting to be aligned
DISC = re.compile(r"^(disc|disk|cd|part)\s*\d+\b", re.I)
MAX_UPLOAD = 300 * 2**20


def _id(folder: Path) -> str:
    return hashlib.sha1(str(folder).encode("utf-8")).hexdigest()[:12]


def _natural(p: Path) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(p))]


def audio_files(folder: Path) -> list[Path]:
    """The book's files in play order: disc folders first to last, tracks by number."""
    return sorted((p for p in Path(folder).rglob("*") if p.is_file() and p.suffix.lower() in AUDIO),
                  key=lambda p: _natural(p.relative_to(folder)))


def _narrated(epub: Path) -> bool:
    try:
        with zipfile.ZipFile(epub) as z:
            return any(n.lower().endswith(".smil") for n in z.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def _meta(folder: Path) -> dict:
    try:
        m = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):
        return {}


def scan(libraries: list, root: Path) -> list[dict]:
    """One entry per audiobook folder: id, folder, label, title, author, state (done | ready | needs), queued, mb, ai."""
    out = []
    for lib in map(Path, libraries):
        for d, subdirs, files in os.walk(lib):
            d = Path(d)
            book = any(Path(f).suffix.lower() in AUDIO for f in files) or any(DISC.match(s) for s in subdirs)
            if d == lib or not book:
                continue
            subdirs.clear()   # "Disc 1" folders belong to this recording
            epubs = list(d.glob("*.epub"))
            meta = _meta(d)
            authors = meta.get("authors") or ([d.parent.name] if d.parent != lib else [])
            narrators = meta.get("narrators") or []
            out.append({
                "id": _id(d), "folder": d, "label": d.relative_to(lib).as_posix(),
                "title": meta.get("title") or d.name, "author": ", ".join(map(str, authors)),
                "state": "done" if any(map(_narrated, epubs)) else "ready" if epubs else "needs",
                "queued": (Path(root) / JOBS / f"{_id(d)}.json").exists(),
                "mb": sum(p.stat().st_size for p in audio_files(d)) / 2**20,
                "ai": next((str(n) for n in narrators if str(n).startswith("AI (")), ""),   # e2a's narrator label
            })
    return sorted(out, key=lambda b: (b["author"].lower(), b["title"].lower()))


def _job(root: Path, b: dict) -> None:
    jobs = Path(root) / JOBS
    jobs.mkdir(parents=True, exist_ok=True)
    (jobs / f"{b['id']}.json").write_text(json.dumps({"folder": str(b["folder"]), "label": b["label"]}),
                                          encoding="utf-8")


def queue_align(root: Path, libraries: list, ids: list[str] | None) -> int:
    """Queue these books (None: every book with a plain EPUB). Only ids the scan lists; returns how many."""
    books = [b for b in scan(libraries, root) if b["state"] == "ready" and not b["queued"]
             and (ids is None or b["id"] in ids)]
    for b in books:
        _job(root, b)
    return len(books)


def upload(root: Path, libraries: list, book_id: str, stream, length: int) -> tuple[int, str]:
    """An EPUB for a book that has none: saved into its folder, then queued for alignment. (HTTP status, message)."""
    b = next((b for b in scan(libraries, root) if b["id"] == book_id), None)
    if b is None:
        return 404, "No such book"
    if b["state"] != "needs":
        return 409, "That book already has an EPUB"
    if not 0 < length <= MAX_UPLOAD:
        return 413, f"An EPUB must be under {MAX_UPLOAD // 2**20} MB"
    dest = b["folder"] / f"{b['folder'].name}.epub"
    part = dest.with_name(dest.name + ".part")
    try:
        with open(part, "wb") as f:
            left = length
            while left:
                chunk = stream.read(min(left, 2**20))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        with zipfile.ZipFile(part) as z:
            if not any(n.endswith(".opf") for n in z.namelist()):
                raise zipfile.BadZipFile("no .opf")
    except (zipfile.BadZipFile, OSError):
        part.unlink(missing_ok=True)
        return 400, "That isn't an EPUB"
    os.replace(part, dest)
    _job(root, b)
    return 204, ""


def next_job(root: Path) -> Path | None:
    jobs = Path(root) / JOBS
    return min(jobs.glob("*.json"), key=lambda p: p.stat().st_mtime, default=None) if jobs.exists() else None


def run_job(root: Path, job: Path, log, night=power.NIGHT) -> None:
    """Align one queued book. The job is removed first: a crash mid-alignment never loops; click Align again.
    Needs about twice the audio free on both drives: the copy stalign reads, and the EPUB that embeds it."""
    try:
        j = json.loads(job.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        job.unlink(missing_ok=True)
        return
    job.unlink(missing_ok=True)
    folder, label = Path(j["folder"]), j["label"]
    log("picked up", label)
    power.keep_awake(True)
    power.set_priority(power.mode(datetime.now(), night))   # node inherits it: gentle by day, like a render
    wd = Path(root) / "work" / f"align-{_id(folder)}"
    try:
        epubs = sorted(folder.glob("*.epub"), key=lambda p: p.stat().st_size, reverse=True)
        audio = audio_files(folder)
        if not epubs or not audio:
            raise AlignError("no EPUB or no audio in the folder any more")
        need = 2 * sum(p.stat().st_size for p in audio) + MIN_FREE
        for drive in (Path(root), folder):
            if shutil.disk_usage(drive).free < need:
                raise AlignError(f"not enough free disk on {drive.anchor or drive} (needs {need // 2**30 + 1} GB)")
        try:
            language = load_book(epubs[0]).meta.language
        except Exception:
            language = None
        wd.mkdir(parents=True, exist_ok=True)
        summary = align(audio, epubs[0], wd / "readalong.epub", wd, language)
        orig = epubs[0].with_name(epubs[0].name + ".orig")
        if not orig.exists():   # the plain EPUB: to undo, or to align again
            shutil.copyfile(epubs[0], f"{orig}.part")
            os.replace(f"{orig}.part", orig)
        part = epubs[0].with_name(epubs[0].name + ".part")
        shutil.copyfile(wd / "readalong.epub", part)   # the library is often another drive
        os.replace(part, epubs[0])
        log("aligned", label, summary)
    except Exception as e:   # one book's alignment never stops the queue
        log("align failed", label, str(e))
    finally:
        shutil.rmtree(wd, ignore_errors=True)   # its copy of the audio is the size of the book
        power.keep_awake(False)
