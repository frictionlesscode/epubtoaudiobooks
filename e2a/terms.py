"""Tibetan (Wylie, phonetic) and Sanskrit (IAST, plain) terms -> Western-teacher respellings.

CONVENTIONS (measured with `python -m e2a.phonemes`, espeak en-us via sherpa-onnx, 2026-10-20):
- Syllables are hyphenated (zog-chen, rin-poh-shay): espeak then stresses every syllable and keeps its
  full vowel. Unhyphenated, it reduces the unstressed ones (zogchen -> ZOG-chun, rinposhay -> RIN-puh-shay).
  Each hyphenated piece must start with an English onset (pahd-mah; pah-dmah spells out the D).
- Vowels: "ah" (ar before r: "ahr" loses the r), "ay" for open e, "e" for closed e, "ee"/"i" for open/closed i,
  "oh"/"o" for open/closed o ("ohn": ton -> tun), "oo" for u, "ur" for ö, "ye" for ai, "ow" for au.
- Glides: espeak reads ky/gy/ny + vowel as kai/gai/nai. After a syllable the consonant moves back
  (shahk-yah, kahg-yoo); at the start it becomes kee-yen, ghee-yel; before i the y drops (kee); a
  bare gyu/kyu is "ghew"/"kew".
- dz is "z", as teachers say it (zog-chen, rig-zin); a leading "dz" is read as the letter D.
- g before e/i is "gh" (gel -> jel); a leading ng is "n"; ksh drops the k; aspirates drop (kh -> k).
"""
import re
import unicodedata

# ---- Wylie ---------------------------------------------------------------------------------
SYL = re.compile(r"(?P<pre>[gdbm']?)(?P<sup>[rls]?)(?P<root>tsh|ts|dz|kh|ng|ch|ny|th|ph|zh|sh|[kgcjtdnpbmwz'yrlsh]|(?<![gdbm'rls]))"
                 r"(?P<sub>[yrlw]?)(?P<vow>[aeiou])(?P<gen>'[iou])?(?P<suf>ng|[gdnbm'rls])?(?P<post>[sd])?")
TOKEN = re.compile(r"(?<![^\W\d_])[A-Za-z']+(?![^\W\d_])")   # never part of an accented word (Amitābha)
ENGLISH_ONSETS = {"bl", "br", "ch", "cl", "cr", "dr", "dw", "fl", "fr", "gl", "gr", "gw", "kl", "kn", "kr", "ph", "pl",
                  "pr", "sc", "sh", "shr", "sk", "skr", "sl", "sm", "sn", "sp", "spl", "spr", "st", "str", "sw", "th",
                  "thr", "tr", "tw", "wh", "wr"}
# Wylie-shaped English words that never join a run (a run still needs a non-English anchor)
STOP = set("""a an and are as at be but by do he her his i if in is it its me my no of on or so the then to up us we
was were with""".split())
SUB = {"py": "ch", "phy": "ch", "by": "j", "my": "ny", "ky": "ky", "khy": "ky", "gy": "gy",
       "kr": "tr", "khr": "tr", "tr": "tr", "thr": "tr", "pr": "tr", "phr": "tr", "gr": "dr", "dr": "dr", "br": "dr",
       "sr": "s", "mr": "m", "hr": "r", "kl": "l", "gl": "l", "bl": "l", "rl": "l", "sl": "l", "zl": "d"}
ROOT = {"kh": "k", "th": "t", "ph": "p", "tsh": "ts", "c": "ch", "'": "", "zh": "sh", "dz": "z"}
FRONT = {"a": "e", "o": "ö", "u": "ü"}
# which roots each superscript may sit over / each subscript may sit under (Tibetan orthography)
SUPER_OK = {"r": {"k", "g", "ng", "j", "ny", "t", "d", "n", "b", "m", "ts", "dz"},
            "l": {"k", "g", "ng", "c", "j", "t", "d", "p", "b", "h"},
            "s": {"k", "g", "ng", "ny", "t", "d", "n", "p", "b", "m", "ts"}}
