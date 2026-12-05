# PDF Books and Unattended Queue Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Text PDFs become audiobooks as good as EPUBs. A drop folder is worked through one book at a time, unattended, at full speed at night and gently by day. Each ebook is installed next to its audiobook, and human-narrated recordings are never replaced.

**Architecture:**
- A new `e2a/book.py::load_book(path, english)` returns one `Book` record for either format.
  - EPUBs go through the existing `load_epub` + `build_chapters`.
  - PDFs go through a new `e2a/pdf.py`, which works on a flat list of `Line`s extracted with PyMuPDF. Its cleanup and chapter rules are pure functions over `Line` lists, so tests can build lines directly.
- `prepare` and `render` take a `Book`.
- A new `e2a/queue.py` drives `prepare` and `render` per inbox file. It handles the lock, file stability, the library scan for an existing copy, night/day mode, keep-awake and the failure folders.

**Tech Stack:** Python 3.12, sherpa-onnx 1.13.8, lxml, PyMuPDF (new), ctypes (Windows priority and keep-awake), pytest.

**Spec:** `docs/superpowers/specs/2026-10-20-pdf-and-queue-design.md`

## Global Constraints

- **New dependency:** `pymupdf`, the one new dependency, pinned to the exact version pip installs (`pymupdf==<that version>` in `pyproject.toml`). No other new dependencies.
- **Branch:** `feat/pdf-queue`, cut from the current `feat/epub-to-audiobook` HEAD.
  - A Garuda render is running from this checkout in the background. Don't touch `work/the-flight-of-the-garuda-671d05/` or `D:/AudioBookShelf/audiobooks/Keith Dowman/`.
- **Default paths:**
  - Queue root: `~\Audiobooks\` (`--root`)
  - Library: `D:/AudioBookShelf/audiobooks` (existing `--library` default)
  - Models: absolute `<repo>/models`, so a scheduled task running from System32 still finds them.
- **Night window:** 22:00–05:00 local. Night mode is 8 TTS threads at normal priority. Day mode is 2 threads at below-normal priority. `--night 22-5` is the only override.
- **AI marker:** `NARRATOR = "AI (Kokoro bm_george)"`, as written to `metadata.json` "narrators". Anything else, or no `metadata.json`, counts as a real narrator.
- **Never** delete or overwrite a folder holding audio this tool didn't make.
- Test command: `.venv/Scripts/python -m pytest -q` (the slow test stays deselected by default).

## Review Focus

1. **Furniture stripping on a PDF whose footer has no digits, or whose header changes per chapter** (running chapter titles): it must still be dropped without eating real first lines.
2. **A library title match that's too loose or too strict:** "Being Guru Rinpoche" vs "Being Guru Rinpoche - A Commentary…", or "The Flight of the Garuda" vs a different book "Garuda".
   - Too loose skips books wrongly.
   - Too strict means a human recording sits next to an AI one.
3. **The queue dying mid-book** (kill, reboot) and the lock left behind: the next run must take over and resume, never double-run.
4. **A daytime/night boundary crossed in the middle of a long chapter:** the switch waits for the chapter to end and doesn't leave priority or threads half-changed.
5. **Chant detection on EPUB prose with short all-caps lines** ("NOTES", "PART ONE", acronyms): only consecutive non-English capitals blocks may go.

Each item has a test in its owning task below.

---

### Task 1: Chant blocks are dropped (both formats)

**Files:**
- Modify: `e2a/cli.py` (`_speak`)
- Create: function in `e2a/pronounce.py`
- Test: `tests/test_pronounce.py`

**Interfaces:**
- Produces: `drop_chants(chs: list[Chapter], english) -> tuple[list[Chapter], dict[str, int]]`, returning the chapters with chant segments removed and a map of chapter title → dropped line count.
  - A segment is a **chant line** when its text has at least 2 letters, is all capitals, and fewer than half of its `WORD` tokens (folded, length ≥ 2) pass `_is_known(w, english)`.
  - Only runs of **2 or more consecutive** chant lines are dropped. A run's last kept pause moves onto the segment before it, so the gap stays.
- `_speak` calls `drop_chants` first. The counts are returned through `prepare`'s report (Task 9 prints them).

- [ ] **Step 1: Failing tests** in `tests/test_pronounce.py`:
  - `test_drop_chants_removes_caps_transliteration`: chapter segments `["OG MIN CHOE KYI YING KYI PHO DRANG NA", "DUE SUM SANG GYE KUN GYI NGO WO NYID", "In the palace of Akanishta"]` with english `{"in","the","palace","of"}` keep only the English line. The count is `{title: 2}`.
  - `test_drop_chants_keeps_caps_english_and_single_lines`: `["HERE WE SEE THE USUAL STRUCTURE.", "NOTES", "PART ONE", "Body."]` are all kept (english covers here/we/see/the/usual/structure/notes/part/one). So is a lone `"OM AH HUNG"` between prose lines.
- [ ] **Step 2: Run** `pytest tests/test_pronounce.py -q`. Expected: the 2 new tests FAIL (ImportError).
- [ ] **Step 3: Implement** `drop_chants`, and call it at the top of `_speak` in `cli.py`. Thread the counts out with `_speak`'s return value. `_speak` returns `(chs, changes, chants)`; update its two callers.
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat: drop transliterated chant blocks`.

