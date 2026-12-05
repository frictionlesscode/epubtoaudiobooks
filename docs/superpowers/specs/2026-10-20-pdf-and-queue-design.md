# PDF books and an unattended queue

## Intent

Today each book is a hands-on job. The owner runs `prepare`, Claude spot-checks it, then the owner
runs `render`. The owner wants to stop thinking about it: drop a book into a folder, and next morning
it's in Audiobookshelf. Some of the owner's books exist only as PDFs, so PDFs must work too.

The spot-check doesn't go away; it becomes optional and comes after the fact. Everything it used to
look at (words list, clips, report) is still written to the book's work folder. When something sounds
wrong, the owner or Claude fixes the pronunciation lists, and a re-render redoes only the chapters
whose words changed.

## Goals

1. **A drop folder.** EPUB and PDF files dropped in `inbox` are converted one at a time, oldest first,
   and installed into Audiobookshelf with no human step.
2. **Night by default, gentle by day.** From 10pm to 5am the job runs at full speed. Outside those
   hours it keeps going, but must not make the owner's apps sluggish. That one symptom is the
   owner's whole complaint about daytime load.
3. **PDF books.** A text PDF becomes an audiobook just as good as an EPUB: real chapters, footnotes
   in a Notes chapter, no page furniture read aloud, and metadata and cover where they can be found.
4. **Leftovers to check.** Each book keeps its review artifacts, and the report says what to check.

## Non-goals

- Scanned PDFs (pictures of pages, no text layer) are out: no OCR. They're detected and failed, with
  a note saying so.
- No UI, no notifications, no web dashboard. Logs and folders only.
- No parallel books: one at a time, always.
- No changes to how EPUBs are read, except the chant rule below, which applies to both formats.

## Anti-goals

- **Reading page furniture:** running headers, footers, page numbers, "Table of Contents", or garbage
  from symbol fonts. Hearing "twelve, Being Guru Rinpoche" between paragraphs would ruin a book.
- **Taking a half-copied file.** A big PDF copied into `inbox` must not be picked up mid-copy.
- **Losing work.** A reboot, crash or sleep mid-book must resume, not start over or leave a broken
  book in Audiobookshelf.
- **Daytime sluggishness.**

## Facts

- The machine is left on overnight; it doesn't need waking.
- The sample PDF is *Being Guru Rinpoche* (James Low, Trafford 2006, 296 pages). It's a typical case:
  - It has a real text layer and no PDF bookmarks.
  - Page 1 is a cover image with no text. Page 6 is a printed "Table of Content" with page numbers.
  - Body text is Palatino 9.6pt. Chapter titles are BellMTBold 18pt, the same as the contents title.
    Sub-section titles are BellMTBold 10pt.
  - Every page has a footer in 8.5pt: the page number and "Being Guru Rinpoche".
  - Footnotes are Palatino 8pt at the bottom of the page (references and URLs).
  - Words are hyphenated across lines ("sur-/rounded"), and there are ligatures (ﬁ).
  - Some pages are a picture plus a one-line caption ("Padmasambhava and his consorts").
  - Each prayer appears three ways:
    1. Tibetan script in XenoTypeTibetanNew. This extracts as control characters.
    2. Phonetic Tibetan in capitals, in ArialRoundedMTBold 8pt (*OG MIN CHOE KYI YING KYI PHO
       DRANG NA*). This is about 8% of the book's text.
    3. An English translation in Baskerville-Italic 11pt.
  - The PDF title metadata is present, but the author is empty. The filename is
    Long download-style names: `Title -- Author, Publisher -- Year -- ... -- isbn13 9781412204637 -- <hash> -- ...`.
- `work_dir()` is keyed by the source file's absolute path. Moving a file changes its work folder, and
  with it the render cache. This design changes that (see "Work folders").

## Decided by the owner

- **Skip the chants.** Tibetan script and the capitals transliteration are not read; only the English
  translation is. This applies to EPUBs too.
- **The morning after:** the book is already in Audiobookshelf, and the spot-check artifacts are in
  its work folder.