SUB_OK = {"y": {"k", "kh", "g", "p", "ph", "b", "m", "h"},
          "r": {"k", "kh", "g", "t", "th", "d", "p", "ph", "b", "m", "s", "h"},
          "l": {"k", "g", "b", "z", "r", "s"},
          "w": {"k", "kh", "g", "c", "ny", "t", "d", "ts", "tsh", "zh", "z", "r", "l", "sh", "s", "h"}}


def _parse(syl: str):
    m = SYL.fullmatch(syl.lower())
    if not m:
        return None
    p = m.groupdict()
    if p["pre"] and p["pre"] != "'" and not p["sup"] and p["root"] in ("y", "r", "l", "w") and not p["sub"]:
        p["root"], p["sub"], p["pre"] = p["pre"], p["root"], ""   # gya is g+y, not prefix g + root y
    if p["sup"] in ("s", "l") and p["root"] == "h":
        p["root"], p["sup"] = ("sh", "") if p["sup"] == "s" else ("l", "")   # gshegs, lhun
    if p["pre"] == "d" and p["root"] == "z" and not p["sup"]:
        p["root"], p["pre"] = "dz", ""                                       # dzong
    if p["sup"] and p["root"] not in SUPER_OK[p["sup"]] or p["sub"] and p["root"] not in SUB_OK[p["sub"]]:
        return None                                                          # Lyle: no l over y, no l under y
    return p


def _anchor(tok: str, p, english) -> bool:
    onset = p["pre"] + p["sup"] + p["root"] + p["sub"]
    if tok.lower() in english or onset == "sr":          # Sri is Sanskrit
        return False
    return (tok.startswith("'") or bool(p["gen"]) or p["root"] in ("tsh", "dz", "ny", "zh")
            or (len(onset) >= 2 and onset not in ENGLISH_ONSETS and onset not in ("ng", "kh", "ts")))


def _strong(m, p, english) -> bool:
    """A lone syllable is Wylie only with an apostrophe, a genitive or a 3+ letter onset (Lyle and Zhang aren't)."""
    tok = m.group(0)
    return _anchor(tok, p, english) and ("'" in tok or len(p["pre"] + p["sup"] + p["root"] + p["sub"]) >= 3)


def wylie_runs(text: str, english=frozenset()) -> list[tuple[int, int]]:
    """Spans of space-separated Wylie syllables that contain at least one syllable English can't start with."""
    toks = [(m, _parse(m.group(0))) for m in TOKEN.finditer(text)]
    runs, cur = [], []
    # a quote mark is not a Wylie apostrophe: 'I, the body' stays English ('i would read "ee")
    stop = lambda m: m.group(0).lower().strip("'") in STOP
    for m, p in toks + [(None, None)]:
        joins = p is not None and not stop(m) and (not cur or text[cur[-1][0].end():m.start()] == " ")
        if not joins:
            if len(cur) > 1 and any(_anchor(t.group(0), q, english) for t, q in cur) or \
                    len(cur) == 1 and _strong(*cur[0], english):
                runs.append((cur[0][0].start(), cur[-1][0].end()))
            cur = [(m, p)] if p is not None and not stop(m) else []
        else:
            cur.append((m, p))
    return runs


def _syllable(p, first: bool) -> list[str]:
    """One Wylie syllable as letter units: consonants respelled, the vowel abstract (see VOWELS)."""
    v = p["vow"]
    if p["gen"] or p["suf"] in ("d", "n", "l", "s") or p["post"] == "d":
        v = FRONT.get(v, v)
    suf = {"d": "", "s": "", "'": "", None: ""}.get(p["suf"], p["suf"])
    cons = p["root"] + p["sub"]
    if p["pre"] == "d" and p["root"] == "b" and not p["sub"]:
        cons = "w"                                       # dbang -> wang
    elif not first and not (p["pre"] or p["sup"] or p["sub"]) and p["root"] == "b" and v in "ao":
        cons = "w"                                       # gsal ba -> sel-wah
    elif cons in SUB:
        cons = SUB[cons]
    else:
        cons = ROOT.get(p["root"], p["root"]) + ("" if p["sub"] in ("w", "") else p["sub"])
    return LETTERS.findall(cons) + [v] + LETTERS.findall(suf)