### Task 2: Metadata from long download-style filenames

**Files:** Modify `e2a/epub.py`; Test `tests/test_epub.py`

**Interfaces:**
- Produces: `meta_from_filename(name: str) -> dict[str, str]`, with keys among `title, subtitle, author, publisher, year`, from a `" -- "`-separated name:
  - field 0 is the title, split on the first `:` or `_ ` (these names write ":" as "_") into title/subtitle
  - field 1 gives the author (the text before the first comma) and the publisher (after it)
  - the first 4-digit 19xx/20xx field is the year
  - a name without `" -- "` gives `{"title": <stem>}`
- Produces: `fill_meta(meta: BookMeta, path: Path) -> BookMeta`, filling **only** empty fields: title (when empty or equal to the stem), subtitle, authors (when empty), publisher, year.
- `load_book` (Task 5) calls `fill_meta` for both formats.

- [ ] **Step 1: Failing tests:**
  - `test_meta_from_long_filename`: the sample's exact name (`"Being Guru Rinpoche_A Commentary on Nuden Dorje's Terma -- James Low, Trafford Publishing -- 2006 -- Trafford Holdings Ltd_ _ Trafford Publishing -- isbn13 9781412204637 -- book.pdf"`) gives title "Being Guru Rinpoche", subtitle "A Commentary on Nuden Dorje's Terma", author "James Low", publisher "Trafford Publishing" and year "2006".
  - `test_fill_meta_never_overwrites`: a `BookMeta` with authors `["K. Dowman"]` keeps them; empty publisher and year are filled.
- [ ] **Step 2: Run** `pytest tests/test_epub.py -q`. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** both functions in `e2a/epub.py`.
- [ ] **Step 4: Run** it again. Expected: PASS.
- [ ] **Step 5: Commit** `feat: book metadata from the file name`.

### Task 3: Work folders keyed by file name

**Files:** Modify `e2a/cli.py` (`work_dir`); Test `tests/test_cli.py`

**Interfaces:**
- Produces: `work_dir(work: Path, src: Path, title: str) -> Path`.
  - The tag is `sha1(src.name.lower())[:6]`.
  - If the legacy folder `slug-<sha1(str(src.resolve()).lower())[:6]>` exists and the new one doesn't, it returns the legacy one.
- Produces: `INSTALLED = "installed.txt"`, written into the work folder by `render` after a successful install. It holds one line: the library folder path. The queue uses it in Task 11.

- [ ] **Step 1: Failing tests:**
  - `test_work_dir_follows_file_name`: two paths with the same file name in different folders give the same work dir.
  - `test_work_dir_keeps_legacy_folder`: a pre-existing path-keyed folder is returned.
  - `test_render_records_install`: after the existing `fake_tts` render test flow, `installed.txt` names the library book folder.