- **The hours:** 10pm–5am at full speed; daytime keeps running, gently.
- **The layout below** (folders, every-15-minutes check, chapter fallbacks), as played back.

## Part 1: PDF reading

A new module turns a PDF into the same things an EPUB gives the rest of the pipeline: `BookMeta`, a
list of `Chapter`s (with `Segment`s, `read`/`reason`, `omitted`), the unlisted list (always empty for
a PDF), and cover bytes. From there, plan.txt, pronunciation, words.txt, clips, render and install
all work unchanged. `prepare` and `render` pick the reader by file extension.

**Library:** PyMuPDF (`pymupdf`). It gives per-span font name, size, flags and position, page
images, bookmarks, and page rasterising for covers. It's the one new dependency; nothing in the
stdlib reads PDFs. (Its AGPL licence is fine for this private, personal tool.)

### Text cleanup, per page

1. **Classify spans by font.**
   - Body size = the size with the most characters in the book.
   - A span whose text is mostly control characters or unassigned code points is **dropped**. This is
     how symbol and script fonts like the Tibetan one come out. Drop the whole font for the book
     if most of its text is like that.
2. **Page furniture.** Lines in the top or bottom ~8% of the page whose text repeats on many pages
   (after removing digits) are dropped, as is a line that is just a page number. This covers
   footers like "12 Being Guru Rinpoche".
3. **Footnotes.** Text below body size at the bottom of a body page, after a gap, is a footnote. It
   goes to a Notes chapter at the end, in page order, read like EPUB notes. Superscript reference
   digits in the body are removed.
4. **Paragraphs.** Lines are joined into paragraphs.
   - A paragraph breaks at a vertical gap larger than the usual line spacing, or at a first-line
     indent.
   - End-of-line hyphens are joined when the joined word is in the lexicon or the halves aren't
     both words. "sur-rounded" becomes "surrounded"; "self-aware" keeps its hyphen.
   - Text is NFKC-normalised for ligatures.
   - Paragraphs continue across page breaks.
5. **Verse.** Consecutive short lines in a non-body italic font, like the translated prayers, keep
   their line breaks as pauses, the way EPUB verse does.
6. **Pictures.** A page that is mostly an image is a picture, and so is any image block. Its caption
   line (a short centred line next to the image) is not read; it's listed under "Pictures left out"
   in the report, as for EPUBs.

### Chant blocks (both formats)

A block of two or more consecutive lines that are all in capitals, where most words are not English
words, is a transliterated chant and is dropped. "Not English" uses the existing lexicon check. A
chant line may end with a mantra like "OM AA HUNG BENDZA GURU". The report lists how many chant lines
were dropped per chapter. An all-caps English sentence, such as the small-caps chapter openings in
the sample ("HERE WE SEE THE USUAL STRUCTURE."), is mostly English words, so it stays.

### Chapters, in order of preference

1. **PDF bookmarks**, if there are at least 2. Each bookmark is a chapter starting at its page, at
   the heading on that page that matches the bookmark title, or at the top of the page if none does.
2. **Headings.**
   - A heading candidate is a short line (≤ 12 words) clearly larger than body text, or bold at
     ≥ body size, that starts a block.
   - **With a printed contents page:** a page whose heading is "Contents" or "Table of Content(s)"
     and that holds title + page-number pairs. Then each candidate whose text matches a contents
     entry (case- and punctuation-insensitive) starts a chapter, at any heading level. The contents
     page itself is skipped (reason "contents"). If fewer than half the contents entries are found,
     fall through to the next case.
   - **Without one:** the largest heading size that occurs at least twice starts chapters. Smaller
     headings are read as titles inside chapters, with the usual title pause.
   - For the sample, this gives "Preface", "Introduction: …", "A. First Prayers", "a. The Four
     Reflections", and so on.
3. **Fixed parts.** If neither works, the book is cut into parts of about 4,500 words (about 30
   minutes), each ending at a paragraph break, named "Part 1", "Part 2", …. The report says
   "No chapters found; split into N parts".

