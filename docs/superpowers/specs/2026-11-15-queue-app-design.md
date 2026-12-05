# Queue app: controls, speed switch, settings, history, help, library scanner

Owner said "Ok build" on 2026-11-15 after the playback below. Branch `feat/queue-app`, cut from `feat/read-along`
(the scanner needs the aligner). The running queue is not touched; merging is the owner's call, between books.

## Why
The status page at http://127.0.0.1:8765/ only has Pause/Resume and the voice buttons. The owner wants it to be the
app: control the queue, run full speed when they know they won't use the PC, configure it without editing the
command line, see a real history, and find library books that can still get a read-along EPUB.

## What gets built
1. **Queue controls** (queue page): Run now (starts the scheduled task, shown when idle and not paused), Skip
   current book (kills the run's process tree, moves the book to skipped/ with "you skipped it"), Retry (failed/ or
   skipped/ back to the inbox), Move up (Waiting order, kept in `order.txt`), Pause/Resume now suspend the whole
   process tree (stalign's node, ffmpeg), not just Python.
2. **Speed switch** beside the current book: Auto / Full speed / Gentle. An override lasts until the next scheduled
   day/night switch, then Auto again, so a forgotten Full speed can't run all next morning. The renderer already
   re-checks the mode between chunks, so it takes effect mid-book. Stored in `speed.json`.
3. **Settings page** (`settings.json` in the queue folder): library folders (first one gets new books; all are
   checked for a real narrator and scanned), drop folders (watched; books dropped there are moved into the inbox),
   night start/end hours, threads for night and day, the email address. Command-line flags still override.
4. **History page**: one row per finished run (book, result, when, how long, details), newest first, with a filter.
5. **Help page**: how the queue, modes, buttons, folders and scanner work.
6. **Scanner page**: every audiobook folder in the library folders, grouped: Has read-along / Has an EPUB (Align,
   Align all) / Needs an EPUB (upload; the EPUB goes into the book's folder and alignment is queued). Alignment
   never touches the audio; it replaces the folder's plain EPUB with the narrated one. Multi-file books are aligned
   against their files in name order. Align jobs run before the next inbox book (they take minutes).

## Calls I made (owner can overrule)
- Both kinds of "monitored folders": drop folders and library folders.
- The server port and the queue folder stay command-line/fixed: changing them needs the scheduled tasks re-made.
- No per-book durations on the scanner: probing every file of 200+ books on each page load is too slow.
- Every POST must come from the page itself (Origin/Host check): any website could otherwise post to
  127.0.0.1:8765 and, through Settings, point a drop folder at the owner's Documents.
- Skip kills the run; the book's work folder stays, so Retry resumes from cached narration.
- An align job is removed when it starts; a crash mid-alignment means clicking Align again.
- Flagging AI books with incomplete narration waits for the separate narration fix.

## Not now
Remote access, accounts, editing book metadata, a configurable queue folder, the narration-skip fix.
