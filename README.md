# e2a: EPUB or PDF to audiobook

e2a turns an EPUB or PDF into an audiobook for [Audiobookshelf](https://www.audiobookshelf.org/), narrated in a voice cloned from a short clip of the author speaking. Alongside the `.m4b` it builds a read-along EPUB3 (Media Overlays), so an app like [Absorb](https://github.com/pounat/absorb) highlights each sentence as it's read.

You drop a book into a folder. A scheduled queue cleans the text, finds a voice clip of the author on YouTube and waits for you to approve it on a local web page, then narrates the book, aligns the text to the audio, and installs both files into your library.

The story behind it: [The Audiobook Nobody Was Going to Narrate](https://frictionlesscode.com/writing/audiobook-pipeline/).

## Read this first

- **Personal use only.** Cloning someone's voice without their consent is fine for your own listening and not okay to share or publish. Don't distribute what this makes.
- **The cloning model is non-commercial.** XTTS v2 is under the [Coqui Public Model License](https://huggingface.co/coqui/XTTS-v2), which allows non-commercial use only. e2a accepts that license for you (`COQUI_TOS_AGREED=1` in `e2a/xtts.py`).
- **It skips books that have a human narrator.** If a library folder already has a real recording of the book, e2a leaves it alone.
- **It's slow without a GPU.** On a 13th-gen i5 with no GPU the cloned voice runs at about 0.7x realtime, so one book takes anywhere from about 8 hours to more than two days. The default Kokoro voice is about 4x realtime.
- **Windows first.** It's built and tested on Windows 11. The scheduled tasks in `scripts/` are Windows-only. The Python code itself isn't Windows-specific, but other platforms are untested.

## What it does

1. **Clean:** EPUB chapters from the table of contents. PDFs lose running headers, page numbers and footnote clutter. Scanned PDFs with no text layer are rejected.
2. **Find a voice:** searches YouTube with [yt-dlp](https://github.com/yt-dlp/yt-dlp) for a talk by the author and cuts a 25-second clip from the stretch with the most continuous speech.
3. **Approve:** the status page plays the clip. Approve it, try the next candidate, paste your own YouTube link, or use the built-in Kokoro voice.
4. **Narrate:** [Coqui XTTS v2](https://github.com/idiap/coqui-ai-TTS) clones the approved voice. Books without one use [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). Full speed at night, throttled during the day. A crash or reboot resumes from cached narration.
5. **Package:** an `.m4b` with chapters, cover and metadata from the book file, written where Audiobookshelf expects it.
6. **Align:** [Storyteller's aligner](https://www.npmjs.com/package/@storyteller-platform/align) (`stalign`) times every sentence against the audio and writes the read-along EPUB3.

### Tibetan and Sanskrit pronunciation

Speech models guess at words like *Dzogchen* and *Rinpoche*, and the guess can change from one chunk to the next. e2a rewrites those words into English respellings before the voice ever sees them, so the same word always sounds the same:

- `pronunciations/tibetan.txt`, `sanskrit.txt` and `shared.txt` hold hand-checked `word = respelling` lines (for example `Dzogchen = zog-chen`).
- Rules handle scholarly spellings that aren't on the lists: Wylie for Tibetan, IAST for accented Sanskrit.
- A book can add its own `pronunciations.txt` in its work folder.

Check how a respelling sounds with `python -m e2a.phonemes "zog-chen"`.

## Setup

You need Python 3.12, [FFmpeg](https://ffmpeg.org/) on `PATH`, and [Node.js](https://nodejs.org/), because the aligner runs through `npx`.

```powershell
python -m venv .venv
.venv\Scripts\pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\pip install -e .[dev]
```

Models download on first use: Kokoro into `models/`, and XTTS (about 1.8 GB) into the Coqui cache.

To run it unattended, register the scheduled tasks. The queue checks the inbox every 15 minutes, and the status page starts at logon:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-queue-task.ps1
```

## Using it

- **Queue:** put an EPUB or PDF in `~\Audiobooks\inbox` (change it with `--root`). Open http://localhost:8765/ to approve voices, pause, skip, change speed, see history, and edit settings.
- **One book by hand:** `e2a prepare book.epub` writes a work folder with an editable `plan.txt`, then `e2a render book.epub` narrates and installs it.
- **Read-along for books you already have:** the Scanner page lists library books that have an EPUB beside the audio and can align them.

### Settings

The Settings page writes `settings.json` in the queue folder: library folders, drop folders, night hours, thread counts and the summary email address.

| Environment variable | What it does |
|---|---|
| `RESEND_API_KEY` | Sends a summary email after each run through [Resend](https://resend.com/). Without it, no email is sent. |
| `E2A_EMAIL_TO` | Default address for those emails. Leave it empty to turn emails off. |

## Tests

```powershell
.venv\Scripts\python -m pytest
```

Slow tests (rendering every pronunciation entry, running the real aligner) are opt-in with `-m slow` and `-m stalign`. A few tests use real books on disk and skip when they're absent.

## How it was built

e2a was built with [Claude Code](https://claude.com/claude-code). Every feature started as a design spec and a plan, and those are in `docs/superpowers/`.

## License

MIT for this code (see `LICENSE`). The models and tools it downloads have their own licenses. Most importantly, XTTS v2 is non-commercial only.
