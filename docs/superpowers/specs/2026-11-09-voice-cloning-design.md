# Each book in its author's voice

## Intent

Every book today is read by the same Kokoro voice (`bm_george`). The owner wants each audiobook read in
**its author's own voice**, cloned from a publicly available recording that `e2a` finds by itself. The
owner first asked for "ebook2audiobook as the engine" because that's where they saw voice cloning; what
they actually want is its cloning, not its book pipeline.

Everything the pipeline already does well stays exactly as it is: EPUB and PDF cleanup, the Tibetan,
Sanskrit and shared respellings, chant-block dropping, capitals handling, `plan.txt`, the render cache,
the unattended queue, night/day modes, the email summary and `status.html`.

This is for the owner's private Audiobookshelf library. It clones real people's voices without their
consent, so nothing it produces is shared or published.

## What a spike already proved (2026-11-09)

- **Engine:** Coqui XTTS v2 (`coqui-tts` 0.28, the model ebook2audiobook uses), on this PC's CPU
  (i5-13400, no NVIDIA GPU, 10 torch threads): **0.70x realtime**, against Kokoro's ~4x. Model load is
  ~9 s once downloaded (~1.8 GB, first run).
- **Voice:** a 25 s clip from a Keith Dowman talk on YouTube cloned well; the owner judged the result
  "pretty good". The clone keeps the speaker's pace: the same 300 words ran 164 s in Dowman's voice vs.
  127 s cloned from George. Budget about **one night per book** (Flight of the Garuda: ~5.5 h audio, ~8 h render).
- The existing respelled text (`zog-chen`) was fed straight to XTTS; respellings work because they are
  plain text rewrites applied before any engine sees the text.
- **Setup snags found:**
  - `coqui-tts` needs the `[codec]` extra, plus `six`.
  - XTTS's `load_audio` uses torchcodec, which needs FFmpeg shared DLLs this PC doesn't have. The spike
    replaced `TTS.tts.models.xtts.load_audio` with a `soundfile` + `torchaudio.functional.resample` loader,
    and that worked.
  - The system `yt-dlp` (2026.02.04, in Program Files) gets HTTP 403 from YouTube. A pip-installed current
    `yt-dlp[default]` with `--js-runtimes node` worked.
- **Lookup lesson:** searching YouTube for "Keith Dowman talk dzogchen" returned mostly *another person
  reading his books aloud* (a "Heal-in: Gift of Love" series). Picking by the author's name alone would
  have cloned the wrong person.

Spike files (throwaway, for reference): the scratchpad `xtts/bench.py`.

## Goals

1. **Per-book cloned voice.** Each book is narrated in a voice cloned from a recording of the book's
   first listed author (`meta.authors[0]`). For a translation that is often the translator, which is fine.
2. **Automatic lookup.** `e2a` searches YouTube for the author, chooses the recording most likely to be
   the author speaking, and cuts a 20–30 s reference clip from speech, skipping the opening minute.
3. **Owner approval, on the status page.** Until the owner trusts the lookup, no book renders in a cloned
   voice they haven't approved. Each book waiting on a voice shows on `status.html` with an audio player
   for the clip, plus where it came from (video title, channel, link) and three buttons:
   - **Approve:** render in this voice.
   - **Try next:** cut a clip from the next-ranked search result.
   - **Use George:** render with Kokoro as today.
4. **Owner override.** A `voice.wav` the owner drops into the book's work folder is used as-is (it still
   needs Approve, but no search runs).
5. **Nothing stalls.** A book waiting for approval stays in the inbox and the queue moves on to other
   books. A book with no usable recording found still waits, with only **Use George** offered
   (plus the override).
6. **Kokoro stays.** It is still the George voice. `python -m e2a.phonemes` still uses it for its
   respelling check, and `unusual_words` still uses its lexicon.

## Non-goals

- Running the ebook2audiobook app. Its own book splitting and cleanup would bypass everything above.
  The work is a second `Narrator` in `e2a/tts.py`.
- GPU support, multi-speaker books, per-character voices, emotion control.
- Sources other than YouTube for now.
- An unattended "auto-approve" mode. That comes later, once the lookup has proven itself; design so it's
  a small change (e.g. a flag that treats the top result as approved), but don't build it.

## Anti-goals

- **Cloning the wrong person** and rendering a whole night's book in it. This is why approval exists.
- **Breaking the respellings or any existing cleanup.**
- **Touching installed George books on its own.** A George book is re-voiced only when the owner drops it
  in the inbox again.
- **A voice change that doesn't take.** If the owner changes or re-picks a voice, every chapter must
  re-render in the new voice, never mixing old cached chapters with new ones.
- **One book's voice trouble blocking the queue.** That covers a search failure, a download 403 or
  no results.
- **Music, an interviewer, or several speakers in the reference clip.**

## How it works (decided)

