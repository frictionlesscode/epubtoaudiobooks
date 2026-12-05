# Pronunciation of Tibetan and Sanskrit Terms Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tibetan (Wylie and phonetic) and Sanskrit (IAST and unaccented) terms are narrated the way
a Western Dharma teacher says them, automatically, with shared lists that grow over time.

**Architecture:** A new `e2a/terms.py` holds pure functions: Wylie detection and conversion, IAST
conversion, the phonetic reader and its signal test, and a `resolve()` that runs the five
layers over one text. `pronounce.py` keeps the list loading and gains book-wide resolution plus
the new `words.txt` rows. Accent stripping moves out of `clean.normalize_text`, so accent marks
survive until resolution. `tts.Narrator.synth` still strips whatever is left. A small
`e2a/phonemes.py` reads back the phonemes espeak produces for a string. That is how respellings
are verified without ears.

**Tech Stack:** unchanged: Python 3.12, sherpa-onnx 1.13.8 Kokoro, pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-10-19-pronunciation-design.md` (extends `2026-10-19-epub-to-audiobook-design.md`)

## Global Constraints

- No network at runtime, no API keys, no new dependencies.
- Target is the **Western-teacher sound**: short a = "ah" (never "uh"), aspirates dropped (dh → d, bh → b), `-kaya` → KYE-ah, final Tibetan -g kept (dzog-chen).
- Resolution order: book `pronunciations.txt` → shared lists (`shared.txt`, `tibetan.txt`, `sanskrit.txt`) → Wylie rules → IAST rules → phonetic reader → unchanged. First match wins.
- List keys are matched case- and accent-insensitively and may be multi-word. Format unchanged: `word = respelling`.
- The reader acts only on words with a positive Tibetan/Sanskrit signal (spec, "Which words the reader takes").
- `words.txt` row: `word  count  spoken-as  source  sentence`; sources `book|list|wylie|sanskrit|reader|unchanged`.
- Respellings are plain ASCII letters, spaces and hyphens. Facts measured on 2026-10-19: hyphens make every syllable stressed, and espeak spells out a leading `dz` as the letter "dee". Every convention is checked with `e2a.phonemes`.

## Review Focus

1. Ordinary English prose with Wylie-colliding words (`pa`, `po`, `ba`, `chen`, `gang`, `Don`, `de`, `sky`) must come out unchanged. Pinned in Task 3 and Task 6.
2. English names and words missing from the lexicon (Dowman, Spira, Lucille, `thoughtforms`, `nondual`) must not be respelled. Pinned in Task 5.
3. Possessives and punctuation around terms (`Longchenpa's`, `(rdzogs chen)`, `Rinpoche,`) keep their punctuation and the `'s`. Pinned in Task 6.
4. The Notes chapter's Wylie-plus-Sanskrit pairs (`Bdud bzhi, catturmara: phung po'i bdud`) must convert the Wylie, convert the Sanskrit, and leave the colon and commas in place. Pinned in Task 6.
5. Titles in `plan.txt` and in `text/*.txt` keep their accent marks, but chapter markers and the narration stay correct. A cache key change is expected and fine. Pinned in Task 2.

---

### Task 1: Phoneme readback and respelling conventions

**Files:**
- Create: `e2a/phonemes.py`
- Test: `tests/test_sounds.py` (real model; `pytest.importorskip`-style skip when `models/kokoro-multi-lang-v1_0/model.onnx` is missing)

**Interfaces:**
- Produces: `phonemes(texts: list[str], model_dir: Path) -> list[str]`, which returns the espeak phoneme string for each text. Runs `sherpa_onnx` in a subprocess with `debug=True`, parses the `ConvertTextToTokenIds` id line from stderr, and maps ids through `tokens.txt` (format `token id`, one per line). One subprocess per call, not per text. Also `python -m e2a.phonemes "text" ...` prints `text -> phonemes`. Set `PYTHONIOENCODING=utf-8` for the child.

