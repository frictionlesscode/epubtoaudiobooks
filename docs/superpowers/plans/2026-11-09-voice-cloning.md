# Voice Cloning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Narrate each book in its author's own voice, cloned with XTTS v2 from a YouTube recording that `e2a` finds and the owner approves on the status page.

**Architecture:**
- A second narrator (`CloneNarrator`, `e2a/xtts.py`) plugs into the existing `render_segments` / `render_chapter` path, so cleanup, respellings and the per-chapter cache stay as they are.
- `e2a/voice.py` owns the lookup and the per-book `voice.json` state.
- The queue gates on that state.
- `status.html` plus `serve` give the owner Approve / Try next / Use George.
- Render switches day/night threads between chunks instead of between chapters.

**Tech Stack:** Python 3.12, `coqui-tts[codec]` 0.28 (XTTS v2) on CPU PyTorch, `yt-dlp[default]` (Python API), ffmpeg, existing sherpa-onnx Kokoro, pytest.

**Spec:** `docs/superpowers/specs/2026-11-09-voice-cloning-design.md`

**Prerequisite:** the Pause/Resume work currently uncommitted on `fix/queue-killer-books` (`serve`, `set_paused`, `power.freeze`) is committed or merged first. This plan builds on `serve`. Work on a new branch `feat/voice-clone` from there.

## Global Constraints

- **Dependencies:** add `coqui-tts[codec]==0.28.0`, `six`, `yt-dlp[default]` to `pyproject.toml`.
  - Torch is CPU-only: install it first with `pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu`. Note this in a comment next to the dependency list.
- **XTTS environment:** set `COQUI_TOS_AGREED=1` before importing TTS. Store the XTTS model under `models/` (set `TTS_HOME` to the models dir); it downloads once (~1.8 GB).
- **Audio loading:** reference audio is loaded with `soundfile` + `torchaudio.functional.resample`, by replacing `TTS.tts.models.xtts.load_audio`. torchcodec needs FFmpeg DLLs that aren't on this PC.
- **Sample rate:** 24 kHz for both engines (`tts.SAMPLE_RATE`).
- **George is unchanged:** Kokoro `sid=26` and its cache keys must not change, so existing George caches stay valid.
- **Clone cache identity:** a cloned voice's cache identity is `"xtts:" + sha256(voice.wav bytes)[:16]`.
- **Night window and threads:** `power.NIGHT` = 22:00–05:00, `power.THREADS` = night 8 / day 2. Unchanged.
- **yt-dlp:** use the Python API with the Node JS runtime (the API equivalent of `--js-runtimes node`). Never the system `yt-dlp.exe`.
- **Reference clip:** starts 60 s in, 25 s long, mono 24 kHz WAV, saved as `<work dir>/voice.wav`.
- **Narrator metadata:** `"AI (XTTS clone of <author>)"` for cloned books, `"AI (Kokoro bm_george)"` for George. `queue.AI_PREFIX` recognises both.
- **Opening line:** the spoken opening "…Narrated by an AI voice." is unchanged.
- **serve:** stays bound to `127.0.0.1`.

## Review Focus

1. **The lookup fails** (no network, yt-dlp 403, no results). The book gets state `none` with the error saved, and waits with only **Use George** offered. The queue goes on to the next book. Test in Task 5.
2. **The owner replaces `voice.wav` after approving it.** The state goes back to `pending`, and the next render must not reuse cached chapters from the old voice. Test in Task 3.
3. **A book with no author in its metadata.** No search runs, the state is `none`, and **Use George** works. Test in Task 3.
4. **The source file leaves the inbox while its voice is waiting** (the owner deletes or moves it). The status page stops listing it. Test in Task 6.
5. **A forged or stale POST** (unknown work folder name, `..`, unknown action). It is rejected with nothing changed on disk. Test in Task 6.

---

### Task 1: XTTS narrator

