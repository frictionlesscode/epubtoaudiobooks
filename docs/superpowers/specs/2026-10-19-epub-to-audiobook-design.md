# EPUB → Audiobook for Audiobookshelf — Design

Date: 2026-10-19
Status: draft, awaiting approval

## Intent

Turn an EPUB the user owns into a good-sounding, well-chaptered audiobook that drops straight into
their local Audiobookshelf library with correct metadata and cover. Personal tool, one book at a
time, with a short human spot check before the long narration starts. Quality matters more than
speed.

First book: *The Flight of the Garuda: The Dzogchen Tradition of Tibetan Buddhism*, Keith Dowman
(Wisdom Publications), at
`D:\Books\The Flight of the Garuda_ The Dzogchen Tradition of Tibetan Buddhism (eng)\The Flight of the Garuda_ The Dzogchen Tradition of Tibetan Buddhism - Keith Dowman.epub`.
The user's `D:\Books` folder holds many more EPUBs, much of it spiritual / Buddhist non-fiction.

## Goals

- **Natural voice.** Kokoro v1.0 (sherpa-onnx `kokoro-multi-lang-v1_0`, fp32), speaker
  **`bm_george` (sid 26)**, chosen by the user by ear from 18 samples of this book's text
  (10 Supertonic 3, 8 Kokoro). Runs locally on CPU.
- **Good chapters.** One audiobook chapter per table-of-contents entry, not per XHTML file.
- **Metadata captured** from the EPUB and delivered in a form Audiobookshelf reads.
- **Images handled sensibly** — never read out as "image" or alt-text noise.
- **Footnotes not interrupting the listen.**
- **Tibetan/Sanskrit terms recognizable** ("close enough that I recognize it", not scholarly).

## Non-goals

- Batch / unattended conversion of the whole library.
- GPU acceleration, cloud TTS, or paid APIs. (User moved off Google Cloud TTS in Driftwell;
  ElevenLabs is reserved for cloning.)
- Using the Mac M1 Pro. The Windows PC is enough.
- Scholarly pronunciation of Tibetan/Sanskrit.
- Multiple voices (e.g., different narrator for verse or quotes).
- A GUI. A command line plus a review report is enough.
- Formats other than EPUB (the `D:\Books` folder also has .mobi/.pdf; out of scope).

## Anti-goals (would be failure even if it "works")

- Narration reading footnote reference numbers ("Kuntu Zangpo seventy").
- Reading decorative images, alt text ("image"), page numbers, or the table of contents aloud.
- Chapters that are whole XHTML files (6 giant chapters) instead of the real TOC structure.
- A robotic or clipped delivery, including verse lines run together with no pause.
- Silent truncation or skipped text with no indication.

## Constraints

- **Machine:** Windows 11, 13th-gen Intel, 16 logical cores, weak GPU. Python 3.12 and ffmpeg
  (gyan.dev essentials build, 2024-10) are installed.
- **Measured speed (spike, 2026-10-19):** Kokoro fp32 via sherpa-onnx 1.13.8 Python,
  `num_threads=8`, ran at **~4.1× realtime** on this PC. A ~9 h book ≈ ~2 h of rendering.
- **Audiobookshelf** runs locally on this PC (Windows app, `%LOCALAPPDATA%\Programs\Audiobookshelf`).
  Its single book library folder is **`D:/AudioBookShelf/audiobooks`**, laid out
  `Author/Title/<file>` with sidecar `cover.jpg` and `metadata.json`. 172 existing items are
  single `.m4b` files.
- Kokoro model is Apache-2.0; personal use, no distribution concerns.

## What the user decided

1. **Voice:** Kokoro `bm_george`. Default speed for now; speed must be adjustable per book.
2. **Footnotes:** reference numbers stripped from narration. Note text read as a single
   **"Notes"** chapter near the end of the book.
3. **What gets narrated** (default, user accepted):
   - Read: Preface(s), Technical Note, all main text, Notes, Glossary (as its own chapter after
     Notes), About the Author.
   - Skip: Cover, Half-title, Title, Copyright, Dedication-free front matter that's just boilerplate,
     Table of Contents, Index, Bibliography, publisher ads/newsletter ("About Wisdom Publications",
     "Also Available from…").
   - Dedication: *builder's call* — short; read it if it's real text.
4. **Workflow:** one book at a time, with a spot-check step before the long render.
5. **Pronunciation:** "close enough." Strip diacritics; let the user fix bad words via respelling.
6. **Output destination:** directly into the Audiobookshelf library folder.

## How it works