- [ ] **Step 2: Run** `pytest tests/test_cli.py -q`. Expected: the 3 new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat: work folders follow the file name`.

### Task 4: The ebook is installed with the audiobook

**Files:** Modify `e2a/assemble.py` (`install`), `e2a/cli.py` (`render`); Test `tests/test_assemble.py`, `tests/test_cli.py`

**Interfaces:**
- Changes: `install(..., ebook: Path | None = None)`. After the m4b is in place, it copies `ebook` to `<book dir>/<safe(name)><ebook suffix>`, replacing any existing file with that suffix. `render` passes the source path.

- [ ] **Step 1: Failing tests:**
  - `test_install_copies_ebook`: the library folder holds `<name>.epub`, byte-identical to the source.
  - `test_install_replaces_old_ebook_copy`.
  - In `test_cli.py`, the render flow test asserts that the `.epub` is present.
- [ ] **Step 2: Run** the tests. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat: install the ebook next to the audiobook`.

### Task 5: One `Book` record for every format (EPUB refactor)

**Files:**
- Create: `e2a/book.py`
- Modify: `e2a/model.py`, `e2a/cli.py` (`prepare`, `render`, `main`), `e2a/epub.py` (`find_cover`)
- Test: `tests/test_cli.py` (existing tests must stay green)

**Interfaces:**
- Produces in `model.py`:
  ```python
  @dataclass
  class Book:
      meta: BookMeta
      chapters: list[Chapter]
      unlisted: list[tuple[str, int]]
      cover: bytes | None          # embedded / first-page cover
      notes: list[str]             # extra report lines from the reader ("Chapters: from the table of contents")
  ```
- Produces: `load_book(path: Path, english=frozenset()) -> Book` in `book.py`.
  - It dispatches on the lower-cased suffix: `.epub` uses `load_epub` + `build_chapters`; `.pdf` raises `NotImplementedError` until Task 8.
  - Anything else raises `BookError("unsupported file type")`.
  - It applies `fill_meta`.
- Produces: `class BookError(Exception)` in `book.py`. Every reader error a bad file can cause (zip, XML, PyMuPDF open, scanned PDF) is re-raised as `BookError(reason)`, so the queue can tell a bad book from a broken setup.
- Changes: `find_cover(cover: bytes | None, meta: BookMeta, src: Path) -> tuple[bytes | None, str]`. Same rules, no `Epub` argument.
- `prepare(src, wd, models)` and `render(...)` call `load_book` after `ensure_model` and `load_lexicon_words`, so `english` is available. `main` uses `load_book(...).meta.title` for `work_dir`; the cheap path with no lexicon is fine there. `FROM_EPUB` keeps its value and now means "the cover found by the reader".

- [ ] **Step 1: Write** `test_load_book_rejects_unknown_type` (a `.txt` raises `BookError`) and `test_load_book_wraps_broken_epub` (a non-zip `.epub` raises `BookError`).
- [ ] **Step 2: Run** them. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement** the refactor.
- [ ] **Step 4: Run** the full suite. Expected: all pass, with no change to any existing test's expectations.
- [ ] **Step 5: Commit** `refactor: one Book record per source`.

### Task 6: PDF lines and page cleanup

**Files:** Create `e2a/pdf.py`; Modify `pyproject.toml`; Test `tests/test_pdf.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass
  class Line:
      page: int; x0: float; y0: float; x1: float; y1: float
      page_w: float; page_h: float
      text: str; size: float; font: str; bold: bool; italic: bool
  ```
- Produces: `extract_lines(doc) -> tuple[list[Line], dict[int, list[tuple]]]`, using PyMuPDF `page.get_text("dict")`. The second value maps each page to its image rects `(x0, y0, x1, y1)`, from `page.get_image_info()`.
  - One `Line` per text line. Its size and font come from the line's dominant span (most characters).
  - Text is NFKC-normalised.
  - Superscript spans (`flags & 1`) that hold only digits or `*†‡` are dropped; they're footnote reference marks.