def wylie_sound(run: str) -> str:
    """Western respelling of a Wylie run: syllables joined in pairs (zog-chen), pairs spaced."""
    syls = [_parse(t) for t in run.split()]
    units = [syls[i:i + 2] for i in range(0, len(syls), 2)]
    return " ".join(_render(_syllabify([x for j, p in enumerate(u) for x in _syllable(p, j == 0)])) for u in units)


# ---- spelling: letter units -> hyphenated syllables ------------------------------------------
LETTERS = re.compile(r"ch|sh|zh|ts|ng|.")
VOWELS = set("aāiīuūṛṝḷeoöü") | {"ai", "au", "ee", "oo"}
ONSETS = set("bcdfghjklmnprstvwyz") | {"ch", "sh", "zh", "ts", "tr", "dr", "kr", "gr", "pr", "br", "shr", "bl", "kl",
                                       "gl", "pl", "sl", "fl", "sp", "st", "sk", "sm", "sn", "sw", "kw", "tw", "dw",
                                       "gw", "spr", "str", "skr"}
OPEN = {"ī": "ee", "u": "oo", "ū": "oo", "ü": "oo", "ö": "ur", "ṛ": "ri", "ṝ": "ri", "ḷ": "li", "au": "ow",
        "ee": "ee", "oo": "oo"}


def _syllabify(seq: list[str]) -> list[list]:
    """[onset, vowel, coda] per vowel; each onset the longest English onset its cluster ends with (pahd-mah)."""
    seq = [x for i, x in enumerate(seq) if not (x == "y" and 0 < i < len(seq) - 1 and seq[i - 1] not in VOWELS
                                                and seq[i + 1] in ("i", "ī", "ee"))]          # kyi -> kee
    syls, start = [], 0
    for i, x in enumerate(seq):
        if x not in VOWELS:
            continue
        cluster = seq[start:i]
        if syls:
            k = next(k for k in range(len(cluster) + 1) if k == len(cluster) or "".join(cluster[k:]) in ONSETS)
            syls[-1][2] += [c for j, c in enumerate(cluster[:k]) if not j or c != cluster[j - 1]]  # sattva -> saht-vah
            cluster = cluster[k:]
        syls.append([cluster, x, []])
        start = i + 1
    if not syls:
        return [[seq, "", []]]
    syls[-1][2] += seq[start:]
    return syls


def _vowel(v: str, on: list, coda: list, sanskrit: bool) -> str:
    if v in ("a", "ā"):
        return "ar" if coda[:1] == ["r"] else "ah"
    if v == "e":
        return "ay" if sanskrit or not coda else "e"
    if v == "i":
        return "i" if coda else "ee"
    if v == "o":
        return "o" if coda and coda[0] != "n" else "oh"
    if v == "ai":
        return "ye" if on else "eye"
    return OPEN.get(v, v)


def _render(syls: list[list], sanskrit: bool = False) -> str:
    out = []
    for i, (on, v, coda) in enumerate(syls):
        on = ["n" if i == 0 and c == "ng" else c for c in on]
        v = _vowel(v, on, coda, sanskrit)
        if v == "ar":
            coda = coda[1:]
        if len(on) > 1 and on[-1] == "y":                # only a word's first onset can still hold a glide
            if v == "oo" and not coda and on[-2] != "n":
                v, on = "ew", on[:-1]                    # rgyud -> ghew
            else:
                out.append("".join(on[:-1]) + "ee")      # kee-yen, ghee-yel
                on = ["y"]
        while len(on) > 1 and "".join(on) not in ONSETS:
            on = on[1:]                                  # kshay -> shay
        out.append("".join(on) + v + "".join(coda))
    out = ["gh" + x[1:] if re.match(r"g(e|i|y|ay)", x) else x for x in out]   # espeak: gel -> jel
    return "-".join(out)