- [ ] **Step 1: Write the failing test** `test_phonemes_reads_back_espeak` asserts `phonemes(["rin-po-shay"], MODEL)[0]` contains `ʃ` and `eɪ`, and `phonemes(["dzog"], MODEL)[0]` contains `diː`. That second check records the measured "dee" problem, so the test fails if espeak ever changes.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_sounds.py -v`. Expected: FAIL, ModuleNotFoundError `e2a.phonemes`.
- [ ] **Step 3: Implement** `phonemes`.
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Probe the conventions and ledger them.** Use `python -m e2a.phonemes` on candidate spellings and settle these: (a) syllable joining, either hyphens (every syllable stressed) or a single word with the stress conveyed by spelling; (b) how to write the initial `dz`/`ts` sound so espeak keeps it as one sound; (c) "ah" for short a (`dar`, `ma`, `ka`), final "ay" (`shay`), "ee", "oo", `ny`, `gy`, and an aspirated `ph`/`th` written as `p`/`t`. Record each as a `Ruling:` line with the measured phonemes, and put the conventions in a `CONVENTIONS` comment block at the top of `e2a/terms.py` (created here, empty apart from that block).
- [ ] **Step 6: Commit** `feat: phoneme readback for checking respellings`.

### Task 2: Keep accent marks until resolution

**Files:**
- Modify: `e2a/clean.py` (`normalize_text`), `e2a/pronounce.py` (`load_respellings`, `apply_respellings`, `unusual_words`)
- Test: `tests/test_clean.py`, `tests/test_pronounce.py`

**Interfaces:**
- Produces: `fold(s: str) -> str` in `pronounce.py`: NFKD, drop combining marks, lowercase. It is the key used for all list matching. `normalize_text` no longer strips accents. The all-caps rule must also handle non-ASCII capitals (`HŪṂ` → `Hūṃ`).

- [ ] **Step 1: Change the existing test.** `normalize_text("HŪṂ! Avalokiteśvara") == "Hūṃ! Avalokiteśvara"` (ledger it: the spec moves stripping later). Add `test_accented_key_matches_plain_and_accented`: table `{"akasa": "ah-kah-sha"}` loaded from `ākāśa = ah-kah-sha` rewrites both `ākāśa` and `Akasa`. Add a test that `unusual_words` counts `ākāśa` and `akasa` as one word.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_clean.py tests/test_pronounce.py -v`. Expected: the 3 new or changed tests FAIL.
- [ ] **Step 3: Implement.** In `normalize_text`, drop the NFKD line and make the caps regex Unicode (`[^\W\d_]` with an `isupper` check). Add `fold`. Fold keys in `load_respellings`. `apply_respellings` matches on folded words: tokenize with `\w+` (Unicode, apostrophes excluded), fold each token, and look up multi-word keys longest first. Replace only the matched span. `unusual_words` uses `[^\W\d_]+` and folds.
- [ ] **Step 4: Run** the full suite `.venv/Scripts/python -m pytest -q`. Expected: all pass (60 + new).
- [ ] **Step 5: Commit** `feat: keep accent marks until pronunciation`.

### Task 3: Wylie detection and conversion

**Files:**
- Modify: `e2a/terms.py`
- Test: `tests/test_terms.py`

**Interfaces:**
- Produces: `wylie_runs(text: str) -> list[tuple[int, int]]`, the character spans of Wylie runs. A run is a maximal sequence of space-separated Wylie-shaped syllables containing at least one **anchor**: an initial cluster English never starts with (prefix letters `g d b m '` before a root, `r`/`l`/`s` superscripts such as `rdz`, `lt`, `sk` when followed by `y`/`r` or ending in a Tibetan suffix, `brg`, `bsg`, `mkh`, `'b`), or a word-final `'i`/`'o`. A syllable is Wylie-shaped when it parses as `[prefix][super]root[sub]vowel[suffix][post]` from the standard Wylie letter tables.
  Also `wylie_sound(run: str) -> str`, the Western respelling of one run, following THL Simplified Phonetics: drop prefixes and superscripts. Root and subscript changes: `py/phy/by` → ch/j, `kr/khr/gr` and `pr/br` → tr/dr, `sr` → s, `zl` → d, `db` → w, `lh` → lh, `ky/gy` keep ky/gy. Suffixes: `-d`, `-s`, `-n`, `-l` front the vowel (a → e, o → ö → "eu", u → ü → "ew"); `-g`, `-gs` → g; `-'i` → i. `ba`/`bo` after a syllable → wa/wo. Unaspirated and aspirated stops merge (`kh` → k). Use Task 1's conventions for the output letters.

