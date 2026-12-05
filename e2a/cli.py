"""prepare: build a review folder.  render: narrate and install into Audiobookshelf."""
import argparse
import gc
import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import soundfile as sf

from e2a import power, settings
from e2a.align import align
from e2a.assemble import book_dir, install, metadata_json
from e2a.book import load_book
from e2a.epub import find_cover, isbn_from_filename
from e2a.epubout import write_epub
from e2a.model import BookMeta, Chapter, Segment
from e2a.plan import PlanError, apply_plan, format_plan, merge_plan, parse_plan, plan_from_chapters, plan_problems
from e2a.pronounce import WORD, fold, load_lexicon_words, load_respellings, spoken_form, unusual_words
from e2a.structure import TITLE_PAUSE
from e2a.terms import book_signals, resolve
from e2a.tts import SAMPLE_RATE, VOICE_NAME, Narrator, ensure_model, render_chapter, render_segments
from e2a.voice import clone_wav
from e2a.xtts import CloneNarrator, ensure_xtts

NARRATOR = f"AI (Kokoro {VOICE_NAME})"
SHARED = [Path(__file__).resolve().parent.parent / "pronunciations" / f for f in ("tibetan.txt", "sanskrit.txt", "shared.txt")]
FROM_EPUB = "(from epub)"
MODELS = Path(__file__).resolve().parent.parent / "models"   # absolute: the scheduled task runs from System32
QUEUE_ROOT = Path.home() / "Audiobooks"
INSTALLED = "installed.txt"  # in the work folder: the library folder of the last install
REALTIME = 4.0  # measured render speed on this PC (Kokoro)
CLONE_REALTIME = 0.7  # XTTS on this CPU, measured 2026-11-09
WPM = 150
PRON_HEADER = ("# Pronunciation fixes for this book (override pronunciations/shared.txt).\n"
               "# One per line:  word = respelling\n")


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "book"


def work_dir(work: Path, src: Path, title: str) -> Path:
    """One work folder per source file name, so the book finds its plan and cache from inbox, done or anywhere.
    A folder keyed the old way (by full path) is renamed to the new key, keeping its plan and render cache."""
    tag = lambda key: hashlib.sha1(key.lower().encode("utf-8")).hexdigest()[:6]
    new = work / f"{slug(title)[:60]}-{tag(src.name)}"
    legacy = work / f"{slug(title)[:60]}-{tag(str(src.resolve()))}"
    if legacy.exists() and not new.exists():
        legacy.rename(new)   # keyed by name from now on, so moving the file (into the inbox) keeps plan and cache
    return new


def opening_chapter(meta: BookMeta) -> Chapter:
    name = f"{meta.title}: {meta.subtitle}" if meta.subtitle else meta.title
    by = f", by {', '.join(meta.authors)}" if meta.authors else ""
    return Chapter("opening", "Opening", True, None, [Segment(f"{name}{by}. Narrated by an AI voice.", TITLE_PAUSE)], [])


def narrator_for(wd: Path, models: Path, meta: BookMeta, speed: float, threads: int):
    """(narrator, metadata narrator label, render speed): the approved cloned voice, else George."""
    wav = clone_wav(wd)
    if wav:
        author = meta.authors[0] if meta.authors else "the author"
        return CloneNarrator(ensure_xtts(models), wav, speed, threads), f"AI (XTTS clone of {author})", CLONE_REALTIME
    print("Voice: George (no approved voice for this book)", flush=True)
    return Narrator(ensure_model(models), speed=speed, threads=threads), NARRATOR, REALTIME


def _words(chs: list[Chapter]) -> int:
    return sum(len(s.text.split()) for c in chs for s in c.segments)


def _speak(chs: list[Chapter], book: dict, shared: dict, english) -> tuple[list[Chapter], list[tuple]]:
    """Resolve Tibetan/Sanskrit terms in every segment; changes are (original, spoken, source, segment text)."""
    seen = book_signals([s.text for c in chs for s in c.segments], english)
    out, changes = [], []
    for c in chs:
        segs = []
        for s in c.segments:
            text, ch = resolve(s.text, book, shared, english, seen)
            segs.append(Segment(text, s.pause))
            changes += [(o, spoken, src, s.text) for o, spoken, src in ch]
        out.append(replace(c, segments=segs))
    return out, changes