# ---- IAST Sanskrit -------------------------------------------------------------------------
IAST_MARKS = set("āīūṛṝḷṅñṭḍṇśṣṃḥ")
UNITS = re.compile(r"ai|au|[kgcjṭḍtdpb]h|.")
PLAIN_UNITS = re.compile(r"ai|au|ee|oo|tsh|ts|dz|ny|ng|sh|zh|lh|[kgcjtdpb]h|.")
CONS = {"kh": "k", "gh": "g", "ṅ": "ng", "c": "ch", "jh": "j", "ñ": "ny", "ṭ": "t", "ṭh": "t", "th": "t",
        "ḍ": "d", "ḍh": "d", "dh": "d", "ṇ": "n", "ph": "p", "bh": "b", "ś": "sh", "ṣ": "sh", "ṃ": "m", "ḥ": "",
        "tsh": "ts", "dz": "z", "lh": "l"}
SPLIT = {"kāya": "kye-yah"}                              # as teachers say it, its own stressed unit


def is_iast(word: str) -> bool:
    return any(c in IAST_MARKS for c in word.lower())


def _letters(u: list[str]) -> list[str]:
    """IAST or plain letter units -> respelled letter units for _syllabify."""
    out = []
    for i, x in enumerate(u):
        nxt = u[i + 1] if i + 1 < len(u) else ""
        if x in VOWELS:
            out.append(x)
        elif x in ("ñ", "ṅ") and nxt and nxt not in VOWELS:
            out.append("n")                              # Mañjuśrī -> mahn-joo-shree, khaṭvāṅga -> kaht-vahn-gah
        elif x == "j" and nxt == "ñ":
            out.append("g")                              # jñ -> gy: prajñā -> prahg-yah
        elif x == "ñ" and i and u[i - 1] == "j":
            out.append("y")
        else:
            out += LETTERS.findall(CONS.get(x, x))
    return out


def _split_compound(w: str, word_fn) -> str:
    for end, sound in SPLIT.items():
        for e in (end, fold_marks(end)):
            if w == e:
                return sound
            if w.endswith(e):
                return f"{word_fn(w[:-len(e)])} {sound}"
    return word_fn(w)


def iast_sound(word: str) -> str:
    return _split_compound(unicodedata.normalize("NFC", word.lower()),
                           lambda w: _render(_syllabify(_letters(UNITS.findall(w))), sanskrit=True))


