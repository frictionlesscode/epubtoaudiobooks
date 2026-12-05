# Read-along EPUB Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every book `e2a render` installs gets a narrated EPUB3 (sentence-level Media Overlays) beside its
`.m4b`, aligned against that `.m4b` by Storyteller's `stalign`. PDF sources get one too.

**Architecture:** A new `e2a/align.py` wraps `stalign` (via `npx`) and checks its output's timeline
against the m4b. A new `e2a/epubout.py` writes a plain EPUB3 from a PDF `Book`. `install()` takes an
optional `read_along` callback that runs on the built m4b before anything enters the library. `render()`
supplies the callback and falls back to the plain ebook on any failure.

**Tech Stack:** Python 3.12, lxml, zipfile, ffprobe, Node `npx` + `@storyteller-platform/align@0.2.16`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-15-read-along-epub-design.md`

## Global Constraints

- **The render queue is running from `the repo folder` (branch `feat/voice-clone`). Don't edit, check out or commit in that tree.** Do all work in the worktree from Task 0.
- stalign is pinned: `@storyteller-platform/align@0.2.16`, with `--ctc --model quartznet15x5 --device cpu --granularity sentence`. Never `mms`, never `dml`.
- Alignment is extra: any failure installs the plain ebook exactly as today and the render still returns 0.
- Timeline check: the EPUB's total `media:duration` must equal the m4b's ffprobe duration within **0.5 s**.
- Narration, chapters and the `.m4b` don't change.
- Add no new Python dependency. Add no EPUB library.
- stalign's child process inherits `power.set_priority`'s class (Windows passes BELOW_NORMAL on to children). Don't set any priority code of your own.

## Review Focus

1. **A hang or a Node problem in an unattended queue** (npx missing from PATH, or a network stall on the
   first `npx` download). Expected: a timeout or `AlignError`, then the plain ebook, and the queue moves
   on. Tests are in Task 1.
2. **Titles with `&`, `'`, spaces or non-ASCII.** `npx` on Windows is a `.cmd` shim run through cmd.exe,
   so special characters in arguments can break it. Expected: stalign only ever sees fixed ASCII names
   under the work dir. Test in Task 1.
3. **`--force` re-render of a book that already has an ebook copy** (`.pdf` from an older render, or an
   older `.epub`). Expected: exactly one ebook left in the folder. Test in Task 3.
4. **`media:duration` formats** (`00:23:56.44`, `0:23:23.500`, `23:56.44`, `1436.44s`). Expected: all
   parse. Test in Task 1.
5. **A re-render after the audio changed.** Expected: no stale emissions cache is reused. The align dir is
   wiped before every run. Test in Task 1.

---

### Task 0: Worktree

- [ ] **Step 1:** From `the repo folder`, run
  `git worktree add ..\epubtoaudiobooks-readalong -b feat/read-along feat/voice-clone`.
- [ ] **Step 2:** Copy the spec and this plan into the worktree, then commit them there:
  `git add docs/superpowers && git commit -m "docs: read-along EPUB spec and plan"`.
- [ ] **Step 3:** In the worktree, run `python -c "import e2a; print(e2a.__file__)"`. Expected: a path
  inside `epubtoaudiobooks-readalong`. (The editable install points at the queue's tree, so always run
  `python -m pytest` from the worktree root, never bare `pytest`.)
- [ ] **Step 4:** `python -m pytest -q`. Expected: all pass. This is the baseline.

### Task 1: `e2a/align.py`

**Files:** Create `e2a/align.py`, `tests/test_align.py`. Modify `pyproject.toml` (marker).

**Interfaces:**
- Produces:
  - `class AlignError(Exception)`, whose message is the human-readable reason.
  - `align(audio: Path, epub: Path, out: Path, work: Path, language: str | None = None) -> str`.
    Writes the narrated EPUB to `out` and returns a summary such as `"2 chapters, 172 sentences"`.
    Raises `AlignError` on any failure.
  - `epub_duration(epub: Path) -> float`: the OPF's total `media:duration`, the one with no `refines`.
  - `parse_clock(s: str) -> float`.
- Module-level `run = subprocess.run`, so tests can patch it.

Behaviour, in order:
1. If `language` is set and doesn't start with `en` (case-insensitive), raise `AlignError("not English: <lang>")`.
2. If `shutil.which("npx")` is None, raise `AlignError("npx not found (install Node)")`.
3. Wipe and recreate `work/align/`. Hard-link `audio` to `work/align/audio/book.m4b`, falling back to a
   copy if the link fails, and copy `epub` to `work/align/book.epub`.