def _sentence(text: str, word: str) -> str:
    key = fold(word)
    s = next((s for s in re.split(r"(?<=[.!?])\s+", text) if key in fold(s)), text)
    return " ".join(s.split()[:25])


def _word_rows(changes: list[tuple], texts: list[str], english) -> list[tuple[str, int, str, str, str]]:
    """words.txt rows (word, count, spoken-as, source, sentence): every changed word, reader first, then up to
    40 unusual words that were left unchanged."""
    rows: dict[str, list] = {}
    for o, spoken, src, ctx in changes:
        k = " ".join(WORD.findall(fold(o)))
        if k in rows:
            rows[k][1] += 1
        else:
            rows[k] = [k, 1, spoken, src, _sentence(ctx, o)]
    order = {"reader": 0, "wylie": 1, "sanskrit": 2, "list": 3, "book": 4}
    changed = sorted(rows.values(), key=lambda r: (order[r[3]], -r[1]))
    known = english | {w for k in rows for w in k.split()}
    return [tuple(r) for r in changed] + [(w, n, w, "unchanged", sent) for w, n, sent in unusual_words(texts, known)]


def _cover_readable(data: bytes) -> bool:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-frames:v", "1", "-f", "null", "-"],
                       input=data, capture_output=True)
    return r.returncode == 0 and not r.stderr.strip()


def _missing(plan) -> list[str]:
    out = []
    if not plan.isbn:
        out.append('MISSING: ISBN, add it on the "isbn =" line in plan.txt (or leave it blank)')
    if not plan.cover:
        out.append('MISSING: cover, put an image path on the "cover =" line in plan.txt (or leave it blank)')
    return out


def prepare(epub: Path, wd: Path, models: Path, clock=datetime.now, night=power.NIGHT) -> int:
    model_dir = ensure_model(models)
    english = load_lexicon_words(model_dir)
    bk = load_book(epub, english)
    chs, unlisted = bk.chapters, bk.unlisted
    fresh = plan_from_chapters(chs)
    fresh.isbn = bk.meta.isbn or isbn_from_filename(epub.name)
    _, source = find_cover(bk.cover, bk.meta, epub)
    fresh.cover = FROM_EPUB if source == "epub" else str(epub.parent / source[len("folder: "):]) if source != "missing" else None
    plan_path = wd / "plan.txt"
    try:
        plan = merge_plan(fresh, parse_plan(plan_path.read_text(encoding="utf-8"))) if plan_path.exists() else fresh
    except PlanError as e:
        print(f"{plan_path}: {e}", file=sys.stderr)
        return 1
    wd.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(format_plan(plan, bk.meta.title), encoding="utf-8")
    book_pron = wd / "pronunciations.txt"
    if not book_pron.exists():
        book_pron.write_text(PRON_HEADER, encoding="utf-8")
    book, shared = load_respellings([book_pron]), load_respellings(SHARED)
    body, chants = spoken_form(apply_plan(chs, plan), english)
    read, changes = _speak(body, book, shared, english)

    text_dir = wd / "text"
    text_dir.mkdir(exist_ok=True)
    for old in text_dir.glob("*.txt"):
        old.unlink()
    for n, c in enumerate(read, 1):
        (text_dir / f"{n:02d}-{slug(c.title)[:60]}.txt").write_text("\n".join(s.text for s in c.segments if s.text) + "\n",
                                                                    encoding="utf-8")
    meta = replace(bk.meta, isbn=plan.isbn)
    m = power.mode(clock(), night)
    power.set_priority(m)
    narrator, label, realtime = narrator_for(wd, models, meta, plan.speed, power.THREADS[m])
    (wd / "metadata.json").write_text(json.dumps(metadata_json(meta, [], label), indent=2, ensure_ascii=False),
                                      encoding="utf-8")

    rows = _word_rows(changes, [s.text for c in body for s in c.segments], english)
    (wd / "words.txt").write_text("".join(f"{w}  {n}  {sp}  {src}  {s}\n" for w, n, sp, src, s in rows),
                                  encoding="utf-8")
    clips = wd / "clips"
    clips.mkdir(exist_ok=True)
    for old in clips.glob("*.wav"):
        old.unlink()
    seen = book_signals([s.text for c in body for s in c.segments], english)
    rest = sorted((r for r in rows if r[3] not in ("reader", "unchanged")), key=lambda r: -r[1])[:40]
    for w, _, _, _, sentence in [r for r in rows if r[3] in ("reader", "unchanged")] + rest:
        spoken = resolve(sentence, book, shared, english, seen)[0]
        name = re.sub(r"\W+", "-", w).strip("-") or "word"
        sf.write(clips / f"{name}.wav", render_segments(narrator, [Segment(spoken, 0.3)]), SAMPLE_RATE)
    first = next((c for c in read if _words([c]) > 500), read[0] if read else None)
    if first:
        sample = " ".join(" ".join(s.text for s in first.segments[1:]).split()[:150])
        sf.write(wd / "sample.wav", render_segments(narrator, [Segment(sample, 0.3)]), SAMPLE_RATE)

    total = _words(read)
    hours = total / WPM / 60
    lost = sum(n for _, n in unlisted)
    warn = ([f"WARNING: {lost:,} words are in files the table of contents doesn't reach and will NOT be read "
             "(see the list below)"] if lost > 0.05 * max(total, 1) else [])
    lines = _missing(plan) + warn + [
        f"Book: {bk.meta.title}" + (f": {bk.meta.subtitle}" if bk.meta.subtitle else ""),
        f"Author: {', '.join(bk.meta.authors) or 'unknown'}   ISBN: {plan.isbn or '-'}   Cover: {plan.cover or '-'}",
        *bk.notes,
        f"Chant lines dropped: {sum(chants.values())} (in {len(chants)} chapters)",
        f"Chapters to read: {len(read)}   Words: {total:,}   Audio: ~{hours:.1f} h   Render time: ~{hours / realtime:.1f} h",
        "", "Skipped chapters:"] + [f"  {c.title}  ({c.reason})" for c in chs if not c.read] + [
        "", "Not in the table of contents (never narrated):"] + [f"  {u}  ({n:,} words)" for u, n in unlisted] + [
        "", "Pictures/tables left out:"] + [f"  {c.title}: {o}" for c in chs for o in c.omitted] + [
        "", "Pronunciation: " + ", ".join(f"{sum(r[3] == k for r in rows)} {label}" for k, label in [
            ("list", "from lists"), ("book", "from this book's list"), ("wylie", "Wylie"), ("sanskrit", "Sanskrit"),
            ("reader", "reader (check these clips first)"), ("unchanged", "unchanged")]),
        "See words.txt and listen in clips/. Bring any that sound wrong to Claude to add to the shared lists."]
    (wd / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines[len(_missing(plan)):]))
    print(f"\nReview folder: {wd}")
    for m in _missing(plan):
        print(m)
    return 0


