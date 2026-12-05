"""Build the .m4b with ffmpeg and install it into the Audiobookshelf library."""
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from e2a.model import BookMeta

SAMPLE_RATE = 24000


@dataclass
class ChapterMark:
    start: float
    end: float
    title: str


def safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "-", name).rstrip(". ") or "Untitled"


def book_dir(library: Path, meta: BookMeta, folder_name: str | None = None) -> Path:
    return Path(library) / safe(meta.authors[0] if meta.authors else "Unknown") / safe(folder_name or meta.title)


def _esc(v: str) -> str:
    return re.sub(r"([=;#\\\n])", r"\\\1", v)


def _cover_ext(data: bytes) -> str:
    return ".png" if data.startswith(b"\x89PNG") else ".jpg"


def build_m4b(chapters: list[tuple[str, Path]], meta: BookMeta, cover: bytes | None, out: Path,
              narrator: str, gap: float = 2.0) -> list[ChapterMark]:
    marks, cursor = [], 0.0
    for i, (title, wav) in enumerate(chapters):
        end = cursor + sf.info(str(wav)).duration + (gap if i < len(chapters) - 1 else 0.0)
        marks.append(ChapterMark(cursor, end, title))
        cursor = end
    with tempfile.TemporaryDirectory(dir=Path(out).parent) as td:
        td = Path(td)
        silence = td / "gap.wav"
        sf.write(silence, np.zeros(int(SAMPLE_RATE * gap), np.float32), SAMPLE_RATE, subtype="PCM_16")
        entries = []
        for i, (_, wav) in enumerate(chapters):
            entries.append(Path(wav).resolve())
            if i < len(chapters) - 1:
                entries.append(silence.resolve())
        quote = lambda p: "'" + p.as_posix().replace("'", "'\\''") + "'"
        (td / "list.txt").write_text("".join(f"file {quote(p)}\n" for p in entries), encoding="utf-8")
        tags = {"title": meta.title, "album": meta.title, "artist": ", ".join(meta.authors),
                "album_artist": ", ".join(meta.authors), "composer": narrator, "date": meta.year,
                "genre": ", ".join(meta.genres), "comment": meta.description, "description": meta.description}
        lines = [";FFMETADATA1"] + [f"{k}={_esc(v)}" for k, v in tags.items() if v]
        for m in marks:
            lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(m.start * 1000)}", f"END={round(m.end * 1000)}",
                      f"title={_esc(m.title)}"]
        (td / "meta.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(td / "list.txt"),
               "-i", str(td / "meta.txt")]
        maps = ["-map", "0:a", "-map_metadata", "1", "-map_chapters", "1"]
        if cover:
            cover_path = td / f"cover{_cover_ext(cover)}"
            cover_path.write_bytes(cover)
            cmd += ["-i", str(cover_path)]
            maps += ["-map", "2", "-c:v", "copy", "-disposition:v", "attached_pic"]
        cmd += maps + ["-af", "loudnorm=I=-18:TP=-1.5:LRA=11", "-ar", str(SAMPLE_RATE), "-c:a", "aac", "-b:a", "64k",
                       "-ac", "1", "-movflags", "+faststart", "-f", "mp4", str(out)]
        subprocess.run(cmd, check=True, capture_output=True)
    return marks


def metadata_json(meta: BookMeta, marks: list[ChapterMark], narrator: str) -> dict:
    return {
        "tags": [],
        "chapters": [{"start": m.start, "end": m.end, "title": m.title, "id": i} for i, m in enumerate(marks)],
        "title": meta.title, "subtitle": meta.subtitle, "authors": meta.authors, "narrators": [narrator],
        "series": [], "genres": meta.genres, "publishedYear": meta.year, "publishedDate": None,
        "publisher": meta.publisher, "description": meta.description, "isbn": meta.isbn, "asin": None,
        "language": meta.language, "explicit": False, "abridged": False,
    }


def install(library: Path, meta: BookMeta, chapters: list[tuple[str, Path]], cover: bytes | None,
            narrator: str, force: bool = False, build_dir: Path | None = None, folder_name: str | None = None,
            ebook: Path | None = None, read_along: Callable[[Path], Path | None] | None = None) -> Path:
    """Build the m4b outside the library (ABS watches it), then move the finished file in.

    read_along gets the built m4b and may return a narrated EPUB to install in place of `ebook` (it's moved)."""
    d = book_dir(library, meta, folder_name)
    if d.exists() and any(d.iterdir()) and not force:
        raise FileExistsError(f"{d} already exists; pass --force to replace it")
    name = d.name
    build_dir = Path(build_dir or tempfile.gettempdir())
    build_dir.mkdir(parents=True, exist_ok=True)
    tmp = build_dir / f"{name}.tmp.m4b"
    try:
        marks = build_m4b(chapters, meta, cover, tmp, narrator)
        narrated = read_along(tmp) if read_along else None
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    d.mkdir(parents=True, exist_ok=True)
    # metadata.json first: a reboot mid-copy must leave a folder the queue knows is ours, not a "real narrator"
    (d / "metadata.json").write_text(json.dumps(metadata_json(meta, marks, narrator), indent=2, ensure_ascii=False),
                                     encoding="utf-8")
    if cover:
        (d / f"cover{_cover_ext(cover)}").write_bytes(cover)
    final, part = d / f"{name}.m4b", d / f"{name}.m4b.part"
    shutil.copyfile(tmp, part)   # the library is often another drive; never leave a half m4b where ABS looks
    os.replace(part, final)
    tmp.unlink()
    if src := narrated or ebook:
        for stale in [*d.glob("*.epub"), *d.glob("*.epub.orig"), *d.glob("*.pdf")]:   # one ebook per item, even if the type changed
            stale.unlink()
        name = " - ".join(p for p in (meta.title, meta.subtitle, ", ".join(meta.authors[:2])) if p)
        dest = d / f"{safe(name)}{src.suffix.lower()}"   # Title - Subtitle - Author, not the download name
        shutil.copyfile(src, f"{dest}.part")
        os.replace(f"{dest}.part", dest)
        if narrated:
            narrated.unlink()
    return final