4. Run `[npx, "--yes", "@storyteller-platform/align@0.2.16", "--ctc", "--model", "quartznet15x5",
   "--device", "cpu", "--granularity", "sentence", "--autoupgrade", "--language", "en-US",
   "--no-progress", "--audiobook", <work/align/audio>, "--epub", <work/align/book.epub>,
   "--emissions", <work/align/cache>, "--output", <work/align/out.epub>]`, with `cwd=work/align`,
   stdout+stderr to `work/align.log`, and `timeout = 900 + duration / 4`.
   - Non-zero exit → `AlignError("stalign exit <n>")`.
   - `TimeoutExpired` → `AlignError("stalign timed out")`.
   - Missing output → `AlignError("no output")`.
5. Compare `epub_duration(out.epub)` with ffprobe's `format=duration` of `audio`. If the difference is
   over 0.5 s, raise `AlignError("timeline off by <x> s")`.
6. Count the `.smil` files and the `<par` elements in them for the summary, then `os.replace` to `out`.
   Leave `work/align/` in place for debugging; the next run wipes it.

- [ ] **Step 1: Write failing tests** in `tests/test_align.py`. Use a `fake_run(writes: bytes | None, code=0)` helper that patches `align.run`. When it runs, it records `args`, checks that `--output` is set, and writes a small EPUB zip (OPF with `media:duration`, two `.smil` with 3 and 2 `<par>`). Patch `align._duration` (the ffprobe helper) to return a fixed value. Tests:
  - `test_parse_clock`: `parse_clock("00:23:56.44") == 1436.44`, `parse_clock("0:23:23.500") == 1403.5`, `parse_clock("23:56.44") == 1436.44`, `parse_clock("1436.44s") == 1436.44`.
  - `test_epub_duration_ignores_refined`: OPF has a refined `0:14:20.500` and a total `0:23:23.500` → `1403.5`.
  - `test_align_success`: returns `"2 chapters, 5 sentences"` and `out` exists.
  - `test_align_rejects_timeline_drift`: EPUB total 1436.44, m4b 1437.5 → `AlignError` matching `"timeline off"`, and `out` doesn't exist.
  - `test_align_non_english`: `language="fr"` → `AlignError`, `run` never called. `language="en-GB"` and `None` both run.
  - `test_align_no_npx`: patch `shutil.which` → None → `AlignError("npx not found ...")`.
  - `test_align_exit_code` and `test_align_timeout`: the fake raises `subprocess.TimeoutExpired` → `AlignError`.
  - `test_align_args_are_plain` (Review Focus 2): with `audio`/`epub` in a dir named `"Tom & Jerry's — Book"`, every recorded path argument lives under `work/align` and matches `[A-Za-z0-9_:\\/.-]` once `work` is removed from the front. Use `work=tmp_path/"w"`.
  - `test_align_wipes_old_cache` (Review Focus 5): pre-create `work/align/cache/stale.bin`; after `align`, it's gone.