- [ ] **Step 1: Write failing tests.** `test_wylie_pairs` covers `rdzogs chen` → dzog-chen, `gsal ba` → sel-wa, `lta ba` → ta-wa, `sprul sku` → trul-ku, `'bras bu` → dray-bu, `byang chub sems dpa'` → jang-chub sem-pa, `phung po'i bdud` → pung-pö dü. Each expected value is written in Task 1's convention, and each must be checked once with `python -m e2a.phonemes` and agreed before freezing. `test_wylie_runs_need_an_anchor`: `wylie_runs("Don and the gang saw a spa in Po; the chen ba de.") == []`, and `wylie_runs("rdzogs pa chen po, contracted")` covers exactly `rdzogs pa chen po`.
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_terms.py -v`. Expected: FAIL, ImportError.
- [ ] **Step 3: Implement** `wylie_runs` and `wylie_sound`.
- [ ] **Step 4: Run** it again. Expected: PASS.
- [ ] **Step 5: Commit** `feat: Wylie runs to Western respelling`.

### Task 4: IAST conversion

**Files:** Modify `e2a/terms.py`; Test `tests/test_terms.py`

**Interfaces:**
- Produces: `is_iast(word: str) -> bool`, true when the word has any of `āīūṛṝḷṅñṭḍṇśṣṃḥ` (any case). `iast_sound(word: str) -> str`: ā/a → "ah" sounds, ī → ee, ū → oo, e → ay, ai → eye, o → oh, au → ow, ś/ṣ → sh, c → ch, ñ → ny, jñ → gy, ṛ → ri, ṃ/ṅ → m/ng, ḥ dropped, aspirates dropped (dh → d, bh → b, th → t, ph → p, kh → k). Stress: penultimate syllable if heavy (long vowel, or a vowel followed by two consonants), else antepenultimate, conveyed with Task 1's convention. The `-kāya` suffix sounds KYE-ah.

- [ ] **Step 1: Failing tests.** `test_iast_pairs` covers `ākāśa`, `dharmakāya`, `Śākyamuni`, `prajñāpāramitā` and `Avalokiteśvara`, with target sounds ah-KAH-sha, dar-ma-KYE-ah, SHAH-kya-moo-nee, praj-nya-pa-ra-MEE-ta and ah-va-lo-ki-TAYSH-va-ra written in Task 1's convention. Each is phoneme-checked once. `is_iast("Shabkar") is False`.
- [ ] **Step 2: Run** `pytest tests/test_terms.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: IAST Sanskrit to Western respelling`.

### Task 5: Phonetic reader and its signal

**Files:** Modify `e2a/terms.py`; Test `tests/test_terms.py`

**Interfaces:**
- Produces: `has_signal(word: str, english: set[str], seen_foreign: set[str]) -> bool`. True when `fold(word)` is in `seen_foreign` (the book-wide set of folded words that appeared accented or inside a Wylie run), or when the word is not English (not `_is_known` against `english`) **and** it shows a letter signal: an initial `ny`, `dz`, `ts`, `kh`, `gy`, `zh`, `tr` followed by a vowel then a Tibetan ending, a final `-e` after a consonant English never ends on before `e` (`-che`, `-tse`, `-pe` after a consonant cluster), or a Sanskrit ending (`-ananda`, `-atman`, `-kaya`, `-yoga`, `-tantra`, `-datta`, `-vakra`, `-ashram`, `-ji`, `-pa`/`-po` on a non-English stem with at least two syllables). `read_foreign(word: str) -> str` reads continental vowels with the Task 1 conventions: final `-e` → "ay", `ph`/`th` → p/t, and `kh`, `dz`, `ts`, `ny` handled. Stress goes on the first syllable for Tibetan-looking words and follows the IAST rule otherwise.
- Consumes: `pronounce._is_known`, `fold`.

- [ ] **Step 1: Failing tests.** `test_reader_pairs` covers Rinpoche → rin-po-shay, Gyelwai, Nyugu, Shabkar and Nisargadatta, each written in the convention and phoneme-checked. `test_reader_leaves_english_names_alone`: for `Dowman`, `Spira`, `Lucille`, `thoughtforms` and `nondual` with `english` = the real model lexicon (skip if the model is missing) and an empty `seen_foreign`, `has_signal` is False for every one.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: phonetic reader for Tibetan and Sanskrit spellings`.

### Task 6: Resolve the five layers through prepare and render

