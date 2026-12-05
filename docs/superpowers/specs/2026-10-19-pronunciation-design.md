# Pronunciation of Tibetan and Sanskrit terms: design

Date: 2026-10-19. Extends `2026-10-19-epub-to-audiobook-design.md`.

## Why

The first finished book (Dowman, *The Flight of the Garuda*) narrates many Tibetan and Sanskrit
terms wrongly. The owner does not know the correct pronunciations themselves, so "list the bad
words and I'll tell you how to say them" does not work. Later books will come mostly from the
Rupert Spira tradition, meaning Advaita Vedanta and Kashmir Shaivism. Those bring Sanskrit terms
and Indian names (Atman, sat-chit-ananda, Nisargadatta Maharaj, Ashtavakra). The fix has to
carry over to those books without the owner supplying pronunciations.

## Goals

- Tibetan and Sanskrit terms and names sound the way a **Western Dharma teacher** says them
  (owner's choice), for example RIN-po-shay and dar-ma-KYE-ah. The goal is not native
  pronunciation.
- Terms are handled in every spelling that appears in English Dharma books:
  1. Scholarly letter-for-letter Tibetan (Wylie): `rdzogs chen`, `gsal ba`, `lta ba`,
     `sprul sku`, `'bras bu`. Silent letters are dropped, giving dzog-chen, sel-wa, ta-wa,
     trul-ku and dray-bu.
  2. Sanskrit with accent marks (IAST): `ākāśa`, `dharmakāya`, `Śākyamuni`. The marks are
     used, not thrown away.
  3. Phonetic spellings made to be read as written: Rinpoche, Gyelwai Nyugu, Shabkar, Kuntu
     Zangpo, and unaccented Sanskrit such as dharmakaya, Nisargadatta and Ashtavakra.
- The owner never has to know a pronunciation. When a word can't be settled automatically, it
  is flagged, and the owner brings it to Claude Code during the spot check. Claude adds it to the
  shared list, and from then on every book gets it.
- Pronunciation fixes accumulate. A word fixed once stays fixed for every later book.

## Non-goals

- Native Tibetan, Sanskrit or Hindi pronunciation, or tones.
- Text in Devanagari, Gurmukhi or Tibetan script. It's rare in English books, and if found it is
  left as is.
- Running Hindi or Punjabi as languages. Only isolated terms inside English text are handled.

## Anti-goals (a failure even if it technically works)

- **Ordinary English words get respelled.** Wylie syllables collide with English: `pa`, `po`,
  `ba`, `chen`, `gang`, `don`, `bya`, `de`, `sku`. A detector that turns "the gang went to Don"
  into Tibetan is worse than doing nothing.
- **New infrastructure.** No API keys, no network access while running, no new services, and no
  new heavy dependencies. The owner said this explicitly.
- A word read letter by letter, or a respelling that sounds stranger than the original.

## Constraints and facts already checked

- **The voice engine ignores word lists for English.** In sherpa-onnx 1.13.8 with the
  multi-language Kokoro model, every non-Chinese word goes to espeak-ng. The model's
  `lexicon-*.txt` files and any extra lexicon file are never consulted. This was verified on
  2026-10-19: a custom lexicon, and an edited copy of the built-in one, both gave sample-identical
  audio. The source shows why: `Generate()` always passes `meta_data.voice`, and a non-empty voice
  routes to espeak.
  **Consequence: pronunciation is steered by respelling text into English letters**, which is
  the mechanism the tool already uses (`word = respelling` in `pronunciations/*.txt`). This also
  fits the Western-teacher goal, because that pronunciation is made of English sounds. Precise
  control over exact sounds would mean bypassing sherpa's frontend, which is out of scope.
- The model's lexicon words are still useful as an "is this an ordinary English word?" list,
  which `unusual_words` already uses. That list also contains `dharma`, `rinpoche` and `nirvana`,
  so being in it does **not** exempt a word from the shared pronunciation lists.
- Accent marks are currently stripped in two places: `clean.normalize_text` (NFKD) and
  `tts.Narrator.synth`. Respellings are applied after stripping, so today the IAST information is
  gone before anything can use it. The Garuda EPUB contains 194 distinct accented words.
- The book's existing `pronunciations.txt` (per book) and `pronunciations/shared.txt` stay as they
  are and keep working.

## How it works (decided)

Each word or run of words in the narrated text is resolved in this order, and the first rule
that matches wins:

1. **The book's `pronunciations.txt`**, as today.
2. **The shared lists:** `pronunciations/shared.txt`, plus two new seeded lists,
   `pronunciations/tibetan.txt` and `pronunciations/sanskrit.txt`. They use the same
   `word = respelling` format. The seeds contain a few hundred common terms with their
   Western-teacher respellings: Tibetan Buddhist terms and names, plus Advaita, Vedanta and Kashmir
   Shaivism terms and teacher names. Keys may contain accent marks. Matching is
   accent-insensitive, so `ākāśa` and `akasa` both find the entry.
3. **Wylie rules** for runs that are clearly Wylie. These convert to a Western-style phonetic
   form following the THL Simplified Phonetic Transcription rules (Germano & Tournadre): prefixes
   and superscripts drop, suffix changes apply (`-gs` → k/g, `-s` drops and shifts the vowel),
   `ba`/`bo` after a vowel become `wa`/`wo`, and so on. That phonetic form is then respelled for
   espeak.
4. **IAST rules** for words with Sanskrit accent marks. Long vowels, ś/ṣ → sh, c → ch, ṛ → ri,
   aspirates, and a simple Sanskrit stress rule.
5. **The phonetic reader** for other non-English words: Tibetan phonetic spellings and
   unaccented Sanskrit. It reads them as written, with continental vowels (a = ah, e = eh, i = ee,
   o = oh, u = oo). A final `-e` is said "ay" (Rinpoche), `ph` and `th` are aspirated p and t (not
   f or the English th), and `kh`, `dz`, `ts` and `ny` are handled.

A word that reaches none of these is left as is. The output is plain English letters, so the
existing caching, chunking and accent stripping keep working unchanged downstream.

**Which words the reader takes (Claude's call).** Not being in the English lexicon is *not*
enough. The reader acts only when a word shows a positive Tibetan or Sanskrit signal: letter
patterns English doesn't use (`ny`, `dz`, `ts`, `tsh`, `kh`, `gy` or `zh` at the start of a
word, `-pa`/`-po`/`-ma`/`-ka`/`-ya` endings on otherwise foreign words, or a final `-e` after a
consonant cluster English never ends on), or the same word appearing elsewhere in the book with
accent marks or inside a Wylie run. Words with no signal stay English, for example Dowman, Spira,
Lucille, coinages and typos. Those words still appear in `words.txt` as `unchanged`, so the owner
can flag one. A missed term costs one line in a shared list. A false positive spoils an English
name all through a book.

**What the rules aim for (Claude's call).** The Wylie, IAST and reader rules all aim for the
**Western-teacher sound**, which is the owner's choice, not the textbook value. Short `a` is
"ah", never "uh" (DAR-ma, not DHUR-muh). Aspirates are dropped (`dh` → d, `bh` → b). Teachers'
common habits apply: `-kaya` → KYE-ah, and a final `-g` is kept as heard (dzog-chen, not
dzok-chen). When a rule's natural output differs from how teachers usually say a very common
word, the word goes in the seed list. The rule stays simple.

**The rules apply automatically (Claude's call).** Rule output is spoken without the owner
approving each word. That is the point, since the owner can't supply the pronunciations. The
safeguard is the narrow detection above, plus the per-source counts in the report.

**Detecting Wylie safely.** A run of words is treated as Wylie only if it is anchored by at least
one syllable that can't be English, for example: a consonant cluster impossible at the start of an
English word (`rdz`, `gs`, `bsg`, `mkh`, `lt`, `sgr`, `brg`), a leading apostrophe (`'bras`), or a
syllable ending allowed in Tibetan but not in English. The neighbouring short syllables (`pa`,
`chen`, `po`) are converted only when they sit inside such an anchored run. Typical places are
italic spans or the term-in-parentheses patterns common in notes (`Bdud bzhi, catturmara: ...`).

**Order of operations.** Pronunciation resolution runs on the text *before* accents are stripped.
Accent stripping moves to after respelling, and display text such as plan titles and `text/*.txt`
can keep its accents. Exactly where in the pipeline it runs is the builder's call, as long as IAST
words reach the IAST rules with their marks intact.

**What the owner sees.** `words.txt` gains two columns: how the word will be said, and where that
came from (`book`, `list`, `wylie`, `sanskrit`, `reader` or `unchanged`). It lists every word
a rule or list changed, with no 40-word cap, sorted with `reader` first, then by frequency.
`unchanged` keeps the old cap of 40 unusual words that appear at least twice. Clips are made for
`reader` and `unchanged` words and for the 40 most frequent of the rest. A clip takes about a
second to render, so that adds a few minutes to prepare at most. `report.txt` gives a count per
source and tells the owner to check the `reader` clips first. Anything that sounds wrong
comes back to Claude Code. Claude adds it to the right shared list (checking Wikipedia or
dictionary pronunciations while editing, never at runtime) and commits it.

**Re-rendering Garuda.** Once this is built, Garuda is the acceptance test. Run prepare and review
`words.txt`, then render again. The cache re-renders only chapters whose spoken text changed,
which will probably be most of them. Expect several hours.

## Testing

Unit tests pin known pairs for each layer:

- Wylie: `rdzogs chen` → dzog-chen, `gsal ba` → sel-wa, `lta ba` → ta-wa, `sprul sku` → trul-ku,
  `'bras bu` → dray-bu, `byang chub sems dpa'` → jang-chub sem-pa.
- IAST: `ākāśa` → ah-KAH-sha, `dharmakāya` → dar-ma-KYE-ah, `Śākyamuni` → SHAH-kya-moo-nee,
  `prajñāpāramitā` → praj-nya-pa-ra-MEE-ta. These show the target sounds. The exact spellings
  are the builder's choice.
- Reader: Rinpoche, Gyelwai, Nyugu, Shabkar, Nisargadatta.
- **Anti-goal guard:** a paragraph of ordinary English full of colliding words ("Don and the gang
  saw a spa in Po; the chen...") comes out unchanged.

The exact respelling strings in the tests are the builder's call. The builder can't listen,
so each convention is checked by what espeak actually produces. Read back the phonemes espeak
generates for the respelling, through sherpa-onnx's debug output or the espeak-ng library sherpa
ships with, and compare them with the intended Western-teacher sound. Then the **owner does one
listening pass**: a single `listen.wav` of about 30 representative terms, each followed by its
source, made at the end of the build. The owner only judges whether it sounds like a Dharma
teacher, which needs no knowledge of the correct pronunciation. The Garuda re-render is the
final acceptance.

## Left to the builder

- The exact respelling conventions espeak reads reliably (hyphens or not, how to force stress,
  avoiding letter combinations espeak mangles). Settle them by listening to a handful of clips
  early.
- How the phonetic reader tells Tibetan from Sanskrit spellings, if it needs to at all, and the
  stress heuristics.
- Which terms go in the seed lists, and how many. They should cover the obvious vocabulary of
  Tibetan Buddhism and of Advaita and Kashmir Shaivism, including the names of their teachers and
  texts.
- Module layout. A new `e2a/terms.py` (or similar) next to `pronounce.py` is the obvious fit.