- [ ] **Step 2:** Run `python -m pytest tests/test_align.py -q`. Expected: FAIL (`No module named 'e2a.align'`).
- [ ] **Step 3: Implement** `e2a/align.py` per the behaviour above. `_duration(path) -> float` runs `ffprobe -v error -show_entries format=duration -of csv=p=0`.
- [ ] **Step 4:** Run `python -m pytest tests/test_align.py -q`. Expected: PASS.
- [ ] **Step 5: Real end-to-end test.**
  - Copy the scratchpad fixtures to `D:\Books\stalign-fixture\`:
    - `audio.m4a` from `<scratchpad>\stalign-test\audio\moby-dick.m4a`
    - `moby-dick.epub` from `...\stalign-test\text\moby-dick.epub`
  - Add `test_align_real_moby`, marked `@pytest.mark.stalign`, which skips if the fixture is missing. It
    asserts the summary starts with `"2 chapters"`, has at least 150 sentences, and that `out` opens with
    `zipfile`.
  - In `pyproject.toml`, add the marker `stalign: runs the real aligner (~1 min)` and change `addopts`
    to `-m "not slow and not stalign"`.
- [ ] **Step 6:** Run `python -m pytest -m stalign -q`. Expected: PASS in about a minute. It runs at
  normal priority, so the queue may slow briefly; that's acceptable for one run. Then run
  `python -m pytest -q`. Expected: all pass, with stalign deselected.
- [ ] **Step 7:** `git add e2a/align.py tests/test_align.py pyproject.toml && git commit -m "feat: align a narrated EPUB to the m4b with stalign"`

### Task 2: `e2a/epubout.py`, a plain EPUB3 from a PDF Book

**Files:** Create `e2a/epubout.py`, `tests/test_epubout.py`.

**Interfaces:**
- Consumes: `Book`, `Chapter`, `Segment` from `e2a.model`; `HEADING` from `e2a.clean`.
- Produces: `write_epub(book: Book, out: Path) -> Path`.

Layout:
- `mimetype` first, stored uncompressed.
- `META-INF/container.xml`.
- `OEBPS/content.opf`: EPUB 3.0, with `dc:title`, `dc:creator` per author, `dc:language` (meta.language
  or `en`), `dc:identifier` `urn:uuid:` + uuid5 of the title and authors, and `dcterms:modified`.
- `OEBPS/nav.xhtml`, with one entry per chapter.
- `OEBPS/c001.xhtml` and so on, one per `Chapter`, read or not, in order.
- `OEBPS/cover.jpg` or `.png` if `book.cover` is set, with manifest `properties="cover-image"`.

Chapter body:
- `<h1>` is `chapter.title`.
- Then each segment after the first (the first is the spoken title) with non-empty text becomes
  `<h2>` if `pause >= HEADING`, otherwise `<p>`.
- Build with lxml so text is escaped.

- [ ] **Step 1: Write failing tests:**
  - `test_write_epub_roundtrips`:
    - Build a `Book` with 2 chapters. Chapter 2 is `read=False` and contains the segment `"A & B <c>"`.
    - `write_epub` it, then `load_book(out)`.
    - Assert the titles are `[ch1.title, ch2.title]`, `"A & B <c>"` appears in the reloaded chapter 2
      segments, and `meta.title`/`authors` match.
  - `test_write_epub_mimetype_first`: `zipfile.ZipFile(out).infolist()[0]` is `mimetype` with `compress_type == ZIP_STORED`.
  - `test_write_epub_cover`: with `cover=jpeg bytes`, the OPF has `properties="cover-image"`, and the round-tripped `Book.cover` is the same bytes.
  - `test_write_epub_from_real_pdf_book`: `load_book(make_pdf(tmp_path))` → `write_epub` → `load_book` gives the same number of chapters.
- [ ] **Step 2:** Run `python -m pytest tests/test_epubout.py -q`. Expected: FAIL (no module).
- [ ] **Step 3:** Implement `write_epub`.
- [ ] **Step 4:** Run `python -m pytest tests/test_epubout.py -q`. Expected: PASS.
- [ ] **Step 5:** `git add e2a/epubout.py tests/test_epubout.py && git commit -m "feat: write a plain EPUB3 from a PDF book"`

### Task 3: `install()` takes a read-along callback

**Files:** Modify `e2a/assemble.py` (`install`, currently lines 93–125) and `tests/test_assemble.py`.

**Interfaces:**
- Produces: a new keyword argument on `install(...)`,
  `read_along: Callable[[Path], Path | None] | None = None`.
  - It is called once with the built tmp m4b, after `build_m4b` and **before** `d.mkdir`.
  - If it returns a path, that file is installed as the ebook instead of `ebook`, named `safe(name) +
    its suffix`, and moved, not copied.
  - If it returns `None`, `ebook` is installed as today.
- Stale sweep: before installing the ebook, delete `d/*.epub` and `d/*.pdf`, not only the ebook's
  own suffix.

- [ ] **Step 1: Write failing tests:**
  - `test_install_uses_read_along_epub`:
    - The callback asserts its argument exists and ends `.tmp.m4b`, writes `tmp/ra.epub` with `b"PK narrated"`, and returns it.
    - With `ebook=src.pdf`, `T - A.epub` holds `b"PK narrated"`, there's no `.pdf` in the folder, and `ra.epub` is gone.
  - `test_install_read_along_none_keeps_plain`: the callback returns None → `T - A.epub` equals the source bytes.
  - `test_force_reinstall_leaves_one_ebook` (Review Focus 3):
    - First install with `ebook=x.pdf`.
    - Then `force=True` with a callback returning an `.epub`.
    - The folder has exactly one file in `{*.epub, *.pdf}`.
  - `test_read_along_runs_before_library_folder_exists`: the callback asserts `not book_dir(...).exists()`.
- [ ] **Step 2:** Run `python -m pytest tests/test_assemble.py -q`. Expected: the 4 new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `python -m pytest tests/test_assemble.py -q`. Expected: PASS.
- [ ] **Step 5:** `git commit -am "feat: install() takes a read-along EPUB from a callback"`

### Task 4: Wire into `render()`

**Files:** Modify `e2a/cli.py` (`render`, around line 274), `tests/conftest.py` (`fake_tts`), and
`tests/test_cli.py`.

**Interfaces:**
- Consumes: `align`, `AlignError` (Task 1), `write_epub` (Task 2), `install(read_along=...)` (Task 3).
- `cli.py` imports `from e2a.align import AlignError, align` and `from e2a.epubout import write_epub`,
  module-level so tests can patch `cli.align`.

`render()` defines `read_along(m4b: Path) -> Path | None` and passes it to `install`:
- The source is `epub` if its suffix is `.epub`; otherwise it's `write_epub(bk, wd / "readalong-src.epub")`.
- It calls `summary = align(m4b, src, wd / "readalong.epub", wd, meta.language)`.
- On success it prints `read-along: <summary>` and returns `wd / "readalong.epub"`.
- On `Exception` it prints
  `read-along: skipped (<e>); installed the plain ebook. See <wd>/align.log` to stderr and returns `None`.
  Catching all of `Exception` is deliberate (anti-goal: alignment never costs an install). Leave
  `BaseException`, i.e. Ctrl-C, uncaught.

- [ ] **Step 1:** In `conftest.fake_tts`, add a default patch of `cli.align` to a function that raises
  `AlignError("disabled in tests")`. Existing tests then keep seeing the plain ebook. Run
  `python -m pytest -q`. Expected: all pass, unchanged.
- [ ] **Step 2: Write failing tests** in `test_cli.py`:
  - `test_render_installs_read_along`:
    - Patch `cli.align` with a fake that checks `src` is the source `.epub`, copies it to `out`, and returns `"1 chapters, 2 sentences"`.
    - Render returns 0, `read-along: 1 chapters, 2 sentences` is in the output, and the library ebook bytes equal `out`'s.
  - `test_render_pdf_gets_epub`: like `test_prepare_and_render_a_pdf`, with the same fake. The fake asserts `src.name == "readalong-src.epub"`. The folder then has `Test Book - Sub - Ann Author.epub` and no `.pdf`.
  - `test_render_survives_align_failure`: the default fake (raises) → render returns 0 and the stderr has `read-along: skipped (disabled in tests)`.
  - `test_render_survives_epub_writer_bug`: patch `cli.write_epub` to raise `ValueError` on a PDF render → returns 0 and the `.pdf` is installed.
- [ ] **Step 3:** Run `python -m pytest tests/test_cli.py -q`. Expected: the new tests FAIL.
- [ ] **Step 4:** Implement.
- [ ] **Step 5:** Run `python -m pytest -q`. Expected: all pass.
- [ ] **Step 6:** `git commit -am "feat: render installs a read-along EPUB, plain ebook on failure"`

### Task 5: First real book (manual, with the owner)

This task doesn't touch the queue or the library; it works on copies.

- [ ] **Step 1:** Pick one finished full-length (5–10 h) Kokoro book from `D:\AudioBookShelf\audiobooks`,
  using a folder whose `metadata.json` narrator starts with `AI`. Copy its `.m4b` and `.epub` into
  `D:\Books\readalong-trial\`.
- [ ] **Step 2:** From the worktree, run `align()` on them with
  `work=D:\Books\readalong-trial\w`, timing it and watching peak memory (`Get-Process node`, sampled every
  minute). Expected: it finishes, the summary is printed, and memory stays well under the free RAM.
- [ ] **Step 3: Drift check.** For each SMIL, compare its first `clipBegin` with the m4b chapter start
  (`ffprobe -show_chapters`). Report the largest gap. Expected: each SMIL starts within a few seconds
  of its m4b chapter, explained by the spoken chapter titles.
- [ ] **Step 4:** Report time, memory, drift and summary to the owner. With their OK, put the EPUB into
  that book's library folder in place of the plain copy, and have them check it in Absorb.
- [ ] **Step 5:** Record the results in the spec under "What tests already proved".

### Task 6: Hand-off

- [ ] **Step 1:** Run the whole-branch review per the chosen execution method.
- [ ] **Step 2:** Tell the owner the branch is ready. Merging into the queue's branch and restarting the
  queue is their decision, made between books. Don't do it unasked.
