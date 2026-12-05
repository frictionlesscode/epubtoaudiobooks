# EPUB → Audiobook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A two-command Python tool (`prepare`, `render`) that turns one EPUB into a chaptered,
tagged `.m4b` narrated by Kokoro `bm_george`, written into the local Audiobookshelf library.

**Architecture:** `epub.py` reads the package (metadata, spine, TOC, cover). `structure.py` splits
spine documents into chapters by TOC anchors and classifies read/skip; `clean.py` turns each
chapter's HTML blocks into spoken `Segment`s (text + pause). `plan.py` and `pronounce.py` are the
two user-editable overlays. `tts.py` narrates segments with a per-chapter disk cache.
`assemble.py` builds the m4b with ffmpeg and writes `metadata.json` + `cover.jpg`. `cli.py` wires
`prepare` (review folder) and `render` (narrate + install).

**Tech Stack:** Python 3.12, sherpa-onnx 1.13.8 (Kokoro v1.0 fp32), lxml, numpy, soundfile,
ffmpeg (on PATH), pytest.

**Spec:** `docs/superpowers/specs/2026-10-19-epub-to-audiobook-design.md`

## Global Constraints

- Windows 11, CPU only. `num_threads=8`. No GPU, no cloud, no paid APIs.
- Model: k2-fsa `tts-models` release asset `kokoro-multi-lang-v1_0.tar.bz2`, downloaded on first use into `models/` (gitignored). Lexicons `lexicon-us-en.txt,lexicon-gb-en.txt`, `data_dir=espeak-ng-data`.
- Voice: Kokoro speaker **sid 26 (`bm_george`)**. Speed default `1.0`, set per book in the plan file.
- Sample rate 24 kHz mono. Output AAC mono 64 kbps in `.m4b`, loudness-normalized (`loudnorm=I=-18:TP=-1.5:LRA=11`).
- Pause defaults (seconds): paragraph `0.75`, verse line `0.45`, stanza end `0.9`, heading `1.0`, section-break ornament `1.5`, after chapter title `1.5`, between chapters `2.0`.
- Library root default `D:/AudioBookShelf/audiobooks`; output `<Author>/<Title>/<Title>.m4b` + `cover.jpg` + `metadata.json`. Never overwrite an existing book folder without `--force`.
- Narrator string: `AI (Kokoro bm_george)`.
- Opening chapter titled `Opening`, text: `"<Title>: <Subtitle>, by <Author>. Narrated by an AI voice."` (drop `: <Subtitle>` when there is none).
- The EPUB is the source of truth. User edits only `plan.txt` and pronunciation files; generated text previews are overwritten freely.
- Shared pronunciation file: `pronunciations/shared.txt` (committed). Per-book: `work/<slug>/pronunciations.txt` overrides it.
- Do not commit the Garuda EPUB or any audio. Tests that use the real book skip when it is absent: `GARUDA = Path(r"D:\Books\The Flight of the Garuda_ The Dzogchen Tradition of Tibetan Buddhism (eng)\The Flight of the Garuda_ The Dzogchen Tradition of Tibetan Buddhism - Keith Dowman.epub")`.

## Review Focus

1. **EPUB2 book with only `toc.ncx`, no `nav.xhtml`** → chapters still come from the NCX. (Task 1 test `test_ncx_only_toc`.)
2. **Book missing ISBN, description, subtitle, or cover** → fall back (cover image next to the EPUB, ISBN in the filename), then flag what is still missing at the top of `report.txt` and as blank `isbn =` / `cover =` lines in `plan.txt` for the user to fill in. Render still works if they are left blank: `metadata.json` has `null`s, no cover stream. (Task 1 `test_sparse_metadata`, `test_cover_and_isbn_fallbacks`; Task 4 `test_round_trip`; Task 6 `test_build_without_cover`; Task 7 `test_missing_isbn_and_cover_flagged`.) Online lookup by title is not built: Audiobookshelf's own **Match** button already searches by title for cover and ISBN.
3. **Title with characters illegal on Windows (`: ? " / \ * < > |`)** → sanitized folder and file names. (Task 6 `test_book_dir_sanitizes`.)
4. **A paragraph longer than Kokoro's input limit** → split into chunks, no words dropped. (Task 5 `test_chunk_text_keeps_every_word`.)
5. **Hand-edited `plan.txt` with a malformed line** → error naming the line number, never a silently dropped chapter. (Task 4 `test_parse_plan_bad_line`.)

---

## File Structure

```
pyproject.toml            deps, pytest config, `e2a` script entry
pronunciations/shared.txt shared respellings (header comment only, initially)
e2a/__init__.py
e2a/__main__.py           `python -m e2a` → cli.main()
e2a/model.py              dataclasses shared by all modules
e2a/epub.py               read OPF/nav/ncx/cover
e2a/clean.py              HTML blocks → Segments; text normalization
e2a/structure.py          spine + TOC → Chapters, read/skip defaults
e2a/plan.py               plan.txt write/parse/merge/apply
e2a/pronounce.py          respelling layers, unusual-word finder
e2a/tts.py                model download, chunking, narration, chapter cache
e2a/assemble.py           m4b via ffmpeg, metadata.json, install into library
e2a/cli.py                prepare / render commands, report
tests/conftest.py         make_epub() fixture builder, GARUDA path
tests/test_*.py           one per module
```

---

### Task 1: Project setup and EPUB reader

**Files:**
- Create: `pyproject.toml`, `e2a/__init__.py`, `e2a/model.py`, `e2a/epub.py`, `tests/conftest.py`, `tests/test_epub.py`, `pronunciations/shared.txt`