- Produces: `clean_lines(lines: list[Line]) -> tuple[list[Line], list[Line], dict[str, int]]`, returning the body lines, the footnote lines, and the counts `{"furniture": n, "garbage": n}`. Rules:
  - **Garbage:** a line whose text is more than 30% control or unassigned characters (`unicodedata.category` in `Cc`, `Co`, `Cn`, excluding `\t`) is dropped. So is every line in a font where most of that font's characters are garbage.
  - **Furniture:** a line in the top or bottom 8% of its page whose text, with digits removed and whitespace collapsed, repeats on at least 25% of the pages (min 3) is dropped. So is a line that is just a number or roman numeral in those margins.
  - **Footnotes:** a line smaller than body size by at least 1pt, in the bottom 40% of a page, below the page's last body-size line, and not italic.
  - **Body size** is the size with the most characters in the book.
- Produces: `body_size(lines) -> float`.

- [ ] **Step 1: Add** the pinned `pymupdf` to `pyproject.toml` and install it into `.venv`.
- [ ] **Step 2: Failing tests** in `tests/test_pdf.py`, built from `Line` lists with a `L(page, y0, text, size=9.6, ...)` helper:
  - `test_footer_with_page_number_is_furniture`: "12 Being Guru Rinpoche" / "13 Being Guru Rinpoche" at y=0.95h on 4 of 4 pages are dropped.
  - `test_changing_running_head_is_not_dropped_when_rare`: a top line that differs per chapter and appears on fewer than 25% of pages stays (Review Focus 1).
  - `test_digitless_footer_dropped`: Review Focus 1.
  - `test_symbol_font_dropped`: a font whose lines are `"\x10\x14\x04\x01\r"`-style is dropped, and so is its one line that happens to be clean.
  - `test_footnotes_split_out`.
  - `test_extract_lines_from_real_pdf`: build a 2-page PDF with `pymupdf.open(); page.insert_text(...)` (helv 10pt body, hebo 18pt title) and check the `Line` sizes, bold flags and NFKC (the "ﬁ" ligature becomes "fi"), and that a superscript "3" after a word is gone.
- [ ] **Step 3: Run** `pytest tests/test_pdf.py -q`. Expected: FAIL (ImportError).
- [ ] **Step 4: Implement** `extract_lines`, `body_size` and `clean_lines`.
- [ ] **Step 5: Run** it again. Expected: PASS.
- [ ] **Step 6: Commit** `feat: PDF lines and page cleanup`.

### Task 7: PDF paragraphs, verse and pictures into segments

**Files:** Modify `e2a/pdf.py`; Test `tests/test_pdf.py`

**Interfaces:**
- Produces: `paragraphs(lines: list[Line], english) -> list[Para]`, where `Para(page: int, text: str, kind: str, size: float, bold: bool)` and `kind` is one of `"text"`, `"verse"`, `"heading"`, `"caption"`.
  - **Breaks:** a new paragraph starts at a vertical gap > 1.5× the median body line spacing, at a first-line indent > 1.5× body size, at a change of size or font, or at a page start when the previous line ended with `.?!"”`. Otherwise paragraphs continue across pages.
  - **Hyphens:** an end-of-line `-` is removed and the halves joined when `fold(left+right)` is a known word, or when either half isn't. It's kept (`self-aware`) when both halves are known and the joined word isn't.
  - **Verse:** two or more consecutive short lines (< 60% of the column width) in an italic, non-body font. Each line becomes its own `Para` of kind `"verse"`.
  - **Headings:** a single line (≤ 12 words) at least 1.5pt above body size, or bold at ≥ body size, that starts a paragraph.
  - **Captions:** a short line (≤ 12 words) on a page where images cover more than 50% of the area, or directly under an image block. These are recorded, not read.
- Produces: `para_segments(paras: list[Para]) -> tuple[list[Segment], list[str]]`, using `clean.normalize_text` and the existing pause constants: `PARAGRAPH`, `VERSE`, `STANZA` at the end of a verse run, `HEADING`. Captions go to the omitted list as `"picture: <caption>"`.
- Consumes: Task 6's image rects, from `extract_lines`.