Text before the first chapter goes in a "Front matter" chapter. Chapters get the existing skip rules
by title (copyright, contents, index, bibliography, publisher pages…). Chapter ids are
`p<page>#<n>`, so plan.txt still works.

### Metadata and cover

- **Title:** the PDF title metadata, else the long download-style filename's first field, else the
  filename. If the title holds "Title:Subtitle", it's split on the colon.
- **Author:** the PDF author, else the filename's second field before the first comma (e.g.
  "James Low").
- **Year and publisher:** from the filename fields, when it has them.
- **ISBN:** the existing `isbn_from_filename`.
- **The same filename parsing also fills gaps in EPUB metadata**, never replacing what the EPUB says.
- **Cover:**
  1. If page 1 is mostly one image, that image.
  2. Otherwise, page 1 rasterised at ~1000px tall.
  3. A cover image in the folder (existing rule) still wins.

### Scanned PDFs

If fewer than 10% of pages have more than 200 characters of text, the PDF has no text layer. It
fails with the note "scanned PDF (no text layer); OCR is not supported".

### The ebook goes into Audiobookshelf too (both formats)

`install` copies the source EPUB or PDF into the book's library folder next to the m4b, cover and
metadata.json. Audiobookshelf then shows the ebook alongside the audiobook. This applies to manual
`render` runs too, not just the queue. The copy keeps the source's file name, cleaned the same way the
m4b name is. On a re-install it replaces the old copy.

## Part 2: The queue

### Folders