def render(epub: Path, wd: Path, models: Path, library: Path, force: bool, folder_name: str | None = None,
           clock=datetime.now, night=power.NIGHT) -> int:
    plan_path = wd / "plan.txt"
    if not plan_path.exists():
        print(f"{plan_path} not found; run prepare first", file=sys.stderr)
        return 1
    try:
        plan = parse_plan(plan_path.read_text(encoding="utf-8"))
    except PlanError as e:
        print(f"plan.txt: {e}", file=sys.stderr)
        return 1
    model_dir = ensure_model(models)
    english = load_lexicon_words(model_dir)
    bk = load_book(epub, english)
    meta = replace(bk.meta, isbn=plan.isbn)
    chs = bk.chapters
    problems = plan_problems(chs, plan)
    if problems:
        print("plan.txt doesn't match the book (fix it, or delete it and run prepare again):", file=sys.stderr)
        for p in problems:
            print(f"  {p}", file=sys.stderr)
        return 1
    body = spoken_form(apply_plan(chs, plan), english)[0]
    if not body:
        print("nothing to read: no chapter is marked 'read' in plan.txt", file=sys.stderr)
        return 1
    target = book_dir(library, meta, folder_name)
    if target.exists() and any(target.iterdir()) and not force:
        print(f"{target} already exists (another edition?). Pass --force to replace it, or "
              f'--folder-name "{meta.title} (Translator)" to keep both', file=sys.stderr)
        return 1
    if plan.cover == FROM_EPUB:
        cover = bk.cover
    elif plan.cover:
        if not Path(plan.cover).exists():
            print(f"cover file not found: {plan.cover}", file=sys.stderr)
            return 1
        cover = Path(plan.cover).read_bytes()
    else:
        cover = None
    if cover and not _cover_readable(cover):
        print("warning: cover could not be read as an image; continuing without a cover", file=sys.stderr)
        cover = None

    book, shared = load_respellings([wd / "pronunciations.txt"]), load_respellings(SHARED)
    chapters, _ = _speak([opening_chapter(meta)] + body, book, shared, english)
    m = power.mode(clock(), night)
    power.set_priority(m)
    narrator, label, realtime = narrator_for(wd, models, meta, plan.speed, power.THREADS[m])

    def tick() -> None:   # between chunks: back to full threads within a chunk of 22:00, even mid-chapter
        nonlocal m
        if (now := power.mode(clock(), night)) != m:
            m = now
            power.set_priority(m)
            narrator.set_threads(power.THREADS[m])

    total, done, t0 = _words(chapters), 0, time.time()
    wavs = []
    for n, c in enumerate(chapters, 1):
        eta = (time.time() - t0) / done * (total - done) if done else total / WPM * 60 / realtime
        print(f"Chapter {n}/{len(chapters)}: {c.title} (ETA {int(eta // 3600)}:{int(eta % 3600 // 60):02d})", flush=True)
        wavs.append((c.title, render_chapter(narrator, c.segments, wd / "cache", tick)))
        done += _words([c])
    def read_along(m4b: Path) -> Path | None:
        """A narrated EPUB aligned to this m4b; on any failure the plain ebook goes in as before."""
        print("Aligning read-along EPUB ...", flush=True)
        try:
            src = epub if epub.suffix.lower() == ".epub" else write_epub(bk, wd / "readalong-src.epub")
            print(f"read-along: {align(m4b, src, wd / 'readalong.epub', wd, meta.language)}", flush=True)
            return wd / "readalong.epub"
        except Exception as e:   # deliberate: alignment must never cost the install
            print(f"read-along: skipped ({e}); installed the plain ebook. See {wd / 'align.log'}", file=sys.stderr)
            return None

    narrator = None   # free the voice model (GBs for XTTS) before stalign's node needs ~1.4 GB
    gc.collect()
    print("Building audiobook ...", flush=True)
    try:
        out = install(library, meta, wavs, cover, label, force=force, build_dir=wd, folder_name=folder_name,
                      ebook=epub, read_along=read_along)
    except subprocess.CalledProcessError as e:
        print(f"ffmpeg failed building the audiobook; narration is cached, so rerun render after fixing:\n"
              f"{(e.stderr or b'').decode(errors='replace')[-2000:]}", file=sys.stderr)
        return 1
    (wd / INSTALLED).write_text(f"{out.parent}\n", encoding="utf-8")
    print(f"Done: {out}")
    return 0