**Interfaces:**
- Produces (`e2a/model.py`):
  - `@dataclass BookMeta: title: str; subtitle: str | None; authors: list[str]; publisher: str | None; year: str | None; description: str | None; isbn: str | None; language: str | None; genres: list[str]`
  - `@dataclass TocEntry: title: str; href: str; anchor: str | None; depth: int; parent: int | None` (`href` relative to the OPF directory, `parent` is an index into the flat list)
  - `@dataclass Segment: text: str; pause: float` (pause after; `text == ""` means silence only)
  - `@dataclass Chapter: id: str; title: str; read: bool; reason: str | None; segments: list[Segment]; omitted: list[str]` (`id` = `href` or `href#anchor`)
- Produces (`e2a/epub.py`):
  - `@dataclass Epub: meta: BookMeta; spine: list[str]; toc: list[TocEntry]; cover: bytes | None; zf: zipfile.ZipFile` with method `read(href: str) -> bytes`
  - `load_epub(path: Path) -> Epub`
  - `find_cover(ep: Epub, epub_path: Path) -> tuple[bytes | None, str]` — returns `(bytes, source)` where `source` is `"epub"`, `"folder: <filename>"`, or `"missing"`. Order: EPUB cover → in the EPUB's folder, `cover.*` / `folder.*` (case-insensitive, `.jpg/.jpeg/.png`) → an image whose stem equals the EPUB's stem or starts with the book title → missing. Never picks any other loose image (the `D:\Books` root holds other books' images).
  - `isbn_from_filename(name: str) -> str | None` — a 13-digit `97[89]…` or 10-digit run (hyphens allowed) that passes the ISBN checksum.
- Produces (`tests/conftest.py`): `make_epub(tmp_path, docs: dict[str, str], toc: list[tuple], *, meta: dict | None = None, nav: bool = True, cover: bytes | None = b"\xff\xd8fake") -> Path` — `docs` maps `"xhtml/Name.xhtml"` to body HTML; `toc` items are `(title, "xhtml/Name.xhtml#anchor", [children...])`; writes EPUB3 `nav.xhtml` when `nav=True`, always writes `toc.ncx`. Also `GARUDA` path constant.

- [ ] **Step 1: Setup.** `pyproject.toml` with dependencies `sherpa-onnx==1.13.8`, `numpy`, `soundfile`, `lxml`; optional `dev = ["pytest"]`; `[project.scripts] e2a = "e2a.cli:main"`. Create `.venv`, `pip install -e .[dev]`. `pronunciations/shared.txt` contains only a header comment explaining `word = respelling`.

- [ ] **Step 2: Write failing tests in `tests/test_epub.py`**

```python
def test_metadata_from_opf(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p id='a'>Hi</p>"}, [("A", "xhtml/a.xhtml#a", [])],
                  meta={"title": "The Flight of the Garuda: The Dzogchen Tradition of Tibetan Buddhism",
                        "creator": "Keith Dowman", "publisher": "Wisdom Publications",
                        "date": "2012-08-18T23:00:00+00:00", "isbn": "isbn:9780861718535",
                        "description": "<div><p>Dzogchen is <b>great</b>.</p><p> </p><p>Second.</p></div>",
                        "subjects": ["Buddhism", "Meditation", "Published:"]})
    m = load_epub(p).meta
    assert (m.title, m.subtitle) == ("The Flight of the Garuda", "The Dzogchen Tradition of Tibetan Buddhism")
    assert m.authors == ["Keith Dowman"] and m.publisher == "Wisdom Publications"
    assert m.year == "2012" and m.isbn == "9780861718535"
    assert m.description == "Dzogchen is great.\n\nSecond."
    assert m.genres == ["Buddhism", "Meditation"]   # "Published:" junk dropped (ends with ":")

def test_nested_toc_flattened(tmp_path):
    p = make_epub(tmp_path, {"xhtml/c.xhtml": "<p id='ch3'>x</p><p id='sec5'>y</p>"},
                  [("Garuda", "xhtml/c.xhtml#ch3", [("Introduction", "xhtml/c.xhtml#sec5", [])])])
    toc = load_epub(p).toc
    assert [(t.title, t.anchor, t.depth, t.parent) for t in toc] == [("Garuda", "ch3", 0, None), ("Introduction", "sec5", 1, 0)]

def test_ncx_only_toc(tmp_path):      # Review Focus 1
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p id='a'>x</p>"}, [("A", "xhtml/a.xhtml#a", [])], nav=False)
    assert [t.title for t in load_epub(p).toc] == ["A"]

def test_sparse_metadata(tmp_path):   # Review Focus 2
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p>x</p>"}, [("A", "xhtml/a.xhtml", [])],
                  meta={"title": "Plain"}, cover=None)
    e = load_epub(p)
    assert e.meta.subtitle is None and e.meta.isbn is None and e.meta.description is None and e.cover is None

def test_cover_and_isbn_fallbacks(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p>x</p>"}, [("A", "xhtml/a.xhtml", [])], meta={"title": "Plain"}, cover=None)
    (tmp_path / "Other Book.jpg").write_bytes(b"other")
    assert find_cover(load_epub(p), p) == (None, "missing")
    (tmp_path / "Cover.JPG").write_bytes(b"img")
    assert find_cover(load_epub(p), p) == (b"img", "folder: Cover.JPG")
    assert isbn_from_filename("Dowman - Garuda 978-0-86171-853-5.epub") == "9780861718535"
    assert isbn_from_filename("Book 1234567890123.epub") is None       # bad checksum

@pytest.mark.skipif(not GARUDA.exists(), reason="real book absent")
def test_garuda_reads():
    e = load_epub(GARUDA)
    assert len(e.toc) == 39 and e.cover is not None and e.meta.isbn == "9780861718535"
```

- [ ] **Step 3: Run** `pytest tests/test_epub.py -v` — expect FAIL (import error).

- [ ] **Step 4: Implement `load_epub`.** Find the OPF via `META-INF/container.xml`. Prefer the item with `properties="nav"` (parse nested `<ol><li><a>`), else the NCX (`navPoint` nesting). Cover: manifest item with `properties="cover-image"`, else `<meta name="cover" content=ID>`. ISBN: first `dc:identifier` matching 10/13 digits after stripping an `isbn:` prefix and hyphens. Description: HTML → plain text, block elements become paragraphs joined by `"\n\n"`, empty paragraphs dropped. Subtitle: split title on the first `": "`. Year: first 4 digits of `dc:date`. Genres: drop subjects that end with `:` or are empty.

- [ ] **Step 5: Run** `pytest tests/test_epub.py -v` — expect PASS.

- [ ] **Step 6: Commit** `git add -A && git commit -m "feat: epub reader and project setup"`

---

### Task 2: Block cleaning → spoken segments

**Files:**
- Create: `e2a/clean.py`, `tests/test_clean.py`

**Interfaces:**
- Consumes: `Segment` (Task 1).
- Produces:
  - `normalize_text(s: str) -> str`
  - `segments_for(blocks: list[lxml.etree._Element], *, notes: bool = False) -> tuple[list[Segment], list[str]]` — returns segments and an "omitted" list of human-readable descriptions (`"figure: images/fig1.png"`, `"table (12 rows)"`).
  - `is_heading(el) -> bool` — tag `h1`–`h6`, or `class` token matching `^h\d`.
  - Pause constants `PARAGRAPH=0.75, VERSE=0.45, STANZA=0.9, HEADING=1.0, SECTION=1.5`.

A "block" is a leaf block element (`p`, `h1-6`, `li`, `blockquote`/`div` without block children, `figure`, `table`). Tests parse snippets with a helper `blocks(html)` that returns the body's children.

- [ ] **Step 1: Write failing tests in `tests/test_clean.py`**

```python
def texts(html, **kw): return [s.text for s in segments_for(blocks(html), **kw)[0] if s.text]

def test_footnote_refs_removed():
    assert texts('<p>upon Kuntu Zangpo,<sup><a href="Notes.xhtml#en70" id="ren70">70</a></sup> who</p>') == ["upon Kuntu Zangpo, who"]
    assert texts('<p>x<a epub:type="noteref" href="#n1">*</a> y</p>') == ["x y"]

def test_note_backlink_becomes_note_number():
    html = '<p class="note" id="en1"><span class="hide"> </span><a href="Chapter01.xhtml#ren1">1</a>.<span class="spacec"/> The introduction.</p>'
    assert texts(html, notes=True) == ["Note 1. The introduction."]

def test_pagebreaks_and_hidden_whitespace_dropped():
    assert texts('<p><span epub:type="pagebreak" id="page_100" title="100"/>When you observe</p>') == ["When you observe"]

def test_diacritics_caps_dashes_dates():
    assert normalize_text("HŪṂ! Avalokiteśvara") == "Hum! Avalokitesvara"
    assert normalize_text("INTRODUCTION to Part II") == "Introduction to Part II"   # roman numerals kept
    assert normalize_text("Khyentse Wangpo (1820–92)") == "Khyentse Wangpo (1820 to 1892)"
    assert normalize_text("songs 4–7") == "songs 4 to 7"
    assert normalize_text("was — and still is — renowned") == "was, and still is, renowned"
    assert normalize_text("Kunzang’s “pure”") == "Kunzang's \"pure\""

def test_verse_pauses():
    segs, _ = segments_for(blocks('<p class="poem">line one</p><p class="poem-bs">line two</p><p class="normal">prose</p>'))
    assert [s.pause for s in segs] == [VERSE, STANZA, PARAGRAPH]
    segs, _ = segments_for(blocks('<p>a<br/>b</p>'))
    assert [(s.text, s.pause) for s in segs] == [("a", VERSE), ("b", PARAGRAPH)]

def test_images():
    segs, om = segments_for(blocks(
        '<p>a</p><p class="imagec"><img alt="image" height="2" width="500" src="../images/line.jpg"/></p>'
        '<p>b</p><p class="image"><img alt="image" height="17" width="33" src="../images/common.jpg"/></p><p>c</p>'
        '<figure><img src="f.png" width="600" height="400" alt="image"/><figcaption>The nine vehicles</figcaption></figure>'
        '<p><img src="g.png" width="600" height="400" alt="image"/></p>'))
    assert [(s.text, s.pause) for s in segs] == [("a", PARAGRAPH), ("b", PARAGRAPH), ("", SECTION), ("c", PARAGRAPH),
                                                 ("Figure: The nine vehicles.", PARAGRAPH)]
    assert om == ["figure: g.png"]

def test_tables():
    small = '<table><tr><th>Term</th><th>Meaning</th></tr><tr><td>rigpa</td><td>presence</td></tr></table>'
    assert texts(small) == ["Term: rigpa; Meaning: presence."]
    big = "<table>" + "<tr><td>a</td><td>b</td></tr>" * 12 + "</table>"
    t, om = segments_for(blocks(big))
    assert t[0].text == "A table follows in the print edition; it is omitted here." and om == ["table (12 rows)"]

def test_headings_get_heading_pause():
    segs, _ = segments_for(blocks('<p class="h4b"><i>Song One</i></p><p>text</p>'))
    assert [(s.text, s.pause) for s in segs] == [("Song One", HEADING), ("text", PARAGRAPH)]
```

- [ ] **Step 2: Run** `pytest tests/test_clean.py -v` — expect FAIL.

- [ ] **Step 3: Implement.** Rules not fixed by the tests above:
  - Footnote ref = `<a>` with `epub:type` containing `noteref`, or with an `href` fragment and text matching `^\s*[\d*†‡§]+\s*$`. Remove it; remove an enclosing `<sup>` left empty. In `notes=True`, the *first* such link at the start of a block becomes `"Note N."` and the following literal `.` is consumed.
  - Image classification by `width`/`height` attributes: rule line if `height <= 4` or `width/height > 20` → ignored; ornament if both `<= 60` → `Segment("", SECTION)`; otherwise a figure. A figure speaks `"Figure: <caption>."` from `<figcaption>`, else from `alt` when alt is not in `{"", "image", "img", "picture", "figure", "cover"}`, not a filename, and longer than 3 characters; else adds to `omitted`.
  - Tables: read when ≤ 6 rows and ≤ 4 columns (first row = headers, each later row → `"h1: v1; h2: v2."`); else the spoken note + omitted entry.
  - Verse = class token matching `poem|verse|stanza`. Stanza end = class ending in `-bs`/`-last`/`-end`, or the next block is not verse.
  - All-caps words of 3+ letters → Title case, except Roman numerals (`^[IVXLCDM]+$`). `# ponytail: real acronyms (USA) become Usa; add an allowlist if a book needs it.`
  - Collapse whitespace; drop blocks that end up empty.

- [ ] **Step 4: Run** `pytest tests/test_clean.py -v` — expect PASS.

- [ ] **Step 5: Commit** `git commit -am "feat: html blocks to spoken segments"` (add new files first).

---

### Task 3: Chapters from TOC anchors, read/skip defaults

**Files:**
- Create: `e2a/structure.py`, `tests/test_structure.py`

**Interfaces:**
- Consumes: `Epub`, `TocEntry`, `Chapter`, `Segment` (Task 1); `segments_for`, `is_heading`, `HEADING` (Task 2).
- Produces: `build_chapters(ep: Epub) -> tuple[list[Chapter], list[str]]` — chapters in reading order, plus a list of spine hrefs not reached by any TOC entry (reported, never narrated). Constant `TITLE_PAUSE = 1.5`.

Splitting algorithm: walk spine documents in order and flatten each into leaf blocks. Keep a set of wanted anchor ids from the TOC. When an element with a wanted id is met (on the block, a descendant, or a wrapping ancestor), the next block emitted starts that TOC entry. An entry with no anchor starts at the first block of its file. Every block belongs to the most recent started entry, **but only within documents the TOC references**; a document no entry points to (e.g. `Newsletter.xhtml`, `Halftitle.xhtml`) is not appended to the previous chapter — its href goes in the unlisted list.

- [ ] **Step 1: Write failing tests in `tests/test_structure.py`**

```python
def test_split_one_file_into_entries_and_name_children(tmp_path):
    body = ("<p class='h2a' id='ch3'>THE FLIGHT</p>"
            "<p class='h3a' id='sec5'>INTRODUCTION</p><p>intro text</p>"
            "<p class='h3la' id='sec6'>THE FLIGHT</p><p>song text</p>")
    p = make_epub(tmp_path, {"xhtml/c.xhtml": body,
                             "xhtml/x.xhtml": "<p class='h3a' id='i'>INTRODUCTION</p><p>other intro</p>",
                             "xhtml/n.xhtml": "<p>ad</p>"},
                  [("The Flight of the Garuda", "xhtml/c.xhtml#ch3",
                    [("Introduction", "xhtml/c.xhtml#sec5", []), ("The Flight of the Garuda", "xhtml/c.xhtml#sec6", [])]),
                   ("Other", "xhtml/x.xhtml", [("Introduction", "xhtml/x.xhtml#i", [])])])
    chs, unlisted = build_chapters(load_epub(p))
    # parents "The Flight of the Garuda" (#ch3) and "Other" have no text of their own → dropped
    assert [c.title for c in chs if c.read] == ["The Flight of the Garuda — Introduction", "The Flight of the Garuda",
                                                "Other — Introduction"]
    intro = chs[0]
    assert [s.text for s in intro.segments] == ["The Flight of the Garuda — Introduction", "intro text"]  # TOC title spoken, source heading dropped
    assert intro.segments[0].pause == TITLE_PAUSE
    assert unlisted == ["xhtml/n.xhtml"]

def test_skip_defaults(tmp_path):
    names = ["Cover", "Title", "Dedication", "Contents", "Preface", "Notes", "Glossaries", "Selected Bibliography",
             "Index of Tibetan Names and Terms", "About the Author", "About Wisdom Publications",
             "Also Available from Wisdom Publications", "Copyright"]
    docs = {f"xhtml/{i}.xhtml": f"<p id='a{i}'>words here</p>" for i in range(len(names))}
    p = make_epub(tmp_path, docs, [(n, f"xhtml/{i}.xhtml#a{i}", []) for i, n in enumerate(names)])
    read = {c.title: c.read for c in build_chapters(load_epub(p))[0]}
    assert [n for n in names if read[n]] == ["Dedication", "Preface", "Notes", "Glossaries", "About the Author"]

def test_notes_chapter_uses_notes_mode(tmp_path):
    p = make_epub(tmp_path, {"xhtml/Notes.xhtml": "<p id='notes'>Notes</p><p class='note'><a href='c.xhtml#r1'>1</a>. Text.</p>"},
                  [("Notes", "xhtml/Notes.xhtml#notes", [])])
    assert build_chapters(load_epub(p))[0][0].segments[1].text == "Note 1. Text."

@pytest.mark.skipif(not GARUDA.exists(), reason="real book absent")
def test_garuda_chapters():
    chs, _ = build_chapters(load_epub(GARUDA))
    read = [c.title for c in chs if c.read]
    assert "The Flight of the Garuda — Introduction" in read and "Notes" in read
    assert not any(t.startswith(("Index", "Selected Bibliography", "Contents", "Copyright")) for t in read)
    spoken = " ".join(s.text for c in chs if c.read and c.title != "Notes" for s in c.segments)
    assert not re.search(r"[A-Za-z][,.;:!?’”]?\d", spoken)   # no glued footnote numbers
    assert 20 <= len(read) <= 32
```

`make_epub` puts docs in the spine in dict order.

- [ ] **Step 2: Run** `pytest tests/test_structure.py -v` — expect FAIL.

- [ ] **Step 3: Implement `build_chapters`.** Rules:
  - Title: if a child's title equals its parent's → parent title alone; else if the title occurs more than once in the whole TOC → `"<parent> — <child>"`; else the child title.
  - First block of a chapter is dropped when `is_heading` is true; the chapter's segments start with `Segment(title, TITLE_PAUSE)`.
  - A chapter with no segments besides its title is dropped (this removes empty parents).
  - Skip defaults (case-insensitive match on title, reason string in `Chapter.reason`): `cover`, `title`, `half title`, `copyright`, `contents`, `index`, `bibliography`, `about <publisher>` (the book's publisher), `also available`, `newsletter`. Exact title `Title` only, not titles containing "title".
  - Notes chapter (title `notes`/`endnotes`, or the file most footnote refs point to) passes `notes=True`.
  - `Chapter.omitted` from `segments_for`.

- [ ] **Step 4: Run** `pytest tests/test_structure.py -v` — expect PASS (Garuda test runs on this machine).

- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: split chapters by toc anchors"`

---

### Task 4: Plan file

**Files:**
- Create: `e2a/plan.py`, `tests/test_plan.py`

**Interfaces:**
- Consumes: `Chapter` (Task 1).
- Produces:
  - `@dataclass PlanEntry: id: str; read: bool; title: str; note: str = ""`
  - `@dataclass Plan: speed: float; entries: list[PlanEntry]; isbn: str | None = None; cover: str | None = None` (`cover` = path to an image file; blank in the file means `None`)
  - `plan_from_chapters(chs: list[Chapter], speed: float = 1.0) -> Plan` (note = `"1,234 words, ~8 min"` at 150 wpm, or the skip reason)
  - `format_plan(plan: Plan, book_title: str) -> str`; `parse_plan(text: str) -> Plan` (raises `PlanError` with the line number)
  - `merge_plan(fresh: Plan, existing: Plan) -> Plan`
  - `apply_plan(chs: list[Chapter], plan: Plan) -> list[Chapter]` — returns chapters to narrate, in book order, with plan titles; the first title segment is replaced with the plan title.

File format (exact):

```
# Plan for: The Flight of the Garuda
# Change read/skip or edit titles. Lines starting with # are ignored.
speed = 1.0
isbn = 9780861718535
cover =   # MISSING: put a path to an image here, or leave blank
read | xhtml/Preface.xhtml#pre | Preface  # 232 words, ~2 min
skip | xhtml/Contents.xhtml | Contents  # table of contents
```

- [ ] **Step 1: Write failing tests**

```python
def test_round_trip():
    p = Plan(1.1, [PlanEntry("a.xhtml#x", True, "Preface", "232 words, ~2 min"), PlanEntry("b.xhtml", False, "Index", "index")],
             isbn=None, cover=r"D:\Books\x\cover.jpg")
    text = format_plan(p, "Book")
    assert "isbn =   # MISSING" in text
    assert parse_plan(text) == p

def test_merge_keeps_user_edits():
    fresh = Plan(1.0, [PlanEntry("a", True, "A"), PlanEntry("b", False, "B"), PlanEntry("c", True, "C")])
    old = Plan(0.9, [PlanEntry("a", False, "A renamed"), PlanEntry("b", True, "B"), PlanEntry("gone", True, "G")])
    m = merge_plan(fresh, old)
    # merge also keeps a user-filled isbn/cover over the fresh (possibly blank) value
    assert m.speed == 0.9 and [(e.id, e.read, e.title) for e in m.entries] == [("a", False, "A renamed"), ("b", True, "B"), ("c", True, "C")]

def test_parse_plan_bad_line():   # Review Focus 5
    with pytest.raises(PlanError, match="line 4"):
        parse_plan("# x\n# y\nspeed = 1.0\nread xhtml/a.xhtml Preface\n")
    with pytest.raises(PlanError, match="line 3"):
        parse_plan("# x\nspeed = 1.0\nmaybe | a | A\n")

def test_apply_plan_uses_edited_title():
    ch = Chapter("a", "A", True, None, [Segment("A", 1.5), Segment("body", 0.75)], [])
    out = apply_plan([ch], Plan(1.0, [PlanEntry("a", True, "Renamed")]))
    assert out[0].title == "Renamed" and out[0].segments[0].text == "Renamed"
```

- [ ] **Step 2: Run** `pytest tests/test_plan.py -v` — expect FAIL.
- [ ] **Step 3: Implement** the five functions. Comment separator in entry lines is `"  # "` (two spaces). A chapter present in the book but missing from the plan is treated as skipped and a warning is printed.
- [ ] **Step 4: Run** `pytest tests/test_plan.py -v` — expect PASS.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: editable chapter plan"`

---

### Task 5: Pronunciation layers and narration with cache

**Files:**
- Create: `e2a/pronounce.py`, `e2a/tts.py`, `tests/test_pronounce.py`, `tests/test_tts.py`

**Interfaces:**
- Consumes: `Segment`, `Chapter` (Task 1).
- Produces (`pronounce.py`):
  - `load_respellings(paths: list[Path]) -> dict[str, str]` — later files override; missing files ignored; lines `word = respelling`, `#` comments.
  - `apply_respellings(text: str, table: dict[str, str]) -> str` — case-insensitive, whole-word, longest key first, multi-word keys allowed.
  - `load_lexicon_words(model_dir: Path) -> set[str]` — first column of `lexicon-us-en.txt` and `lexicon-gb-en.txt`, lowercased.
  - `unusual_words(texts: list[str], known: set[str], min_count: int = 2, limit: int = 40) -> list[tuple[str, int, str]]` — `(word, count, first sentence containing it, trimmed to 25 words)`, most frequent first; words already in the respelling table count as known.
- Produces (`tts.py`):
  - `MODEL_URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-multi-lang-v1_0.tar.bz2"`, `SID = 26`, `VOICE_NAME = "bm_george"`, `SAMPLE_RATE = 24000`
  - `ensure_model(models_dir: Path) -> Path` — downloads and extracts once; returns `models_dir / "kokoro-multi-lang-v1_0"`.
  - `chunk_text(text: str, max_chars: int = 400) -> list[str]` — split on sentence ends, then on `; , :`, then on spaces.
  - `class Narrator: __init__(self, model_dir: Path, sid: int = SID, speed: float = 1.0, threads: int = 8)`; public attributes `sid`, `speed`; `synth(self, text: str) -> np.ndarray` (float32). `render_chapter` reads `n.sid`/`n.speed` for the cache key, so any object with those two attributes and `synth` works (tests use a fake).
  - `render_segments(n: Narrator, segs: list[Segment]) -> np.ndarray` — speech then `pause` seconds of zeros per segment.
  - `cache_key(segs: list[Segment], sid: int, speed: float) -> str` (sha256 hex of JSON)
  - `render_chapter(n: Narrator, segs: list[Segment], cache_dir: Path) -> Path` — returns `cache_dir/<key>.wav`; reuses it if present; writes via `<key>.tmp.wav` then `os.replace` so an interrupted run never leaves a half file that looks done.

- [ ] **Step 1: Write failing tests**

```python
# test_pronounce.py
def test_layers_and_apply(tmp_path):
    (tmp_path / "shared.txt").write_text("# c\nDzogchen = Dzog-chen\nShabkar = Shahb-kar\n", encoding="utf-8")
    (tmp_path / "book.txt").write_text("shabkar = Shab-car\nKuntu Zangpo = Koon-too Zahng-po\n", encoding="utf-8")
    t = load_respellings([tmp_path / "shared.txt", tmp_path / "book.txt", tmp_path / "missing.txt"])
    assert apply_respellings("Shabkar taught Dzogchen to Kuntu Zangpo. Dzogchenpa", t) == \
        "Shab-car taught Dzog-chen to Koon-too Zahng-po. Dzogchenpa"

def test_unusual_words():
    texts = ["Dzogchen is vast. The lama taught Dzogchen.", "rigpa once"]
    assert unusual_words(texts, known={"is", "vast", "the", "lama", "taught", "once"}) == [("dzogchen", 2, "Dzogchen is vast.")]

# test_tts.py
def test_chunk_text_keeps_every_word():   # Review Focus 4
    text = ("word " * 300).strip() + ". Short one."
    chunks = chunk_text(text, max_chars=400)
    assert all(len(c) <= 400 for c in chunks) and " ".join(chunks).split() == text.split()

def test_cache_key_changes_with_inputs():
    s = [Segment("a", 0.75)]
    assert cache_key(s, 26, 1.0) != cache_key(s, 26, 1.1) != cache_key([Segment("b", 0.75)], 26, 1.0)

def test_render_chapter_reuses_cache(tmp_path):
    class Fake:  # stands in for Narrator
        calls = 0; sid = 26; speed = 1.0
        def synth(self, t): Fake.calls += 1; return np.zeros(2400, np.float32)
    segs = [Segment("a", 0.5)]
    p1 = render_chapter(Fake(), segs, tmp_path); p2 = render_chapter(Fake(), segs, tmp_path)
    assert p1 == p2 and Fake.calls == 1
    assert sf.info(p1).duration == pytest.approx(0.1 + 0.5)
    assert not list(tmp_path.glob("*.tmp.wav"))

@pytest.mark.skipif(not (Path("models") / "kokoro-multi-lang-v1_0").exists(), reason="model not downloaded")
def test_real_narrator_speaks():
    n = Narrator(Path("models/kokoro-multi-lang-v1_0"))
    assert len(n.synth("Hello there.")) > SAMPLE_RATE * 0.3
```

- [ ] **Step 2: Run** `pytest tests/test_pronounce.py tests/test_tts.py -v` — expect FAIL.
- [ ] **Step 3: Implement** both modules. `Narrator` builds `OfflineTts` exactly as in the spike (`OfflineTtsKokoroModelConfig(model, voices, tokens, data_dir, lexicon="<us>,<gb>")`), and `synth` runs `chunk_text` and concatenates `generate(chunk, sid, speed).samples`. Respellings are applied by the caller (Task 7) before cache keys are computed, so a pronunciation change invalidates exactly the chapters that contain the word.
- [ ] **Step 4: Run** `python -c "from e2a.tts import ensure_model; from pathlib import Path; ensure_model(Path('models'))"` then `pytest tests/test_pronounce.py tests/test_tts.py -v` — expect PASS including `test_real_narrator_speaks`.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: pronunciation layers and cached narration"`

---

### Task 6: m4b assembly, metadata.json, install

**Files:**
- Create: `e2a/assemble.py`, `tests/test_assemble.py`

**Interfaces:**
- Consumes: `BookMeta` (Task 1); WAV paths (Task 5).
- Produces:
  - `@dataclass ChapterMark: start: float; end: float; title: str`
  - `book_dir(library: Path, meta: BookMeta) -> Path` — `library / safe(first author, or "Unknown" when none) / safe(title)`; `safe` replaces `<>:"/\|?*` with `-`, strips trailing dots/spaces.
  - `build_m4b(chapters: list[tuple[str, Path]], meta: BookMeta, cover: bytes | None, out: Path, narrator: str, gap: float = 2.0) -> list[ChapterMark]`
  - `metadata_json(meta: BookMeta, marks: list[ChapterMark], narrator: str) -> dict` — ABS schema: `tags[]`, `chapters[{start,end,title,id}]`, `title`, `subtitle`, `authors[]`, `narrators[]`, `series[]`, `genres[]`, `publishedYear` (string), `publishedDate` (null), `publisher`, `description`, `isbn`, `asin` (null), `language`, `explicit` (false), `abridged` (false).
  - `install(library: Path, meta, chapters, cover, narrator, force: bool = False) -> Path` — raises `FileExistsError` if the book dir exists and not `force`; builds to `<Title>.tmp.m4b` inside the dir, then renames; writes `cover.jpg` (when cover) and `metadata.json`; returns the m4b path.

- [ ] **Step 1: Write failing tests** (generate short tone WAVs with numpy + soundfile; tests need ffmpeg on PATH)

```python
def test_build_m4b_chapters_and_tags(tmp_path):
    wavs = [("Opening", tone(tmp_path / "a.wav", 1.0)), ("Preface", tone(tmp_path / "b.wav", 2.0))]
    meta = BookMeta("The Flight of the Garuda", "The Dzogchen Tradition", ["Keith Dowman"], "Wisdom Publications",
                    "2012", "Desc", "9780861718535", "en", ["Buddhism"])
    marks = build_m4b(wavs, meta, JPEG_BYTES, tmp_path / "o.m4b", "AI (Kokoro bm_george)")
    assert [(m.title, round(m.start, 1), round(m.end, 1)) for m in marks] == [("Opening", 0.0, 3.0), ("Preface", 3.0, 5.0)]
    probe = ffprobe_json(tmp_path / "o.m4b")   # ffprobe -show_chapters -show_format -show_streams -of json
    assert [c["tags"]["title"] for c in probe["chapters"]] == ["Opening", "Preface"]
    tags = probe["format"]["tags"]
    assert tags["title"] == "The Flight of the Garuda" and tags["artist"] == "Keith Dowman" and tags["composer"] == "AI (Kokoro bm_george)"
    assert any(s.get("disposition", {}).get("attached_pic") == 1 for s in probe["streams"])

def test_build_without_cover(tmp_path):   # Review Focus 2
    meta = BookMeta("Plain", None, ["A"], None, None, None, None, None, [])
    build_m4b([("Opening", tone(tmp_path / "a.wav", 1.0))], meta, None, tmp_path / "o.m4b", "n")
    assert (tmp_path / "o.m4b").exists()

def test_book_dir_sanitizes(tmp_path):   # Review Focus 3
    meta = BookMeta('What? "Is" Mind: A/B', None, ["Dowman, K."], None, None, None, None, None, [])
    assert book_dir(tmp_path, meta) == tmp_path / "Dowman, K" / "What- -Is- Mind- A-B"

def test_metadata_json_schema():
    d = metadata_json(BookMeta("T", None, ["A"], None, "2012", None, None, None, ["g"]), [ChapterMark(0, 3.0, "Opening")], "N")
    assert d["chapters"] == [{"start": 0, "end": 3.0, "title": "Opening", "id": 0}]
    assert d["narrators"] == ["N"] and d["publishedYear"] == "2012" and d["isbn"] is None and d["abridged"] is False

def test_install_refuses_overwrite(tmp_path):
    meta = BookMeta("T", None, ["A"], None, None, None, None, None, [])
    w = [("Opening", tone(tmp_path / "a.wav", 1.0))]
    out = install(tmp_path / "lib", meta, w, None, "N")
    assert out.name == "T.m4b" and (out.parent / "metadata.json").exists()
    with pytest.raises(FileExistsError): install(tmp_path / "lib", meta, w, None, "N")
    install(tmp_path / "lib", meta, w, None, "N", force=True)
```

Test helpers at the top of `tests/test_assemble.py`: `tone(path, seconds) -> Path` writes a 24 kHz mono 440 Hz sine WAV; `JPEG_BYTES` is a real 8×8 JPEG made once with `ffmpeg -f lavfi -i color=red:s=8x8 -frames:v 1 x.jpg` (ffmpeg rejects fake bytes); `ffprobe_json(path) -> dict` runs `ffprobe -v error -show_chapters -show_format -show_streams -of json`.

- [ ] **Step 2: Run** `pytest tests/test_assemble.py -v` — expect FAIL.
- [ ] **Step 3: Implement.** Mark times come from `soundfile.info(...).duration` plus `gap` after every chapter except the last. Audio input: ffmpeg concat demuxer list of chapter WAVs interleaved with a generated `gap` silence WAV (24 kHz mono). Chapters and tags via an FFMETADATA1 file (`TIMEBASE=1/1000`; escape `= ; # \` and newlines with `\`). Tags: `title`, `album` = title, `artist` and `album_artist` = authors joined `", "`, `composer` = narrator, `date` = year, `genre` = genres joined `", "`, `comment` and `description` = description. Command shape:
  `ffmpeg -y -f concat -safe 0 -i list.txt -i meta.txt [-i cover.jpg] -map 0:a -map_metadata 1 -map_chapters 1 [-map 2 -c:v copy -disposition:v attached_pic] -af loudnorm=I=-18:TP=-1.5:LRA=11 -ar 24000 -c:a aac -b:a 64k -ac 1 -movflags +faststart out.m4b`
  Output path with `.m4b` needs `-f mp4` if ffmpeg rejects the extension.
- [ ] **Step 4: Run** `pytest tests/test_assemble.py -v` — expect PASS.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: m4b assembly and library install"`

---

### Task 7: CLI — prepare and render, first real book

**Files:**
- Create: `e2a/cli.py`, `e2a/__main__.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `main(argv: list[str] | None = None) -> int`
  - `python -m e2a prepare BOOK.epub [--work work] [--models models]`
  - `python -m e2a render BOOK.epub [--work work] [--models models] [--library D:/AudioBookShelf/audiobooks] [--force]`
  - Work dir: `<work>/<slug>/` where slug = lowercase title, non-alphanumerics → `-`.
  - `opening_chapter(meta: BookMeta) -> Chapter` (title `Opening`, text per Global Constraints).

**prepare writes** into the work dir: `plan.txt` (merged with any existing via `merge_plan`), `text/NN-<slug>.txt` per read chapter (one segment per line, exactly what will be spoken after respellings), `metadata.json` preview (from `metadata_json` with empty chapters), `pronunciations.txt` (created with a header comment if absent; never overwritten), `words.txt` (`word  count  sentence`), `clips/<word>.wav` per unusual word (its sentence, respellings applied), `sample.wav` (first ~150 words of the first read chapter over 500 words), and `report.txt`: chapter count, total words, estimated audio hours (150 wpm), estimated render time (audio ÷ 4), skipped chapters with reasons, unlisted spine docs, every `omitted` figure/table by chapter. Finishes by printing the work-dir path and the report summary.

**Missing ISBN / cover:** prepare resolves the ISBN as OPF → `isbn_from_filename` and the cover via `find_cover`, writes the results into the fresh plan's `isbn`/`cover` (cover as `"(from epub)"`/the folder file's path), and `merge_plan` keeps any value the user typed. Whatever is still missing goes at the **top** of `report.txt` (`MISSING: ISBN — add it on the "isbn =" line in plan.txt`) and is printed as the last lines of prepare's output, so the user is asked during the spot check. Render reads `isbn`/`cover` from the plan; a cover path that doesn't exist is an error, a blank one means no cover.

**render**: refuses with a clear message if `plan.txt` is missing ("run prepare first"). Builds chapters → `apply_plan` → applies respellings (shared then per-book) to every segment → prepends `opening_chapter` → `render_chapter` each into `<workdir>/cache/`, printing `Chapter n/N: <title> (ETA hh:mm)` → `install(...)` → prints the m4b path.

- [ ] **Step 1: Write failing tests.** Add a `fake_tts` fixture to `tests/conftest.py` that monkeypatches `e2a.cli.Narrator` with a fake (`sid`, `speed`, `synth` returning 0.1 s of zeros), `e2a.cli.ensure_model` to return `tmp_path`, and `e2a.cli.load_lexicon_words` to return `{"words", "here", "again", "preface", "a"}`.

```python
def test_prepare_then_render(tmp_path, fake_tts):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>Dzogchen words here. Dzogchen again.</p>",
                                "xhtml/i.xhtml": "<p id='i'>Index</p><p>a, 1</p>"},
                     [("Preface", "xhtml/p.xhtml#p", []), ("Index", "xhtml/i.xhtml#i", [])],
                     meta={"title": "Test Book: Sub", "creator": "Ann Author"})
    work, lib = tmp_path / "work", tmp_path / "lib"
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    wd = work / "test-book"            # slug from title, subtitle excluded
    plan = (wd / "plan.txt").read_text(encoding="utf-8")
    assert "read | xhtml/p.xhtml#p | Preface" in plan and "skip | xhtml/i.xhtml#i | Index" in plan
    assert (wd / "pronunciations.txt").exists() and (wd / "report.txt").exists() and "dzogchen" in (wd / "words.txt").read_text()
    (wd / "plan.txt").write_text(plan.replace("| Preface", "| Foreword"), encoding="utf-8")
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    assert "| Foreword" in (wd / "plan.txt").read_text(encoding="utf-8")      # user edit survives re-prepare
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    meta = json.loads((lib / "Ann Author" / "Test Book" / "metadata.json").read_text(encoding="utf-8"))
    assert [c["title"] for c in meta["chapters"]] == ["Opening", "Foreword"]

def test_missing_isbn_and_cover_flagged(tmp_path, fake_tts, capsys):   # Review Focus 2
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>x</p>"}, [("P", "xhtml/p.xhtml#p", [])],
                     meta={"title": "Bare"}, cover=None)
    assert main(["prepare", str(book), "--work", str(tmp_path / "w")]) == 0
    out = capsys.readouterr().out
    report = (tmp_path / "w" / "bare" / "report.txt").read_text(encoding="utf-8")
    assert report.startswith("MISSING: ISBN") and "MISSING: cover" in report and "MISSING: ISBN" in out
    (tmp_path / "w" / "bare" / "plan.txt").write_text(
        (tmp_path / "w" / "bare" / "plan.txt").read_text(encoding="utf-8").replace("isbn =", "isbn = 9780861718535", 1),
        encoding="utf-8")
    assert main(["render", str(book), "--work", str(tmp_path / "w"), "--library", str(tmp_path / "l")]) == 0
    assert json.loads((tmp_path / "l" / "Unknown" / "Bare" / "metadata.json").read_text(encoding="utf-8"))["isbn"] == "9780861718535"