- [ ] **Step 1: Failing tests:**
  - `test_hyphen_joins_across_lines`: "sur-" + "rounded by" gives "surrounded by" with english `{"surrounded","by"}`.
  - `test_real_compound_keeps_hyphen`: "self-" + "aware" with english `{"self","aware"}` keeps "self-aware".
  - `test_paragraph_continues_across_page`.
  - `test_italic_short_lines_are_verse`.
  - `test_heading_detected_by_size_and_bold`.
  - `test_caption_on_picture_page_is_omitted`: the omitted list holds `"picture: Padmasambhava and his consorts"`, and no segment does.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest tests/test_pdf.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: PDF paragraphs, verse, headings, captions`.

### Task 8: PDF chapters, metadata, cover, scanned check → `load_pdf`

**Files:** Modify `e2a/pdf.py`, `e2a/book.py`; Test `tests/test_pdf.py`

**Interfaces:**
- Produces: `pdf_chapters(paras, toc: list, notes: list[Para]) -> tuple[list[Chapter], str]`. `toc` is PyMuPDF `get_toc()` (`[level, title, page]`). The second value is the source label, one of `"bookmarks"`, `"headings + contents page"`, `"headings"`, `"fixed parts"`. In order:
  1. **Bookmarks** if there are 2 or more. A chapter starts at the first heading Para on that page whose folded text equals the folded title, else at the first Para on the page.
  2. **A contents page:** a heading whose folded text is `contents`, `table of contents` or `table of content`, followed on the same or the next page by ≥ 3 paras ending in a page number. Then every heading Para whose folded text matches a contents entry starts a chapter, if at least half the entries are found. The contents chapter gets `reason="table of contents"`.
  3. **Headings:** the largest heading size that occurs at least twice starts chapters.
  4. **Fixed parts:** parts of about 4,500 words, cut at paragraph ends, named "Part N".
  - Text before the first chapter becomes "Front matter".
  - Each chapter is `Chapter(id=f"p{page}#{n}", title, read, reason, [Segment(title, TITLE_PAUSE)] + segs, omitted)`, with `reason` from `structure._skip_reason`.
  - Footnote paras become a final "Notes" chapter, if there are any.
- Produces: `load_pdf(path: Path, english) -> Book`. Rules:
  - **Scanned check:** if fewer than 10% of pages have more than 200 characters, it raises `BookError("scanned PDF (no text layer); OCR is not supported")`.
  - **Metadata:** `BookMeta` comes from `doc.metadata` (title split on the first ":" into title/subtitle, author), then `fill_meta`.
  - **Cover:** if page 1 is more than 50% one image, that image's bytes. Otherwise page 1 rasterised to about 1000px tall as PNG.
  - **Notes** gets `f"Chapters: from {source}"` and `f"Dropped: {furniture} page header/footer lines, {garbage} unreadable symbol-font lines"`.
- `load_book` routes `.pdf` to `load_pdf`.

- [ ] **Step 1: Failing tests:**
  - `test_bookmarks_win`.
  - `test_contents_page_drives_chapters`: synthetic paras for "Table of Content", "Preface 7", "Introduction 11" and "A. First Prayers 31", plus matching headings and one false heading. That gives 3 chapters, the contents chapter skipped and the source label "headings + contents page".
  - `test_headings_without_contents`.
  - `test_fixed_parts_when_no_headings`: 10,000 words gives "Part 1"–"Part 3".
  - `test_footnotes_become_notes_chapter`.
  - `test_scanned_pdf_is_a_book_error`: a real 3-page PDF with only an inserted image raises `BookError`.
  - `test_load_pdf_end_to_end`: a real 4-page PDF built in the test, with a cover image on page 1, an 18pt-bold heading per chapter, a footer, and a footnote. It gives the chapters, the cover bytes, the notes and a title from the metadata.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat: PDF chapters, metadata and cover`.

### Task 9: PDFs through prepare/render, and the sample acceptance

**Files:** Modify `e2a/cli.py` (report lines); Test `tests/test_cli.py`

**Interfaces:**
- Consumes: `Book.notes`, and `_speak`'s chant counts (Task 1).
- `report.txt` gets `Book.notes`, then `Chant lines dropped: N (in K chapters)`, after the "Book:/Author:" lines.

- [ ] **Step 1: Failing test** `test_prepare_and_render_a_pdf`: a PDF built in the test (as in Task 8), plus `fake_tts`. Checks:
  - `prepare` returns 0, and `text/` has the chapters with no footer text.
  - `report.txt` has "Chapters: from" and "Chant lines dropped".
  - `render` installs an m4b and the `.pdf` into the library folder.
