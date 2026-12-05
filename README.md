# e2a: EPUB or PDF to audiobook

e2a turns an EPUB or PDF into an audiobook for [Audiobookshelf](https://www.audiobookshelf.org/), narrated in a voice cloned from a short clip of the author speaking. Alongside the `.m4b` it builds a read-along EPUB3 (Media Overlays), so an app like [Absorb](https://github.com/pounat/absorb) highlights each sentence as it's read.

You drop a book into a folder. A scheduled queue cleans the text, finds a voice clip of the author on YouTube and waits for you to approve it on a local web page, then narrates the book, aligns the text to the audio, and installs both files into your library.

The story behind it: [The Audiobook Nobody Was Going to Narrate](https://frictionlesscode.com/writing/audiobook-pipeline/).

> **For personal use only.** Use it on books you own, for your own listening, and never share or sell what it makes. See [Legal and personal use](#legal-and-personal-use) before you run it.

## See it working

<table>
<tr>
<td width="62%" valign="top"><img src="docs/media/queue.gif" alt="The e2a queue page: a book waits for voice approval, then narrates chapter by chapter, then installs with read-along"></td>
<td width="38%" valign="top"><img src="docs/media/absorb-readalong.gif" alt="Absorb on Android highlighting each sentence of the book as the narration reaches it"></td>
</tr>
<tr>
<td valign="top"><b>The queue page</b>, sped up. A book waits for you to approve its voice clip, narrates 23 chapters over about two and a half days, then installs with read-along.</td>
<td valign="top"><b>Read-along in Absorb.</b> The finished EPUB3 highlights each sentence as the cloned voice reads it.</td>
</tr>
</table>

<img src="docs/media/scanner.png" alt="The scanner page listing audiobooks that have read-along and books that have an EPUB ready to align" width="720">

*The scanner page finds audiobooks in your library that already have an EPUB next to them and can add read-along to them, including ones read by human narrators.*

## Read this first

- **It's slow without a GPU.** On a 13th-gen i5 with no GPU the cloned voice runs at about 0.7x realtime, so one book takes anywhere from about 8 hours to more than two days. The built-in Kokoro voice is about 4x realtime.
- **It skips books that have a human narrator.** If a library folder already has a real recording of the book, e2a leaves it alone. It's meant for books nobody has recorded.
- **Windows first.** It's built and tested on Windows 11. The scheduled tasks in `scripts/` are Windows-only. The Python code itself isn't Windows-specific, but other platforms are untested.

## What it does

1. **Clean:** EPUB chapters come from the table of contents. PDFs lose running headers, page numbers and footnote clutter. Scanned PDFs with no text layer are rejected.
2. **Find a voice:** searches YouTube with [yt-dlp](https://github.com/yt-dlp/yt-dlp) for a talk by the author and cuts a 25-second clip from the stretch with the most continuous speech.
3. **Approve:** the status page plays the clip. Approve it, try the next candidate, paste your own YouTube link, or use the built-in Kokoro voice.
4. **Narrate:** [Coqui XTTS v2](https://github.com/idiap/coqui-ai-TTS) clones the approved voice. Books without one use [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx). It runs at full speed at night and throttles itself during the day. A crash or reboot resumes from cached narration.
5. **Package:** builds an `.m4b` with chapters, cover and metadata taken from the book file, written where Audiobookshelf expects it.
6. **Align:** [Storyteller's aligner](https://www.npmjs.com/package/@storyteller-platform/align) (`stalign`) times every sentence against the audio and writes the read-along EPUB3.

### Tibetan and Sanskrit pronunciation

Speech models guess at words like *Dzogchen* and *Rinpoche*, and the guess can change from one chunk to the next. e2a rewrites those words into English respellings before the voice ever sees them, so the same word always sounds the same.

- [`pronunciations/tibetan.txt`](pronunciations/tibetan.txt) and [`sanskrit.txt`](pronunciations/sanskrit.txt) hold hand-checked `word = respelling` lines, about 110 Tibetan and 170 Sanskrit terms, for example `Dzogchen = zog-chen` and `Rinpoche = rin-poh-shay`.
- Rules handle scholarly spellings that aren't on the lists: Wylie for Tibetan, IAST for accented Sanskrit.
- The target is how a Western Dharma teacher says the word, not native pronunciation.

**To add or fix a word:**

1. Check how a respelling sounds: `python -m e2a.phonemes "zog-chen"`. Hyphenate every syllable so each keeps its full vowel.
2. Add a line such as `Dzogchen = zog-chen` to `pronunciations/tibetan.txt` or `sanskrit.txt` (or `shared.txt` for anything else). Every future book picks it up.
3. For a word that only matters in one book, put the line in that book's `pronunciations.txt` in its work folder instead.
4. Re-render the book. Only the chapters containing changed words are narrated again.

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

- **Queue:** put an EPUB or PDF in `~\Audiobooks\inbox` (change it with `--root`). Open http://localhost:8765/ to approve voices, pause, skip, change speed, see history and edit settings. The page only accepts connections from your own PC.
- **One book by hand:** `e2a prepare book.epub` writes a work folder with an editable `plan.txt`, then `e2a render book.epub` narrates and installs it.
- **Read-along for books you already have:** the Scanner page lists library books that have an EPUB beside the audio and can align them.

### Settings

The Settings page writes `settings.json` in the queue folder: library folders, drop folders, night hours, thread counts and the summary email address.

| Environment variable | What it does |
|---|---|
| `RESEND_API_KEY` | Sends a summary email after each run through [Resend](https://resend.com/). Without it, no email is sent. |
| `E2A_EMAIL_TO` | Default address for those emails. Leave it empty to turn emails off. |

## Legal and personal use

e2a is a tool for making audiobooks of books you already own, for yourself. To stay on the right side of the law and of the people whose work and voices you use:

- **Use books you own.** Only convert EPUBs and PDFs you bought or otherwise have the right to read. Making an audio copy for your own listening is one thing. Sharing it is distributing someone else's copyrighted work.
- **Keep everything private.** Don't upload, share, sell or publish the audiobooks, the read-along EPUBs or the voice clips. Your own Audiobookshelf library, used by you, is the intended use.
- **Cloned voices belong to real people.** e2a clones an author's voice from a public recording without their permission. That's acceptable only for private listening. Never use a cloned voice to make someone appear to say something, to impersonate them, or for anything public or commercial. Some places have laws protecting a person's voice and likeness.
- **The voice model is non-commercial.** XTTS v2 is released under the [Coqui Public Model License](https://huggingface.co/coqui/XTTS-v2), which allows non-commercial use only. e2a sets `COQUI_TOS_AGREED=1`, so running it means you accept that license.
- **YouTube's terms apply.** e2a uses yt-dlp to download a short audio clip. Downloading may be restricted by YouTube's Terms of Service where you live, so that's your call to make.
- **Other licenses.** PDF reading uses [PyMuPDF](https://github.com/pymupdf/PyMuPDF), which is AGPL-3.0. That doesn't affect personal use, but it matters if you ever turn e2a into a hosted service.

This isn't legal advice. If you're unsure whether something is allowed where you live, don't do it.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

Slow tests (rendering every pronunciation entry, running the real aligner) are opt-in with `-m slow` and `-m stalign`. A few tests use real books on disk and skip when they're absent.

## How it was built

e2a was built with [Claude Code](https://claude.com/claude-code) in about six weeks. Every feature started as a design spec and a plan, and they're all in [`docs/`](docs/README.md), kept as written.

## License

MIT for this code (see `LICENSE`). The models and tools it downloads have their own licenses. Most importantly, XTTS v2 is non-commercial only. See [Legal and personal use](#legal-and-personal-use).