def test_render_without_prepare_fails(tmp_path, fake_tts, capsys):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>x</p>"}, [("P", "xhtml/p.xhtml#p", [])])
    assert main(["render", str(book), "--work", str(tmp_path / "w"), "--library", str(tmp_path / "l")]) == 1
    assert "run prepare first" in capsys.readouterr().err
```

- [ ] **Step 2: Run** `pytest tests/test_cli.py -v` — expect FAIL.
- [ ] **Step 3: Implement** `cli.py` with `argparse`.
- [ ] **Step 4: Run** `pytest -v` — expect all PASS.
- [ ] **Step 5: Commit** `git add -A && git commit -m "feat: prepare and render commands"`
- [ ] **Step 6: Prepare the real book.** Run `python -m e2a prepare "<GARUDA path>"`. Check: `report.txt` lists ~20–32 read chapters, skips Cover/Title/Contents/Index/Bibliography/publisher pages/Copyright, lists `Halftitle`, `Frontmatter01`, `Newsletter` as unlisted, no omitted figures; `grep -E "[A-Za-z][,.;:!?]?[0-9]" work/*/text/*.txt` finds nothing outside the Notes file. Hand the work dir to the user for the spot check (plan, words + clips, sample). **Stop here until the user says go.**
- [ ] **Step 7: Render** after the user's go-ahead: `python -m e2a render "<GARUDA path>"` (run in background, ~2 h). Then confirm `D:/AudioBookShelf/audiobooks/Keith Dowman/The Flight of the Garuda/` holds the m4b, `cover.jpg`, `metadata.json`, and `ffprobe` shows the chapters. Ask the user to scan the library in Audiobookshelf and listen to: the opening, a verse section, a section break, the start of Notes, the Glossary.
- [ ] **Step 8: Commit** any pronunciation fixes the user added to `pronunciations/shared.txt`: `git commit -am "chore: pronunciation fixes from Garuda"`.