The default root is `~\Audiobooks\` (one `--root` flag), with:

- `inbox\`: the owner drops `.epub` / `.pdf` here. Other files are ignored.
- `done\`: the source file moves here after its audiobook is installed.
- `skipped\`: books Audiobookshelf already has with a real narrator move here, each with a note
  *(Claude's call)*.
- `failed\`: the source file moves here, with `<file name>.txt` giving the reason and the last lines
  of the error.
- `work\`: book work folders, as today.
- `queue.log`: one line per event (picked up, prepared, chapter n/N, installed, failed), with times.

The file stays in `inbox` while it's being worked on, and moves only when finished.

### Work folders *(Claude's call)*

The work folder is keyed by the source **file name**, not its path. The same book then finds the
same work folder (plan.txt, pronunciations.txt, render cache) whether it's run by hand, from
`inbox\` or from `done\`.
- **To re-render after fixing pronunciations:** move the file from `done\` back into `inbox\`. The
  queue sees the same work folder and replaces the library copy. Only changed chapters re-render.
- **Old work folders:** if a folder keyed the old way (by path hash) exists for the file, it's used,
  so Garuda keeps its cache.
- **Two editions with the same file name** share a work folder. That's rare; rename one.

### The command

`e2a queue [--root DIR] [--library DIR]` processes the inbox until it's empty, then exits.

1. **One at a time.** It takes an exclusive lock file (`queue.lock`, holding its PID). If another live
   queue holds the lock, it exits at once with no output. A lock whose PID is gone is stale and is
   taken over.
2. **Stable files only.** A file is taken only once its size and modified time haven't changed for
   2 minutes and it can be opened for exclusive read. Otherwise it's skipped this time.
3. **Order.** First dropped, first done: oldest file **creation** time first *(Claude's call; a copy
   keeps the modified time from the original, so a 2019 download would jump the queue)*.
4. **Already in Audiobookshelf? Replace it, unless a real narrator reads it** (owner's rule). Before
   any work, the book's metadata is read, and the library is searched for folders whose name matches
   the title. The match ignores case, punctuation and any subtitle after ":" or " - ", and covers any
   author folder and any depth, since the owner's library files the same author under several
   spellings.
   - **A matching folder with audio this tool didn't make** (its `metadata.json` narrators don't
     start with "AI (Kokoro", or there's no `metadata.json`) is a real narrator's recording. The book
     is skipped: the file moves to `skipped\` with a note naming that folder. No rendering happens,
     and the human recording is never touched.
   - **Only AI recordings match** (ours, from any earlier run or file): the book renders and
     replaces the copy at its own library folder (`--force`). It's a re-render, a resume after a
     crash, or a newer source for the same book.
   - **An AI copy in a different folder** (say, an older author spelling) is left alone, and the
     report names it so the owner can delete the duplicate in Audiobookshelf.
5. **Per book:** `prepare`, then `render`.
   - A missing ISBN or cover is not an error unattended; the report already lists it.
6. **A bad book** (a broken file, a scanned PDF, an EPUB/PDF error, an ffmpeg error on that book)
   moves to `failed\` with its note, and the queue continues with the next file. One bad book never
   blocks the rest.
7. **A broken setup** (library folder missing, ffmpeg not found, the voice model can't be
   downloaded, the disk is full) is not the book's fault *(Claude's call)*. The file stays in
   `inbox\`, the problem goes in `queue.log`, and the queue exits, so the next 15-minute run tries
   again. These are checked once before each book starts (library writable, ffmpeg runs, model
   present or downloadable, a few GB free). An `OSError` about disk space during a run is treated
   the same way.

### Night and day

- **Night, 22:00–05:00 local:** 8 TTS threads, normal priority.
- **Day:** 2 TTS threads and below-normal Windows process priority (`SetPriorityClass`, via
  `ctypes`), so anything interactive wins the CPU.
- The mode is re-checked **between chapters**. When it changes, the narrator is rebuilt with the new
  thread count and the priority is switched. A long book just carries on across the boundary.
- `prepare`'s clip and sample rendering uses the same mode.
- The hours are constants with `--night 22-5` as the one override. No config file.

### Scheduling

- A Windows Task Scheduler task runs `e2a queue` every 15 minutes. It's set to "run only when the
  owner is logged on", so no stored password is needed.
- The owner stays logged on overnight (confirmed).
- While a book is in progress, the queue keeps Windows awake (`SetThreadExecutionState`, via `ctypes`).
  It releases this when it exits, so the PC sleeps normally once the inbox is empty (owner approved).
- The lock makes overlapping triggers harmless.
- After a reboot, the next trigger resumes the book in the inbox. `prepare` re-runs (cheap, and it
  keeps plan.txt), and `render` reuses cached chapters.
- The task is created by a small `scripts/install-queue-task.ps1`. Claude runs it only with the
  owner's OK.

### The report, unattended

`report.txt` gets three new lines:

1. Where chapters came from (bookmarks / headings + contents page / headings / fixed parts).
2. How many chant lines and furniture lines were dropped.

The existing "Bring any that sound wrong to Claude" line stays. The morning check is optional:
read the reader rows in words.txt and play their clips.

## Testing

- **PDF reading** is tested with small PDFs built inside the tests with PyMuPDF. The cases:
  - running footers
  - a symbol-font span
  - footnotes
  - hyphenation across lines and pages
  - verse
  - a contents page
  - bookmarks
  - no headings, leading to fixed parts
  - an image page with a caption
  - a scanned (textless) PDF
- **Chant rule:** caps transliteration is dropped, caps English is kept, in both PDF and EPUB.
- **Queue:**
  - the lock: a live PID blocks, a stale one is taken over
  - a file that is still growing is skipped
  - oldest first
  - failure goes to `failed\` with a note, and the queue continues
  - success goes to `done\`
  - a title with a human-narrated copy anywhere in the library (any author spelling) is skipped to
    `skipped\`; a title with only AI copies is re-rendered and replaced
  - the source EPUB/PDF lands in the library folder next to the m4b, and is replaced on re-install
  - the mode switches between chapters (with an injectable clock)
- **Acceptance:** *Being Guru Rinpoche* prepares with chapters matching its contents page, no footer
  or Tibetan-script text in `text/*.txt`, no capitals transliteration, and footnotes in Notes. The
  owner reads the chapter list and a few text files, then it renders through the queue overnight
  and appears in Audiobookshelf.

## Left to the builder

- The exact thresholds (margins, gap sizes, "clearly larger" for headings), tuned on the sample and
  the test PDFs.
- How the PDF module is split internally.
- The log line format.