- [ ] **Step 2: Run** it. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Acceptance on the sample.** Run `prepare` on `~/Downloads/Being Guru Rinpoche…pdf` with a scratch `--work`. Read `report.txt` and the chapter list. Expected:
  - Chapters match the printed contents: Preface, Introduction, A. First Prayers, the a./b. sections, … Appendices.
  - No text file contains "Being Guru Rinpoche" as a footer, a control character, or "OG MIN CHOE".
  - Notes holds the footnotes.
  - The title, author "James Low" and year 2006 are found.

  Fix rule thresholds (each with a test) until all of that holds, and ledger each tuning as a `Ruling:`.
- [ ] **Step 6: Commit** `feat: PDFs through prepare and render`.

### Task 10: Night/day mode, priority and keep-awake

**Files:** Create `e2a/power.py`; Modify `e2a/cli.py` (`render`, `prepare`); Test `tests/test_power.py`, `tests/test_cli.py`

**Interfaces:**
- Produces in `power.py`:
  - `NIGHT = (22, 5)`
  - `mode(now: datetime, night=NIGHT) -> str`, which returns `"night"` or `"day"` and handles a window that wraps past midnight
  - `THREADS = {"night": 8, "day": 2}`
  - `set_priority(m: str) -> None`, which uses `ctypes.windll.kernel32.SetPriorityClass` with `BELOW_NORMAL_PRIORITY_CLASS = 0x4000` / `NORMAL_PRIORITY_CLASS = 0x20`, and is a no-op off Windows
  - `keep_awake(on: bool) -> None`, which calls `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` = `0x80000001` when on and `0x80000000` when off, and is a no-op off Windows
- Changes: `render(..., clock=datetime.now, night=NIGHT)` and `prepare(..., clock=..., night=...)`.
  - Before each chapter, `render` computes `mode(clock(), night)`. When it differs from the current mode, it calls `set_priority` and rebuilds `Narrator(model_dir, speed=..., threads=THREADS[m])`.
  - `prepare` picks the mode once, at the start.