def fold_marks(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


# ---- phonetic reader -----------------------------------------------------------------------
TIB_START = re.compile(r"^(ny|dz|ts|kh|gy|zh|ky|ng)[aeiouy]")
TIB_END = re.compile(r"(che|tse|dze|nye|gye|kye)$|[^aeiou](she|ye)$")
TIB_CLUSTER = re.compile(r"kh|^lh|[mn]dr|bh|jr|dh|bk|gch|ngp|ngm|ngz|ngt|ngk|ngch|gp|gt|gd|bz|bd|bts|gy|ky|nyi|ny[aou]|dz|tsh")
SKT_END = re.compile(r"(ananda|atman|kaya|yoga|tantra|datta|vakra|ashram|ishvara|deva|raja|gita|sutra|mudra|yana|"
                     r"chitta|bhairava|vidya|marga|shastra|ji)$")


def has_signal(word: str, english, seen_foreign) -> bool:
    """True only when the word shows positive Tibetan/Sanskrit evidence (spec: which words the reader takes)."""
    from e2a.pronounce import _is_known, fold
    w = fold(word)
    if w in seen_foreign:
        return True
    if len(w) < 4 or _is_known(w, english):
        return False
    return bool(TIB_START.match(w) or TIB_END.search(w) or TIB_CLUSTER.search(w) or SKT_END.search(w)
                or re.search(r"[^aeiou](pa|po)$", w) and len(re.findall(r"[aeiou]+", w)) >= 3)


def read_foreign(word: str) -> str:
    return _split_compound(fold_marks(word.lower()), lambda w: _render(_syllabify(_letters(PLAIN_UNITS.findall(w)))))


# ---- the five layers -----------------------------------------------------------------------
def book_signals(texts: list[str], english) -> dict[str, str]:
    """Folded word -> "sanskrit" if seen with accent marks, "wylie" if seen as a 4+ letter syllable of a Wylie
    run, anywhere in the book."""
    from e2a.pronounce import WORD, _is_known, fold
    seen = {}
    for t in texts:
        for w in WORD.findall(t):
            if is_iast(w):
                seen[fold(w)] = "sanskrit"
        for a, b in wylie_runs(t, english):
            for w in WORD.findall(t[a:b]):
                if len(w) >= 4 and not _is_known(fold(w), english):   # "sang rgyas" must not change "sang"
                    seen.setdefault(fold(w), "wylie")
    return seen


def _compound(word: str, table: dict, english) -> str | None:
    """A list word joined to an English word or another list word: buddhafields -> boodda fields."""
    from e2a.pronounce import _is_known, fold
    w = fold(word)
    if _is_known(w, english):                            # shrieked is not shri + eked
        return None
    for i in range(len(w) - 3, 3, -1):
        head, tail = w[:i], w[i:]
        if head in table and (tail in table or _is_known(tail, english)):
            return f"{table[head]} {table.get(tail, word[i:])}"
    return None


def resolve(text: str, book: dict, shared: dict, english, seen_foreign) -> tuple[str, list[tuple[str, str, str]]]:
    """Spoken text and (original, spoken, source) per change: book -> list -> wylie -> sanskrit -> reader."""
    from e2a.pronounce import WORD, fold
    toks = list(WORD.finditer(text))
    spans = []                                           # (start, end, spoken, source)
    longest = max((len(k.split()) for k in {**shared, **book}), default=0)
    i = 0
    while i < len(toks):
        for n in range(min(longest, len(toks) - i), 0, -1):
            run = toks[i:i + n]
            if any(text[a.end():b.start()].strip() for a, b in zip(run, run[1:])):
                continue
            key = " ".join(fold(t.group(0)) for t in run)
            if key in book or key in shared:
                spans.append((run[0].start(), run[-1].end(), book.get(key, shared.get(key)),
                              "book" if key in book else "list"))
                i += n
                break
        else:
            i += 1
    taken = lambda a, b: any(a < e and s < b for s, e, _, _ in spans)
    for a, b in wylie_runs(text, english):
        inside = [sp for sp in spans if a <= sp[0] and sp[1] <= b and (sp[0], sp[1]) != (a, b)]
        spans = [sp for sp in spans if sp not in inside]   # a Wylie run beats list words inside it (chod, shri)
        if not taken(a, b):
            spans.append((a, b, wylie_sound(text[a:b]), "wylie"))
    table = {**shared, **book}
    for t in toks:
        a, b, w = t.start(), t.end(), t.group(0)
        if taken(a, b):
            continue
        if seen_foreign.get(fold(w)) == "wylie" and _parse(w):
            spans.append((a, b, wylie_sound(w), "wylie"))
        elif is_iast(w):
            spans.append((a, b, iast_sound(w), "sanskrit"))
        elif compound := _compound(w, table, english):
            spans.append((a, b, compound, "list"))
        elif has_signal(w, english, seen_foreign):
            spans.append((a, b, read_foreign(w), "reader"))
    spans.sort()
    out, pos = [], 0
    for a, b, spoken, _ in spans:
        out += [text[pos:a], spoken]
        pos = b
    return "".join(out) + text[pos:], [(text[a:b], spoken, src) for a, b, spoken, src in spans]
