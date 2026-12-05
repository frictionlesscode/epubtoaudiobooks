# Read-along EPUB for every new book

## Intent

The owner reads and listens in **Absorb** (Android, pre-release ≥ 1.12.1-300), which can play a narrated
EPUB3 (EPUB with Media Overlays) and highlight each sentence as it's spoken. They want every book `e2a`
renders to arrive in Audiobookshelf as a read-along book: the normal `.m4b` for ABS and other apps, plus a
narrated EPUB beside it in place of the plain ebook copy that `install()` puts there today.

PDFs get the same result: the owner gives `e2a` a PDF and ends up with a read-along EPUB built from it.

This is project 1 of 3. The other two are planned separately:
2. Aligning **existing** audiobooks, mostly real human narrators, with EPUBs the owner uploads. The owner
   uses AI or cloned voices only when no human recording exists, and never wants to replace one.
3. A library page that scans ABS, shows which books have read-along, queues them and asks for missing EPUBs.

Project 1 should build the alignment step so that project 2 can reuse it unchanged.

## What tests already proved (2026-11-15)

- **Absorb plays the EPUB's own audio** and ignores the `.m4b`/`.m4a` beside it (a 10 s beep added only
  to the `.m4a` was heard in ABS, not in Absorb). Absorb's chapter list comes from the EPUB's
  `media:duration` values. ABS keeps one progress position per item, so **the EPUB's audio timeline must
  match the `.m4b` exactly**.
- A narrated EPUB beside an audio file in one ABS item works: ABS shows Play and Read; Absorb plays it
  and the read-along stays in sync.
- **Storyteller's aligner** (`@storyteller-platform/align`, CLI `stalign`, MIT, v0.2.16) aligned 24 min of
  Moby-Dick audio against the plain IDPF EPUB. The settings were `--ctc --model quartznet15x5 --device cpu
  --granularity sentence`, at below-normal priority while the render queue ran.
  - Timing: 18 s one-time model download, then about 13 s for the speech model and 4.5 s to align.
    That's about **80× realtime**, so a 10 h book takes about 8 min.
  - It matched the 2 chapters that have audio, out of 138, and reported the rest "not found". It aligned
    107 and 65 sentences. Chapter 1 ended 0.26 s from the IDPF's hand-made timing.
  - The output embeds the audio file byte-for-byte, stored uncompressed, plus one SMIL per chapter.
    The owner found the highlighting in Absorb "exactly the same" as the professionally made original.
  - Avoid: the `mms` model on `--device dml` (integrated GPU) borrowed so much shared RAM that the process
    was killed for low memory.
  - It accepts `.m4b` (its ffmpeg layer lists `.mp4 .m4a .m4b`).
- **Full-length trial (2026-11-15), The Perfume of Silence (Kokoro, 4 h 04 min):**
  - Aligned in 4 min 13 s at below-normal priority with the queue running. Result: 16 chapters,
    5,564 sentences, and the timeline check passed. node peaked at 1.4 GB.
  - Each SMIL chapter starts 0.5–3 s before its m4b chapter mark, which is the 2 s gap plus the spoken
    title.
  - Two chapters started 170 s and 253 s late. The cause was not stalign: e2a's narration of this book
    covers only ~55% of the EPUB's text. The Calibre markup leaves questions (`<em>`) and many answers
    as loose text directly under `<body>`, and e2a's block walker skips them. stalign then had to
    place unspoken sentences.
  - That's a separate, pre-existing narration bug to fix on its own. Fixing it also fixes the lag.

- Absorb asked to download the book before playing after the EPUB was swapped; before the swap it had
  streamed. Its likely cause is Absorb's own caching, since the audio bytes didn't change. Downloading is
  acceptable.

## Goals

- Every book `e2a render` installs (Kokoro or cloned XTTS voice) gets a narrated EPUB beside its `.m4b`,
  aligned **against that `.m4b`**, so the two timelines are identical by construction.
- Sentence-level highlighting.
- PDF sources produce a narrated EPUB as well.
- The alignment step is a self-contained function, `align(audio, epub, out, work) -> report`. It knows
  nothing about how the audio was made, so project 2 can call it on a human-narrated `.m4b`.

## Non-goals