**Files:**
- Modify: `e2a/terms.py` (`resolve`), `e2a/pronounce.py`, `e2a/cli.py` (`_respell`, prepare's words/clips/report)
- Test: `tests/test_terms.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: `resolve(text: str, book: dict, shared: dict, english: set[str], seen_foreign: set[str]) -> tuple[str, list[tuple[str, str, str]]]`, which returns the spoken text and `(original, spoken, source)` for each change. Order: book → list (`source="book"` / `"list"`), then Wylie runs, IAST words and reader words. Punctuation and a trailing `'s` are kept around replaced words. `book_signals(texts: list[str]) -> set[str]` builds `seen_foreign`. `cli._respell` becomes `_speak(chs, book, shared, english) -> (chs, changes)` and is used by both prepare and render. Render loads `english` from the model lexicon.
- `words.txt`: one row per distinct changed word (no cap) plus up to 40 `unchanged` unusual words with count ≥ 2. Order: `reader`, then the other sources, then `unchanged`, by frequency within each. Clips go to `reader` and `unchanged` words plus the 40 most frequent of the rest. Each clip speaks the spoken-as sentence. `report.txt` gets the line `Pronunciation: N from lists, N Wylie, N Sanskrit, N reader (check these clips first), N unchanged`.

- [ ] **Step 1: Failing tests.**
  - `test_resolve_order_and_sources`: a book entry overrides the shared list, and a shared list entry overrides the rules.
  - `test_resolve_keeps_punctuation_and_possessive`: `Longchenpa's (rdzogs chen), Rinpoche,`.
  - `test_resolve_notes_pair`: `Bdud bzhi, catturmara: phung po'i bdud` keeps `,` and `:`.
  - `test_resolve_leaves_english_prose`: the Review Focus 1 paragraph comes back identical, with no changes.
  - In `test_cli.py`, `test_words_txt_has_sources`: a fixture book with `Rinpoche` twice and `rdzogs chen` twice. `words.txt` has rows whose 4th column is `reader` and `wylie`. `report.txt` has the `Pronunciation:` line. The rendered `metadata.json` chapter title keeps an accented title (`Ākāśa`).
- [ ] **Step 2: Run** `.venv/Scripts/python -m pytest tests/test_terms.py tests/test_cli.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full suite `.venv/Scripts/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: resolve Tibetan and Sanskrit terms in prepare and render`.

### Task 7: Seed lists

**Files:**
- Create: `pronunciations/tibetan.txt`, `pronunciations/sanskrit.txt`
- Modify: `e2a/cli.py` (`SHARED` becomes the list of the three shared files)
- Test: `tests/test_sounds.py`

- [ ] **Step 1: Failing test** `test_seed_lists_sound_right`. For every entry in both lists, `phonemes([respelling])` contains no letter-name spelling (`diː z`, `ɛs k`, and similar spelled-out patterns) and no "uh" vowel (`ʌ`, `ə`) in the stressed syllable. Run it on the files, which don't exist yet. Expected: FAIL (file missing).
- [ ] **Step 2: Write the lists.** About 200 Tibetan entries (schools, practices, terms, deities, teachers and texts that are common in English Dharma books, Garuda's `words.txt` included) and about 150 Sanskrit/Advaita/Kashmir Shaivism entries (Atman, Brahman, sat-chit-ananda, maya, samadhi, spanda, Nisargadatta, Ramana Maharshi, Atmananda Krishna Menon, Shankara, Ashtavakra, Vijnana Bhairava, Abhinavagupta, and so on). All are Western-teacher pronunciations, with accented keys where the word is usually printed with marks. Keep only entries the rules get wrong or that teachers say habitually. Rule output that is already correct needs no entry: check with `resolve` and drop duplicates.
- [ ] **Step 3: Run** `.venv/Scripts/python -m pytest tests/test_sounds.py -v`. Expected: PASS. Fix entries until it does.
- [ ] **Step 4: Run** the full suite. Commit `feat: seed Tibetan and Sanskrit pronunciation lists`.

### Task 8: Listening sample and Garuda acceptance

- [ ] **Step 1:** Run prepare on Garuda. Read `report.txt` and `words.txt`. Every `reader` row and the top 40 rows must look right as written. Fix problems in the lists or rules (with tests for rule fixes), and ledger them.
- [ ] **Step 2:** Build `work/listen.wav` (not committed): about 30 representative terms, each spoken as "<term>. <term>." followed by 0.6 s of silence, covering every source. Use `render_segments`. Give the owner its path and the list of terms.
- [ ] **Step 3:** After the owner's listening pass, apply their changes to the lists and commit.
- [ ] **Step 4:** Re-render Garuda with `--force` in the background. Only changed chapters re-render. Verify the chapters with ffprobe, as in the last run.