- [ ] **Step 1: Failing tests:**
  - `test_mode_wraps_midnight`: 23:00 and 04:59 are night; 05:00 and 21:59 are day; `night=(1, 3)` works too.
  - `test_render_switches_threads_between_chapters`: with `fake_tts` recording `threads`, a clock that returns 21:59 for chapter 1 and 22:00 after it gives threads `[2, 8]`, with the narrator rebuilt once and never mid-chapter (Review Focus 4).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.** `fake_tts` in `conftest.py` must accept and record `threads`.
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat: night and day render modes`.

### Task 11: The queue

**Files:** Create `e2a/queue.py`; Modify `e2a/cli.py` (`main`: a `queue` command); Test `tests/test_queue.py`

**Interfaces:**
- Produces: `run_queue(root: Path, library: Path, models: Path, clock=datetime.now, night=NIGHT, settle: float = 120.0) -> int`.
  - It creates `inbox/ done/ skipped/ failed/ work/` under `root` and appends to `root/queue.log` (`"<iso time>  <event>  <file>  <detail>"`).
  - It returns 0, including when the lock is busy.
- Produces: `existing_copies(library: Path, title: str) -> list[tuple[Path, bool]]`, the folders whose name matches the title, each paired with `is_ai`.
  - Matching folds the folder name and the title (casefold, punctuation removed, text after the first `:` or `" - "` dropped) and compares them for equality.
  - A folder counts only if it contains `.m4b`/`.mp3`/`.m4a`/`.flac`/`.opus`/`.ogg` files.
  - `is_ai` is true when `metadata.json` exists and every entry in its "narrators" starts with `"AI (Kokoro"`.
- Produces: `class SetupError(Exception)`, plus `check_setup(library: Path, models: Path) -> None`, which raises `SetupError` when:
  - the library is missing or not writable
  - `ffmpeg -version` fails
  - the model is absent and can't be downloaded (`ensure_model` raises)
  - there's under 5 GB free on the work or library drive
- **Lock:** `root/queue.lock` holds the PID. It's taken with `os.open(O_CREAT|O_EXCL)`. If the file exists and the PID is alive (`OpenProcess` via ctypes on Windows, `os.kill(pid, 0)` elsewhere), the queue returns 0. Otherwise the stale lock is replaced. It's removed in `finally`.
- **Per book**, oldest `st_birthtime` first (fall back to `st_ctime`), `.epub`/`.pdf` only:
  1. **Settle:** skip unless `now - st_mtime > settle` and the file opens for exclusive read (`open(path, "rb")` plus a `msvcrt.locking` probe on Windows).
  2. `check_setup`. On `SetupError`: log it, leave the file, return 0.
  3. Read the meta with `load_book(path)`, which can raise `BookError`.
  4. **Existing copies:** if any copy is not AI, move the file to `skipped/` with `<name>.txt` naming that folder and continue (Review Focus 2). Report any AI copies outside `book_dir(library, meta)` in the work folder's report.
  5. `keep_awake(True)`, then `prepare`, then `render(force=True)`.
  6. **Success:** move the file to `done/`.
  7. **Failure:** `BookError`, a `CalledProcessError`, or any other `Exception` from that book moves it to `failed/` with `<name>.txt` (the reason plus the last 40 traceback lines). An `OSError` with `errno.ENOSPC` is treated as a `SetupError`.
  8. `keep_awake(False)` in `finally`.
  - The inbox is re-listed after each book, so files dropped mid-run are picked up.
- `main`: `e2a queue [--root] [--library] [--models] [--night 22-5]`. The `epub` positional becomes optional; `prepare`/`render` require it.

- [ ] **Step 1: Failing tests** in `tests/test_queue.py`, with `fake_tts`, `monkeypatch`ed `check_setup`, and a fake ffmpeg via the existing test approach:
  - `test_live_lock_exits_and_stale_lock_is_taken` (Review Focus 3): a lock with our own PID → returns 0 and processes nothing. A lock with a dead PID (e.g. 999999) → processes.
  - `test_growing_file_waits`: `settle=120` and an mtime of now → untouched.
  - `test_oldest_dropped_first`: from the log order.
  - `test_success_moves_to_done_and_installs`.
  - `test_bad_book_goes_to_failed_and_queue_continues`: a broken `.epub` and then a good one → one in `failed/` with its note, one in `done/`.
  - `test_setup_error_leaves_file_in_inbox`.
  - `test_human_narrated_copy_is_skipped`: library `Other Author Spelling/Title/` with an `.m4b` and no `metadata.json` → `skipped/` plus a note, and the library is untouched (Review Focus 2).
  - `test_ai_copy_is_replaced`.
  - `test_title_match_ignores_subtitle_and_case_but_not_other_titles`: "Being Guru Rinpoche - A Commentary" matches; "Garuda" doesn't match "The Flight of the Garuda".
  - `test_resume_after_kill`: a work folder with cached chapters plus a stale lock → render reuses the cache (`fake_tts` synth count is 0 for cached chapters).
- [ ] **Step 2: Run** `pytest tests/test_queue.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite. Expected: all pass.
- [ ] **Step 5: Commit** `feat: unattended queue`.

### Task 12: Scheduled task and live check

**Files:** Create `scripts/install-queue-task.ps1`; Modify `README` section if one exists (else none)

- [ ] **Step 1: Write the script.** It registers a Task Scheduler task "e2a queue":
  - every 15 minutes, indefinitely, from now
  - "Run only when user is logged on"
  - action: `<repo>\.venv\Scripts\python.exe -m e2a queue`, with the working directory set to the repo
  - `MultipleInstances IgnoreNew`
  - no time limit

  It uses `Register-ScheduledTask` with `New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)`, and is idempotent: it unregisters any existing task first.
- [ ] **Step 2: Live check (ask the owner first; this changes the machine).**
  - Run `python -m e2a queue --root <scratch>` with a small EPUB from `tests` output in its inbox, and `--library <scratch lib>`. Expected: `done/` holds it, the scratch library has the m4b plus the `.epub`, and `queue.log` shows the events.
  - Then, with the owner's OK, run the script and confirm with `Get-ScheduledTask "e2a queue"`.
- [ ] **Step 3: Commit** `feat: scheduled queue task`.