- Narration and cleanup don't change at all: same text, same chapters, same `.m4b`.
- No re-rendering or re-aligning of books already in the library (that's project 2).
- No word-level highlighting. Absorb already estimates the spoken word within each sentence clip. A
  `--granularity word` test on Moby (2,233 clips in chapter 1) left about 259 s of the chapter's 885 s
  between clips. We don't know whether Absorb would skip those gaps, so the owner chose to stay with
  sentences (2026-11-15).
- No changes to ABS or Absorb.

## Anti-goals (a failure even if it "works")

- A book that renders fine but **doesn't get installed** because alignment failed. Alignment is extra: on
  any failure, install the plain ebook exactly as today, print a warning, and carry on.
- An EPUB whose audio timeline drifts from the `.m4b` (different total duration or chapter starts).
- Interrupting or slowing the overnight queue noticeably, or memory spikes that kill a render.

## Approaches considered

- **A. Align after rendering, with stalign against the finished `.m4b`. Chosen by the owner.** One code
  path for AI books (this project) and human-narrated books (project 2). The timeline matches the `.m4b`
  by construction, and the test above showed the timing quality is as good as hand-made. The costs are
  Node and stalign as a runtime dependency (Node v24 is already installed for yt-dlp) and a few minutes
  of CPU per book.
- B. Write the SMIL directly from the render, since `e2a` knows exactly when each chunk starts. That needs
  no recognition model, but timings exist only per Kokoro/XTTS chunk (several sentences, up to 400/240
  characters), not per sentence. Getting sentence timings means rendering one sentence at a time, which
  changes the narration and invalidates every render cache. It also means mapping spoken text, after
  respellings and dropped refs, back to EPUB markup by hand. And it doesn't help project 2 at all.
- C. Use BookOrbit, a server with built-in read-along. Rejected: Docker-only, no Android app yet,
  unstable API.

## Design

### Where it runs

In `render()`, between building the `.m4b` and installing it. `install()` already builds the m4b in the
work dir (`<wd>/<name>.tmp.m4b`) before copying it into the library. The narrated EPUB is made from that
same file, then installed in place of the plain ebook copy (`ebook=` argument). The book still appears in
ABS only once: the m4b and EPUB both arrive through the existing `.part` + `os.replace` pattern.

One way to do it: split `install()` so the m4b is built first, `align()` runs on it, and the copy into
the library follows, with `ebook=` set to the narrated EPUB on success or the plain source on failure.
The builder picks the exact seam.

### `e2a/align.py`

- `align(audio: Path, epub: Path, out: Path, work: Path) -> AlignReport | None` runs:
  `npx --yes @storyteller-platform/align@0.2.16 --ctc --model quartznet15x5 --device cpu
  --granularity sentence --autoupgrade --language en-US --no-progress --audiobook <dir holding only the
  audio> --epub <epub> --emissions <work>/align-cache --output <out>`.
  - Pin the version. QuartzNet and CPU only: never `mms`, never `dml`.
  - `--autoupgrade` lifts EPUB2 sources to EPUB3.
  - `--audiobook` takes a directory, so copy or hard-link the m4b into its own folder under `work`.
- Process priority follows `power.set_priority`. On Windows the child process inherits the parent's
  priority class; check that this holds through `npx`'s cmd shim.
- Log stdout/stderr to `<wd>/align.log`.
- Return `None` on a non-zero exit, a missing output, or a failed sanity check (below). Otherwise return
  a small report: chapters aligned, sentences aligned, and the EPUB chapters reported "not found".
- **Sanity check, which enforces the timeline anti-goal.** The EPUB's total `media:duration` must equal the
  `.m4b`'s duration from ffprobe within 0.5 s. If stalign split or re-encoded the audio, the check catches
  it. The builder should also check, on the first real book, how far each SMIL chapter start sits from
  the `.m4b`'s chapter marks.
- **Language.** QuartzNet is English-only. If `meta.language` is set and isn't English, skip alignment
  (return `None` with a reason). Kokoro's `bm_george` books are all English, so this is a guard, not a
  feature.

### What gets aligned

- **EPUB source:** the source EPUB itself, the same file `install()` copies today. Front matter, notes and
  skipped chapters stay in the EPUB as readable text with no audio. stalign reports them "not found" and
  that's fine. The spoken opening ("Title, by Author") has no text match; it falls into the first clip or
  stays unaligned. Both are fine as long as the timeline check passes.
- **PDF source (my call):** write a plain EPUB3 from the PDF reader's own output, then align that. The PDF
  path is **not** changed to "PDF → EPUB → EPUB reader". The PDF reader's cleanup (furniture removal,
  hyphen joins, footnotes, chapter detection from bookmarks, contents or headings) is tuned and drives
  narration. Re-reading a generated EPUB through `structure.py`/`clean.py` would change what gets narrated.
  - New function `pdf_epub(book: Book, out: Path)`: one XHTML per `Chapter`. The title is `<h1>` and each
    `Segment` is a `<p>` (pause ≥ heading → `<h2>`). Include all chapters, read or not, so skipped
    chapters remain readable. Add the cover if there is one, and nav/TOC from the chapter titles.
  - Use `lxml` and `zipfile` (both available). Add no EPUB library.
  - The generated EPUB is narrated in the library **instead of** the PDF copy. The PDF stays in the work
    dir. *(My call. ABS shows one ebook per item; say if you want the PDF kept beside it.)*

### Install

- Name the narrated EPUB like today's ebook copy: `Title - Subtitle - Author.epub`. The existing
  stale-file sweep (`d.glob(f"*{suffix}")`) already removes an older plain copy on `--force`.
- On failure, install as today and print:
  `read-along: skipped (<reason>); installed the plain ebook. See <wd>/align.log`.
- Put one line in the render output either way, for example
  `read-along: 38/41 chapters, 6,214 sentences`. The queue's existing per-book log and email pick it up.
  Changing `status.html` is the builder's choice.

### Cost

- **Disk:** each AI book's audio is now stored twice, once in the `.m4b` and once inside the EPUB. That's
  about 30 MB per narrated hour. The library is 123 GB on a drive with 5.2 TB free, so this isn't a
  concern.
- **Time:** about 1–2% added to a Kokoro render and under 1% to an XTTS render.
- **Memory:** QuartzNet on CPU stayed flat in the test. The builder should watch memory on the first
  full-length book (5–10 h), which is longer than anything tested.

## Tests

- **Unit:**
  - `pdf_epub` writes a valid EPUB (container, OPF, nav, one XHTML per chapter, text escaped).
  - The duration sanity check rejects a mismatch.
  - On a failed alignment, `render`/`install` still installs the plain ebook (stub out `align`).
- **One slow/manual end-to-end:** run `align()` on a short real `e2a` m4b with its EPUB, check the
  report, the duration check, and that the output opens. Don't add stalign to the default test run.
- **First real book:** before switching it on for the whole queue, align one finished full-length book
  from the library (copied to the work dir, so the queue isn't touched). Check memory, time and the
  chapter-start drift, then have the owner try it in Absorb.

## Left to the builder

- The exact split of `install()`, and whether `align()` runs `npx` or a locally installed copy (same
  pinned version).
- Whether the m4b goes into the stalign audio folder by hard-link or copy.
- Any `status.html` line.
- Error text wording.
