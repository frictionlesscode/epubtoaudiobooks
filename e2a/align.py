"""Narrated EPUB3 (read-along) from an audiobook + its EPUB, via Storyteller's stalign."""
import os
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

from lxml import etree

STALIGN = "@storyteller-platform/align@0.2.16"
TOLERANCE = 0.5   # seconds the EPUB's timeline may differ from the m4b's
SLICE = 5         # seconds between timeout checks
Popen = subprocess.Popen


class AlignError(Exception):
    """Why the read-along EPUB couldn't be made; the plain ebook is installed instead."""


def parse_clock(s: str) -> float:
    s = s.strip()
    if s.endswith("ms"):
        return float(s[:-2]) / 1000
    if s.endswith("s"):
        return float(s[:-1])
    total = 0.0
    for part in s.split(":"):
        total = total * 60 + float(part)
    return total


def epub_duration(epub: Path) -> float:
    with zipfile.ZipFile(epub) as z:
        opf = next(n for n in z.namelist() if n.endswith(".opf"))
        root = etree.fromstring(z.read(opf))
    for m in root.iter("{*}meta"):
        if m.get("property") == "media:duration" and not m.get("refines"):
            return parse_clock(m.text or "")
    raise AlignError("no media:duration in the narrated EPUB")


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)


def run(cmd: list[str], *, timeout: float, **kw) -> subprocess.CompletedProcess:
    """subprocess.run, but a timeout kills the whole tree: npx.cmd -> cmd -> node -> node, not just the shim."""
    p = Popen(cmd, stdin=subprocess.DEVNULL, **kw)
    deadline = last = time.monotonic()
    deadline += timeout
    while True:
        try:
            return subprocess.CompletedProcess(cmd, p.wait(timeout=SLICE))
        except subprocess.TimeoutExpired:
            now = time.monotonic()
            if now - last > 12 * SLICE:   # we were suspended (Pause froze us and node): that time doesn't count
                deadline += now - last - SLICE
            last = now
            if now >= deadline:
                _kill_tree(p.pid)
                p.wait()
                raise


def align(audio: Path | list[Path], epub: Path, out: Path, work: Path, language: str | None = None) -> str:
    """Write `out` aligned against `audio`, one file or a book's files in play order (same timeline by
    construction); return "N chapters, M sentences"."""
    if language and not language.lower().startswith("en"):
        raise AlignError(f"not English: {language}")   # QuartzNet is English-only
    npx = shutil.which("npx")
    if not npx:
        raise AlignError("npx not found (install Node)")
    d = Path(work).resolve() / "align"   # absolute: stalign runs with cwd=d
    if d.exists():
        try:
            shutil.rmtree(d)   # never reuse emissions from audio that may have changed
        except OSError as e:
            raise AlignError(f"can't clear {d}: {e}") from None
    (d / "audio").mkdir(parents=True)
    # fixed ASCII names: npx is a .cmd shim, and cmd.exe mangles & ' ^ in arguments
    files = [Path(a) for a in audio] if isinstance(audio, (list, tuple)) else [Path(audio)]
    book, narrated = d / "book.epub", d / "out.epub"
    for i, a in enumerate(files):   # numbered names: stalign plays the folder in name order
        dst = d / "audio" / (f"book{a.suffix.lower()}" if len(files) == 1 else f"book{i:04}{a.suffix.lower()}")
        try:
            os.link(a, dst)
        except OSError:
            shutil.copyfile(a, dst)
    shutil.copyfile(epub, book)
    seconds = sum(_duration(a) for a in files)
    cmd = [npx, "--yes", STALIGN, "--ctc", "--model", "quartznet15x5", "--device", "cpu", "--granularity", "sentence",
           "--autoupgrade", "--language", "en-US", "--no-progress", "--audiobook", str(d / "audio"),
           "--epub", str(book), "--emissions", str(d / "cache"), "--output", str(narrated)]
    with open(Path(work) / "align.log", "w", encoding="utf-8") as log:
        try:
            r = run(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT, timeout=900 + seconds / 4)
        except subprocess.TimeoutExpired:
            raise AlignError("stalign timed out") from None
    if r.returncode:
        raise AlignError(f"stalign exit {r.returncode}")
    if not narrated.exists():
        raise AlignError("no output")
    if abs((got := epub_duration(narrated)) - seconds) > TOLERANCE:
        raise AlignError(f"timeline off by {got - seconds:+.2f} s")
    with zipfile.ZipFile(narrated) as z:
        smils = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".smil")]
    sentences = sum(len(re.findall(r"<par\b", s)) for s in smils)
    os.replace(narrated, out)
    return f"{len(smils)} chapters, {sentences} sentences"