Two commands (names are the builder's call), in this order:

### 1. Prepare (fast, seconds to a minute)

Parse the EPUB and write a **review folder** for the book containing:

- **The plan**: an ordered chapter list (title, source file + anchor range, word count,
  estimated minutes, *read* or *skip* with the reason). The user can flip read/skip and rename
  chapters by editing this plan file before rendering. Plain text or YAML/JSON — builder's call,
  but it must be hand-editable.
- **The cleaned narration text** per chapter, exactly as it will be spoken, so the user can skim it.
- **Metadata** that will be written (title, subtitle, author, narrator, publisher, year,
  description as plain text, genres, ISBN, language).
- **Unusual-words list**: words not found in a normal English dictionary / Kokoro's lexicon,
  ranked by frequency, each with a short rendered audio clip of the word in a sentence from the
  book.
- **A ~1-minute voice sample** from the book's opening real chapter, in the chosen voice and speed.
- **A per-book pronunciation file** (see below), empty to start, with the shared file applied
  underneath it.

The user spot checks, edits the plan / pronunciation file if needed, and reruns prepare to
regenerate the clips if they changed pronunciations.

**Source of truth (Claude's call):** the EPUB is always the source of the text. The user edits
only two things: the **plan** (read/skip, chapter names) and the **pronunciation files**. The
cleaned-text files are generated previews; they get overwritten and nobody edits them. Rerunning
prepare **keeps the existing plan's edits** (matching chapters by source anchor) and only fills
in new or changed entries. Render rebuilds text from the EPUB, then applies the plan and
pronunciations at render time. The per-chapter cache key is the final spoken text after
pronunciation substitution, plus voice and speed.

### 2. Render (long, ~2 h per 9 h book)

Narrate every *read* chapter, then assemble the `.m4b` and write it into the library.

- Must survive interruption: per-chapter (or per-chunk) audio is cached on disk and a rerun
  resumes rather than starting over. A change to a chapter's text, voice, speed, or
  pronunciation invalidates that chapter's cached audio.
- Progress shown as chapter n of N with an ETA.

## Text extraction rules

- **Chapter boundaries come from the EPUB navigation** (EPUB3 `nav.xhtml`, falling back to
  `toc.ncx`), resolving `file#anchor` targets. One XHTML file can hold several chapters
  (this book: `Chapter03.xhtml` holds the Flight of the Garuda introduction and text); one chapter
  can also span files. Text belongs to the TOC entry whose anchor precedes it in spine order.
- **Nested TOC → flat chapter names**: child entries get the parent's title as prefix when the
  child title alone is ambiguous, e.g. "The Flight of the Garuda — Introduction". Parent entries
  with no text of their own before their first child are dropped (no empty chapters).
  Exact naming rule: builder's call; the user can rename in the plan.
- **Footnote references**: remove `<a>` links into the notes file (`Notes.xhtml#en57` pattern),
  plus `<sup>` note markers. Generalize: any link whose target is a note/endnote section, and
  EPUB3 `epub:type="noteref"`.
- **Notes chapter**: the notes file is read as one chapter. Each note is introduced by its number
  ("Note 57.") so a listener can map it back. Notes include Wylie transliteration and diacritics;
  apply the same cleanup. Notes grouped under per-part headings in the source should keep those
  headings spoken.
- **Page-break markers** (`epub:type="pagebreak"` spans with page numbers) are dropped.
- **Images**:
  - Decorative (rule lines, ornaments, logos — tiny or extreme aspect ratio, or `alt` empty /
    literally "image"): ignored, except a centered ornament between paragraphs
    (`<p class="image">` here) becomes a section-break pause (~1.5 s).
  - The cover is used as cover art only.
  - **Real figures / diagrams / charts** (none in this book, but future books will have them):
    never narrate alt text like "image". If there is a meaningful caption or `<figcaption>`, read
    "Figure: <caption>." If there is meaningful alt text, read that. Otherwise skip silently and
    **list it in the review report** so the user knows something visual was omitted.
    Describing images with a vision model is out of scope for v1 (see "Later").
- **Tables**: none in this book. Small tables are read row by row ("Header: value; …"); large
  ones are skipped with a short spoken note ("A table follows in the print edition; it is
  omitted here.") and flagged in the report. Builder's call on the threshold.
- **Verse / poetry**: line breaks (`<br>`, or one `<p>` per line as in this book's verse) become
  short pauses (~0.45 s worked well in the spike); stanza breaks longer (~0.9 s).
- **Headings**: each chapter starts by speaking its title, followed by a pause.
- **Diacritics**: Unicode NFKD + strip combining marks (HŪṂ → HUM, Avalokiteśvara →
  Avalokitesvara) — validated in the spike.
- Em dashes, ellipses, smart quotes, and parenthetical dates ("Khyentse Wangpo (1820–92)")
  should come out naturally; date ranges like "1820–92" should be read as "1820 to 1892" or left
  in a form Kokoro reads well — builder verifies by ear in the sample.

## Pronunciation fixes

- A plain-text respelling list, one `word = respelling` per line, case-insensitive whole-word
  match, applied after diacritic stripping (e.g. `Dzogchen = Dzog-chen`).
- Two layers: a **shared** file reused across books (Buddhist/Tibetan terms recur in the user's
  library) and an optional **per-book** file that overrides it.
- **No fixes exist yet** (Driftwell has no respelling list). The shared file starts empty and lives
  in the project (e.g. `pronunciations/shared.txt`, Claude's call). It fills up from the user's
  spot checks. The first book is how it gets seeded.
- Kokoro also accepts phoneme input via its lexicon; respelling is the user-facing mechanism.
  Whether to also allow phonemes is the builder's call.

## Audio and output

- Kokoro emits 24 kHz mono. Encode to AAC in `.m4b`, mono, ~64 kbps (builder's call within
  speech-appropriate range), loudness-normalized consistently across chapters.
- **Opening:** spoken intro "The Flight of the Garuda: The Dzogchen Tradition of Tibetan
  Buddhism, by Keith Dowman. Narrated by an AI voice." as its own short first chapter or the
  head of the first one — builder's call.
- Pauses: ~2 s between chapters; section break ~1.5 s; paragraph ~0.6–0.9 s; verse line ~0.45 s.
  Treat these as tunable defaults.
- **Chapters** embedded in the m4b (ffmpeg metadata chapters) with the plan's names.
- **Embedded tags:** title, album, artist/album_artist = author, composer/narrator = "AI (Kokoro
  bm_george)", date/year, genre, publisher, description/comment, language, cover art.
- **Sidecars:** `cover.jpg` and an Audiobookshelf-format `metadata.json` (title, subtitle,
  authors, narrators, publisher, publishedYear, description, isbn, language, genres/tags,
  chapters). Schema as ABS writes it (copied from
  `D:/AudioBookShelf/audiobooks/Adyashanti/Spontaneous Awakening/metadata.json`):
  `tags[]`, `chapters[{start, end, title, id}]` (seconds, float), `title`, `subtitle`,
  `authors[]`, `narrators[]`, `series[]`, `genres[]`, `publishedYear` (string), `publishedDate`,
  `publisher`, `description`, `isbn`, `asin`, `language`, `explicit`, `abridged`.
- **Location:** `D:/AudioBookShelf/audiobooks/<Author>/<Title>/<Title>.m4b`. Title folder uses the
  main title without the subtitle ("The Flight of the Garuda"); subtitle goes in metadata.
  Sanitize characters illegal in Windows paths.
- Never overwrite an existing book folder silently: if the target exists, stop and tell the user
  (or require an explicit flag).
- After writing, triggering an Audiobookshelf library scan via its API is nice-to-have; the
  watcher or a manual scan is acceptable.

## Metadata mapping (from this book's OPF)

| EPUB OPF | Audiobook |
|---|---|
| `dc:title` "The Flight of the Garuda: The Dzogchen Tradition of Tibetan Buddhism" | title "The Flight of the Garuda", subtitle "The Dzogchen Tradition of Tibetan Buddhism" (split on first ": ") |
| `dc:creator` (role aut) Keith Dowman | author |
| `dc:publisher` Wisdom Publications | publisher |
| `dc:date` 2012-08-18 | publishedYear 2012 |
| `dc:description` (HTML) | description, HTML converted to plain text |
| `dc:identifier` isbn:9780861718535 | isbn |
| `dc:language` en | language |
| `dc:subject` ×9 | genres/tags; drop junk like "Published:" |
| cover (`meta name="cover"`) `images/cover.jpg` | embedded cover + cover.jpg |
| — | narrator "AI (Kokoro bm_george)" |

Ignore calibre-specific identifiers and `calibre_bookmarks.txt`.

## Tech choices (Claude's calls, user may override)

- **Python 3.12** on the Windows PC, in a project venv.
- **sherpa-onnx** (pip, 1.13.8 verified) for Kokoro — same library Driftwell uses, so the
  user's existing knowledge carries over. Model files downloaded from the k2-fsa `tts-models`
  GitHub release (`kokoro-multi-lang-v1_0.tar.bz2`, 333 MB) on first run, not committed.
  Lexicons `lexicon-us-en.txt,lexicon-gb-en.txt` and `espeak-ng-data` as in the spike.
- An EPUB/HTML parser (e.g. ebooklib or plain zipfile + an HTML parser) — builder's call.
- **ffmpeg** (already installed) for encoding, chapters, tags, cover.
- Engine kept behind a small seam only to the extent that a voice/speed change is a config
  value; no multi-engine abstraction.

## Left to the builder

- Command names, file layout of the project and of the review folder.
- Exact text chunking for TTS (sentence/paragraph sizing that Kokoro handles well).
- Exact pause lengths and loudness target, within the defaults above.
- Thresholds for "decorative image" and "large table".
- How unusual words are detected.
- Testing approach (but the text-extraction rules above — footnote stripping, TOC anchor
  splitting, skip rules, diacritics, pronunciation substitution — need automated checks, using
  this book as a fixture where possible).

## Verification for the first book

- Chapter list in ABS matches the book's TOC sensibly (~25 chapters, no empties, no Index/ads).
- Search the narration text for digits glued to words (`[A-Za-z][0-9]+`) — none in main text.
- Listen: opening, a verse section, a section break, the start of Notes, the Glossary.
- ABS shows title, subtitle, author, narrator, publisher, year, description, genres, ISBN, cover.

## Later (not v1)

- Describing real figures/charts with a vision model (e.g. Claude) when a book has them — the
  report flags them in v1 so the need is visible.
- Mac M1 Pro support (Kokoro runs there too; no reason to need it now).
- MOBI/PDF input via calibre conversion to EPUB first.