- **Engine:** `coqui-tts[codec]` (XTTS v2) installed into the project's `.venv`, CPU PyTorch.
  - Load reference audio with `soundfile` rather than torchcodec. No FFmpeg DLLs needed.
  - Download the model once into `models/`, like Kokoro (`COQUI_TOS_AGREED=1`; the Coqui Public Model
    License is non-commercial, which fits a private library).
- **Same chunking path:** XTTS goes through the existing `render_segments` / `render_chapter`, so
  pauses, NFKD accent stripping and the per-chapter WAV cache all carry over.
  - The cache key must include the voice: `"george"`, or the hash of the approved `voice.wav`.
  - Existing George caches stay valid.
- **Sample rate:** XTTS outputs 24 kHz, the same as Kokoro.
- **Threads:** keep `power.THREADS` (night 8 / day 2). Day mode will be much slower with XTTS; that's
  accepted.
  - Update `REALTIME` (the ETA guess) per engine.
- **yt-dlp:** a current `yt-dlp` as a project dependency, called with `--js-runtimes node` (Node is
  installed), not the system copy.
  - ffmpeg (already used by `assemble`) cuts the clip to mono 24 kHz.
- **Metadata narrator:** `"AI (XTTS clone of <author>)"` for cloned books.
  - `queue.AI_PREFIX` currently matches `"AI (Kokoro"` to recognise the tool's own books. It must
    match both, or the hard rule will treat our cloned books as real narrations.
- **Opening line:** the spoken "Narrated by an AI voice." stays.

- **Books already done in George get re-voiced (owner's decision).**
  - A book dropped in the inbox again goes through voice lookup and approval like a new book, even if it is
    installed or half-rendered in George.
  - Once approved, it re-renders fully in the clone and replaces the George copy. That's the existing
    `force=True` install path.
  - The old George cache isn't reused: the voice is in the cache key. **Use George** on such a book reuses
    its George cache as today.
- **Cloned books only start at night (owner's decision).**
  - A book with an approved cloned voice is not picked up outside the night window (`power.NIGHT`,
    22:00–05:00). The queue skips it and takes the next book.
  - George books start any time, as today.
  - A cloned book still rendering when day mode begins carries on at day threads.
- **Back to full threads at 10pm, even mid-chapter (owner's decision).** Today the render switches between
  day and night threads only between chapters. A long chapter started in day mode can then run at 2
  threads well into the night: Flight of the Garuda's last chapter is ~14,700 words.
  - The thread/priority switch must also happen *within* a chapter, checked between chunks, so a render
    goes back to full speed within a minute or two of 22:00.
  - It applies to both engines: torch threads can be changed between chunks; Kokoro's sherpa-onnx engine
    is rebuilt.
  - Output doesn't change: the cache is per chapter, and thread count doesn't change the audio.
- **The `e2a` command line uses the same voice choice (my call).**
  - The voice choice lives in the book's work folder, so `e2a render` uses the approved voice.
  - With no approved voice it uses George and prints that it did. No gate.
- **Reference clip is a fixed window, no speaker separation (my call).**
  - Search ranking prefers solo talks over interviews. **Try next** and the owner's ear catch the rest.
  - Diarization (pyannote etc.) is out: heavy dependencies for something approval already covers.
  - Simple silence trimming is fine.
- **Approval takes effect on the next scheduled queue run, within 15 minutes (my call).** `serve` only
  records the choice; it never starts a run.

## Lookup heuristics (starting point, builder may tune)

- **Search:** `ytsearch10:"<author>" interview` and `ytsearch10:"<author>" talk`. Merge the results.
- **Prefer** the author's name in the channel name, or the title framing them as the speaker
  ("Keith Dowman on ...", "K. Dowman: ...", "interview with ...").
- **Avoid** titles with "reads", "reading", "audiobook", "chapter", "Ep." / "episode" numbering,
  "book review", and channels that repeat many episodes about the author.
- **Duration:** 3–90 minutes.
- **The clip:** start after the first 60 s. Store the ranked list so **Try next** walks it without
  searching again.

The approval step catches what these miss.

## What's left to the builder

- Where the voice step sits in `_one_book` and how a book records its voice state, for example a
  `voice.json` in the work folder holding state, source URL, title, channel and the ranked candidates.
  Constraints:
  - A book whose voice isn't approved is not rendered and not moved out of the inbox.
  - Don't count a book waiting on approval as a try or a failure (`MAX_TRIES`).
- Whether `prepare`'s sample and word clips use the cloned voice. Using it lets the owner hear the
  respellings in the real voice, at a few extra minutes per book.
- The status-page endpoints. `serve` already serves the queue root over `127.0.0.1`, so the clip can be
  served from `work/`, and the POST handlers follow the Pause/Resume pattern.
- Whether the email summary lists books waiting for a voice.
- Tests in the existing style. Mock XTTS and `yt-dlp`; check:
  - cache-key separation
  - the approval states
  - candidate ranking on the Dowman titles above
  - `AI_PREFIX` recognising both narrator forms