**Files:**
- Create: `e2a/xtts.py`
- Modify: `e2a/tts.py` (move the NFKD accent strip in `Narrator.synth` into `plain(text: str) -> str`, reused by both)
- Modify: `pyproject.toml`
- Test: `tests/test_xtts.py`

**Interfaces:**
- Produces:
  - `voice_id(voice_wav: Path) -> str`, giving `"xtts:<16 hex>"`.
  - `class CloneNarrator(model_dir: Path, voice_wav: Path, speed: float = 1.0, threads: int = 8)` with:
    - `.sid: str` (= `voice_id(voice_wav)`, so `cache_key` needs no change)
    - `.speed`
    - `.max_chars = 240` (XTTS's English limit is 250 characters)
    - `.synth(text) -> np.ndarray` (float32, 24 kHz)
    - `.set_threads(n: int) -> None`
  - `ensure_xtts(models_dir: Path) -> Path`, which downloads on first use.
  - `tts.plain(text) -> str`.
- Notes: compute the speaker latents once in `__init__` (`get_conditioning_latents`), then call `inference(...)` per chunk. `set_threads` calls `torch.set_num_threads`.

- [ ] **Step 1: Write the failing tests** in `tests/test_xtts.py`. Monkeypatch the TTS model with a fake whose `inference` records `(text, speed)` and returns `{"wav": np.zeros(240)}`.
  - `test_voice_id_follows_file_content`:
    - The same bytes give the same id.
    - Changed bytes give a different id.
    - The id starts with `"xtts:"` and has length 21.
  - `test_synth_chunks_to_xtts_limit`:
    - A 2,000-character text means every recorded text has `spoken_len(t) <= 240`.
    - The joined words equal the input words with accents stripped (`"ākāśa"` comes out as `"akasa"`).
  - `test_cache_key_separates_voices`: `cache_key(segs, "xtts:aaaa…", 1.0)`, `cache_key(segs, "xtts:bbbb…", 1.0)` and `cache_key(segs, 26, 1.0)` are all different.
  - `test_set_threads_sets_torch_threads`: calling `set_threads(2)` leads to `torch.get_num_threads() == 2`.
  - `@pytest.mark.slow test_real_clone_renders`: skipped unless the model is present. It renders one sentence with a short reference WAV and asserts non-empty 24 kHz output.
- [ ] **Step 2: Run** `pytest tests/test_xtts.py -v`. Expected: FAIL, `e2a.xtts` not found.
- [ ] **Step 3: Implement `e2a/xtts.py`.** Also move `plain()` into `tts.py` and update `pyproject.toml`. Install with `pip install -e .` after the CPU torch line.
- [ ] **Step 4: Run** `pytest -v`. Expected: all PASS, including the existing `test_tts.py`.
- [ ] **Step 5: Commit** `feat: XTTS clone narrator`.

### Task 2: Back to full threads at 22:00, mid-chapter

**Files:**
- Modify: `e2a/tts.py` (`render_segments`, `render_chapter`, `Narrator`)
- Modify: `e2a/cli.py:242-252` (render loop)
- Modify: `tests/conftest.py` (`fake_tts`)
- Test: `tests/test_tts.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `CloneNarrator.set_threads`, `.max_chars` (Task 1).
- Produces:
  - `render_segments(n, segs, tick=None)` and `render_chapter(n, segs, cache_dir, tick=None)`. Each segment's text is split with `chunk_text(text, n.max_chars)`, `tick()` is called before each chunk, and then `n.synth(chunk)` runs.
  - `Narrator.max_chars = 400`.
  - `Narrator.set_threads(n)` rebuilds its sherpa-onnx engine when `n` changes.
- `cli.render`:
  - Builds **one** narrator.
  - Passes a `tick` that checks `power.mode(clock(), night)`. On a change it calls `power.set_priority(m)` and `narrator.set_threads(power.THREADS[m])`.
  - The "only between chapters" rebuild goes.
- The cache key is unaffected: threads aren't part of it.

- [ ] **Step 1: Write the failing tests:**
  - `test_tick_runs_before_every_chunk` (test_tts): a Fake with `max_chars=12` and the text `"One two. Three four."` gives tick calls == synth calls == 2.
  - `test_night_starts_mid_chapter` (test_cli):
    - Render a one-chapter book whose text makes ≥ 3 chunks.
    - The fake clock returns 21:59 for the first two `clock()` calls, then 22:00.
    - Assert `fake_tts.spoken` threads within that chapter include both 2 and 8, in that order.
    - Assert `len(fake_tts.made) == 1`.
- [ ] **Step 2: Run** `pytest tests/test_tts.py tests/test_cli.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** The `fake_tts` Fake gains `max_chars = 400` and `set_threads(n)`, which sets `self.threads`.
- [ ] **Step 4: Run** `pytest -v`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: switch day/night threads between chunks, not chapters`.

### Task 3: Voice lookup and per-book state

**Files:**
- Create: `e2a/voice.py`
- Test: `tests/test_voice.py`

**Interfaces:**
- Consumes: `voice_id` (Task 1).
- `voice.json` in the work folder:
  ```
  {"file": str, "author": str|null, "state": "pending"|"approved"|"george"|"none",
   "source": "search"|"owner", "candidates": [{"url","title","channel","duration"}],
   "index": int, "hash": str|null, "error": str|null}
  ```
  `hash` is the `voice_id` of `voice.wav` at approval time.
- Produces:
  - `rank(entries: list[dict], author: str) -> list[dict]` (pure). Keep entries whose title or channel contains the author's folded surname. Drop titles matching `reads|reading|audiobook|chapter|ep\.|episode|book review` (case-insensitive). Keep durations of 3–90 minutes. Order: author named in channel first, then title framing them as the speaker, then search order.
  - `search(author: str) -> list[dict]`: merges flat `ytsearch10:"<author>" talk` and `ytsearch10:"<author>" interview` results, deduplicated by id.
  - `cut_clip(url: str, out: Path) -> None`: downloads bestaudio into a temp dir, then `ffmpeg -ss 60 -t 25 -ac 1 -ar 24000`, written atomically.
  - `load(wd) -> dict | None` and `save(wd, d)`, with atomic writes.
  - `ensure(wd: Path, author: str | None, file: str) -> tuple[dict, bool]`. The bool means the state changed now. Rules, in order:
    - An existing approved state whose `hash` no longer matches `voice.wav` goes back to `pending`.
    - Otherwise an existing state is returned unchanged.
    - A `voice.wav` with no `voice.json` gives `pending`, source `owner`.
    - No author gives `none`.
    - Otherwise search, rank and cut the first candidate, giving `pending`.
    - No candidates or any exception gives `none`, with `error` set. It never raises.
  - `next_candidate(wd) -> dict`: advances `index` and cuts that clip, giving `pending`. Past the end it gives `none`.
  - `choose(wd, choice: str) -> dict`: `"approve"` gives `approved` and stores `hash`. `"george"` gives `george`. Anything else raises `ValueError`.
  - `clone_wav(wd) -> Path | None`: the `voice.wav` path when the state is `approved` and the hash matches, else `None`.

- [ ] **Step 1: Write the failing tests:**
  - `test_rank_picks_dowman_himself`: feed the eight spike results as `{"id","title","channel","duration"}`:
    - the five PhixiePixie "Heal-in: Gift of Love" Ep. titles
    - `("i9vzkwXFzWw","K. Dowman: Dzogchen atiyoga and Phet-mantra","Open Heart",597)`
    - `("Y9PxvFPCrWk","The Difference Between Zen and Dzogchen","PBC YouTube",395)`
    - `("C3jGuqqcdeY","The Mahasiddhas -  Introduction","Khenpo Drimed Dawa",851)`

    Assert `[e["id"] for e in rank(..., "Keith Dowman")] == ["i9vzkwXFzWw"]`.
  - `test_ensure_searches_once_and_is_pending`: mocked `search`/`cut_clip`. The first call returns `(pending, True)` and writes `voice.wav`. The second call returns `(pending, False)` without searching.
  - `test_owner_wav_skips_search`: `voice.wav` present, `search` patched to `pytest.fail`. The result is `pending`, source `owner`.
  - `test_no_author_is_none` (Review Focus 3).
  - `test_lookup_error_is_none_not_raise`: `search` raises `OSError("HTTP Error 403")`. The state is `none` and `error` contains "403".
  - `test_replaced_wav_after_approval_is_pending_again` (Review Focus 2): approve, then rewrite `voice.wav` with different bytes. `clone_wav` is `None` and `ensure` gives `(pending, True)`.
  - `test_next_candidate_walks_then_runs_out`.
  - `test_choose_rejects_unknown`.
- [ ] **Step 2: Run** `pytest tests/test_voice.py -v`. Expected: FAIL, module missing.
- [ ] **Step 3: Implement `e2a/voice.py`.**
- [ ] **Step 4: Run** `pytest tests/test_voice.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: author voice lookup and per-book voice state`.

### Task 4: prepare and render use the chosen voice

**Files:**
- Modify: `e2a/cli.py` (`NARRATOR` usage at :26, :146, :154, :249, :256; `REALTIME` at :32)
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `voice.clone_wav` (Task 3), `CloneNarrator`/`ensure_xtts` (Task 1).
- Produces: `cli.narrator_for(wd, models, meta, speed, threads) -> tuple[narrator, label: str, realtime: float]`.
  - With `clone_wav(wd)`: returns `CloneNarrator(ensure_xtts(models), wav, speed, threads)`, `"AI (XTTS clone of <meta.authors[0]>)"`, `0.7`.
  - Otherwise: returns the Kokoro `Narrator`, `"AI (Kokoro bm_george)"`, `4.0`, and prints `"Voice: George (no approved voice for this book)"`.
- `prepare` and `render` both use it, for the sample, word clips, `metadata.json` and `install`.

- [ ] **Step 1: Write the failing tests** with `cli.CloneNarrator` and `cli.ensure_xtts` monkeypatched to fakes:
  - `test_render_uses_approved_clone`: write an approved `voice.json` plus `voice.wav`. The fake clone did the synth, and the installed `metadata.json` narrators equal `["AI (XTTS clone of Ann Author)"]`.
  - `test_render_without_voice_is_george`: there's no `voice.json`. Kokoro is used, the narrators are `["AI (Kokoro bm_george)"]`, and the output contains `"Voice: George"`.
- [ ] **Step 2: Run** `pytest tests/test_cli.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement `narrator_for`** and use it in `prepare`/`render`.
- [ ] **Step 4: Run** `pytest -v`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: prepare and render in the approved voice`.

### Task 5: Queue voice gate and night-only clones

**Files:**
- Modify: `e2a/queue.py` (`AI_PREFIX`, `OUTCOMES`, `_one_book`)
- Modify: `e2a/status.py` (`OUTCOMES`)
- Test: `tests/test_queue.py`

**Interfaces:**
- Consumes: `voice.ensure`, `voice.clone_wav` (Task 3); `power.mode`.
- Behaviour:
  - `AI_PREFIX = ("AI (Kokoro", "AI (XTTS")`, used with `str.startswith`.
  - A new outcome `"waiting"` joins `OUTCOMES` in both modules. It resets `_tries` and ends the "current" book on the status page.
- In `_one_book`, after `wd` is computed and **before** `log("picked up")`:
  - Call `ensure(wd, bk.meta.authors[0] if bk.meta.authors else None, src.name)`.
  - If the state is `pending` or `none`: when `changed`, log `waiting` with detail `"voice needs approval on the status page"` (or the error). Return `True` with the file still in the inbox.
  - If `clone_wav(wd)` is set and `power.mode(clock(), night) == "day"`: return `True` silently, with the file staying in the inbox.
  - Otherwise continue as today.

- [ ] **Step 1: Write the failing tests:**
  - `test_new_book_waits_for_voice_and_emails_once`: mocked lookup. After run 1 the file is in the inbox, the log has `waiting`, and one email's subject has "1 waiting". After run 2 there's no new email and no new `picked up`.
  - `test_lookup_failure_waits_and_queue_continues` (Review Focus 1): book A's search raises; book B is set to `george`. A is waiting in the inbox and B is installed.
  - `test_approved_clone_waits_for_night_and_george_book_goes_first`: clock at 14:00. The clone book stays in the inbox and the George book is installed. Rerun with the clock at 22:30 and the clone book is installed with the XTTS narrator.
  - `test_redropped_george_copy_is_revoiced`: the library already has an `"AI (Kokoro bm_george)"` copy. The re-dropped book waits; after approval at night it's installed and the narrator is the XTTS clone.
  - `test_is_ai_recognises_clone_narrator`.
  - Update the `env` fixture so existing tests default every book to `george` (they keep passing unchanged).
- [ ] **Step 2: Run** `pytest tests/test_queue.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement the gate.**
- [ ] **Step 4: Run** `pytest -v`. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: queue waits for voice approval; cloned books start at night`.

### Task 6: Status page voice approval

**Files:**
- Modify: `e2a/status.py` (`write_status`)
- Modify: `e2a/queue.py` (`serve.do_POST`)
- Test: `tests/test_queue.py`

**Interfaces:**
- Consumes: `voice.load`, `voice.choose`, `voice.next_candidate` (Task 3).
- **The page:** `write_status` adds a **"Needs your ear"** section above Waiting. It has one card per `root/work/*/voice.json` whose `file` is still in `inbox/` and whose state is `pending`, `none`, or `approved` with the clock in day mode. Each card has:
  - `<audio controls src="work/<dir>/voice.wav">`
  - the source title, channel and link, or "your own clip"
  - for `pending`: buttons POST `/voice/<dir>/approve`, `/voice/<dir>/next` and `/voice/<dir>/george`
  - for `none`: the error plus only `george`
  - for `approved` by day: the text "Approved, starts after 22:00"
- **The handler:** `do_POST` for `/voice/<dir>/<action>`. `<dir>` must equal the name of an existing child of `root/work` (an exact match against a directory listing; reject anything else). The action must be in `{approve, next, george}`. On success it calls `choose`/`next_candidate`, rewrites the status page and returns 303 to `/`. Otherwise it returns 404 and changes nothing.

- [ ] **Step 1: Write the failing tests:**
  - `test_status_page_offers_voice_buttons`: the page contains the audio `src`, the three action paths and the source title.
  - `test_status_page_drops_book_gone_from_inbox` (Review Focus 4).
  - `test_voice_post_approves`: drive `Handler` through a real `ThreadingHTTPServer` on port 0. A POST to `/voice/<dir>/approve` gives a 303, and the state is `approved`.
  - `test_voice_post_rejects_forged_paths` (Review Focus 5): `/voice/..%2Finbox/approve`, `/voice/nope/approve` and `/voice/<dir>/delete` all return 404, and every `voice.json` is unchanged.
- [ ] **Step 2: Run** `pytest tests/test_queue.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.** Reuse the existing card/button CSS.
- [ ] **Step 4: Run** `pytest -v`. Expected: all PASS.
- [ ] **Step 5: End-to-end check by hand.**
  - Drop the Garuda EPUB in the inbox and run `e2a queue`.
  - Confirm `e2a serve` shows the Dowman clip, and that Approve records the choice.
  - Run `pytest -m slow tests/test_xtts.py`.
- [ ] **Step 6: Commit** `feat: approve, retry or decline a voice on the status page`.
