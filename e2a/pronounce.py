"""Respelling layers and the unusual-word finder."""
import re
import unicodedata
from collections import Counter
from dataclasses import replace
from pathlib import Path

from e2a.clean import uncap
from e2a.model import Segment

WORD = re.compile(r"[^\W\d_]+")


def fold(s: str) -> str:
    """Matching key: accents dropped, lowercase (ākāśa and Akasa are the same word)."""
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def load_respellings(paths: list[Path]) -> dict[str, str]:
    table: dict[str, str] = {}
    for p in paths:
        if not Path(p).exists():
            continue
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                word, _, spelling = (s.strip() for s in line.partition("="))
                if word and spelling:
                    table[" ".join(WORD.findall(fold(word)))] = spelling
    return table


def load_lexicon_words(model_dir: Path) -> set[str]:
    words: set[str] = set()
    for name in ("lexicon-us-en.txt", "lexicon-gb-en.txt"):
        with open(Path(model_dir) / name, encoding="utf-8") as f:
            words.update(line.split(" ", 1)[0].lower() for line in f if line.strip())
    return words


def _is_known(w: str, known: set[str]) -> bool:
    """Known as-is or as an inflection of a known word (the lexicon holds mostly base forms)."""
    stems = {w, w[:-1], w[:-2], w[:-3], w[:-3] + "y", w[:-3] + "e"}
    return any(s in known for s in stems if len(s) >= 3)


def unusual_words(texts: list[str], known: set[str], min_count: int = 2,
                  limit: int = 40) -> list[tuple[str, int, str]]:
    counts = Counter(fold(w) for t in texts for w in WORD.findall(t))
    found = [(w, n) for w, n in counts.most_common() if n >= min_count and len(w) >= 3 and not _is_known(w, known)][:limit]
    sentences = [s for t in texts for s in re.split(r"(?<=[.!?])\s+", t)]
    out = []
    for w, n in found:
        sentence = next((s for s in sentences if w in {fold(x) for x in WORD.findall(s)}), w)
        out.append((w, n, " ".join(sentence.split()[:25])))
    return out


STOP_SHARE, KNOWN_SHARE = 0.2, 0.7   # measured on Being Guru Rinpoche: chant runs <= 0.15 and <= 0.49


def _caps_words(seg, is_title: bool) -> list[str] | None:
    """The words of an all-capitals segment, or None if it isn't one (the chapter title never is)."""
    text = seg.text
    if is_title or sum(c.isalpha() for c in text) < 2 or text != text.upper():
        return None
    return [fold(x) for x in WORD.findall(text)]


def _english_run(words: list[str], english) -> bool:
    """Capitals that are English: function words (THE ... OF LONGCHENPA, NASA AND THE USSR), or mostly exact
    lexicon words (PART ONE, NOTES). Chant syllables are often short lexicon entries (la, dag, sum), so a bare
    majority of lexicon hits is not enough; transliteration almost never has the/of/and."""
    from e2a.terms import STOP, TIB_CLUSTER, TIB_START
    long = [w for w in words if len(w) >= 3]
    tibetan = any(w not in english and (TIB_START.match(w) or TIB_CLUSTER.search(w)) for w in words)   # nyam, kyang
    return (sum(w in STOP for w in words) >= STOP_SHARE * len(words)
            or (not tibetan and sum(w in english for w in long) >= KNOWN_SHARE * len(long)))


def drop_chants(chs: list, english) -> tuple[list, dict[str, int]]:
    """Drop runs of 2+ all-capitals lines that aren't English (a transliterated chant, OG MIN CHOE KYI ...),
    judged over the whole run; the gap after the run stays."""
    from e2a.structure import TITLE_PAUSE
    out, counts = [], {}
    for c in chs:
        words = [_caps_words(s, k == 0 and s.pause == TITLE_PAUSE) for k, s in enumerate(c.segments)]
        segs, i = [], 0
        while i < len(words):
            j = i
            while j < len(words) and words[j] is not None:
                j += 1
            run = [w for ws in words[i:j] for w in ws]
            if j - i >= 2 and run and not _english_run(run, english):
                if segs:
                    segs[-1] = Segment(segs[-1].text, max(segs[-1].pause, c.segments[j - 1].pause))
                counts[c.title] = counts.get(c.title, 0) + j - i
                i = j
            else:
                segs += c.segments[i:max(j, i + 1)]
                i = max(j, i + 1)
        out.append(replace(c, segments=segs))
    return out, counts


def spoken_form(chs: list, english) -> tuple[list, dict[str, int]]:
    """Chant blocks dropped, then capitals made speakable: the text every later step works on."""
    chs, counts = drop_chants(chs, english)
    return [replace(c, segments=[Segment(uncap(s.text), s.pause) for s in c.segments]) for c in chs], counts