def _hours(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", s)
    if not m or not all(0 <= int(h) <= 23 for h in m.groups()):
        raise argparse.ArgumentTypeError("use START-END hours, e.g. 22-5")
    return int(m.group(1)), int(m.group(2))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:   # None under pythonw (the scheduled queue task)
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="e2a", description="EPUB/PDF to Audiobookshelf audiobook")
    ap.add_argument("command", choices=["prepare", "render", "queue", "serve"])
    ap.add_argument("epub", type=Path, nargs="?", help="the EPUB or PDF (prepare, render)")
    ap.add_argument("--work", type=Path, default=Path("work"))
    ap.add_argument("--models", type=Path, default=MODELS)
    ap.add_argument("--library", type=Path, help="default: the first library folder in Settings")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--folder-name", help="library folder/file name, to keep two editions with the same title")
    ap.add_argument("--root", type=Path, default=QUEUE_ROOT, help="queue folder (inbox, done, skipped, failed, work)")
    ap.add_argument("--night", type=_hours, help="full-speed hours, e.g. 22-5; default: Settings")
    ap.add_argument("--port", type=int, default=8765, help="serve: status page port")
    a = ap.parse_args(argv)
    if a.command == "serve":
        from e2a.queue import serve
        return serve(a.root, a.port, [a.library] if a.library else None)
    if a.command == "queue":
        from e2a.queue import run_queue   # the queue drives prepare and render from this module
        return run_queue(a.root, a.library, a.models, night=a.night)
    s = settings.load(a.root)
    a.library, a.night = a.library or Path(s["libraries"][0]), a.night or tuple(s["night"])
    if a.epub is None:
        ap.error(f"{a.command} needs the EPUB or PDF file")
    wd = work_dir(a.work, a.epub, load_book(a.epub).meta.title)
    if a.command == "prepare":
        return prepare(a.epub, wd, a.models, night=a.night)
    return render(a.epub, wd, a.models, a.library, a.force, a.folder_name, night=a.night)
