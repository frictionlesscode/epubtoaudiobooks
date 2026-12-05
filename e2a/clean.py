"""Turn leaf HTML blocks into spoken segments (text + pause)."""
import copy
import re
import unicodedata

from lxml import etree

from e2a.model import Segment

PARAGRAPH, VERSE, STANZA, HEADING, SECTION = 0.75, 0.45, 0.9, 1.0, 1.5
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
NOTE_REF_TEXT = re.compile(r"^\s*[\[(]?[\d*†‡§]+[\])]?\s*$")
ROMAN = re.compile(r"^M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
JUNK_ALT = {"", "image", "img", "picture", "figure", "cover"}
TABLE_NOTE = "A table follows in the print edition; it is omitted here."


def local(el) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def classes(el) -> list[str]:
    return (el.get("class") or "").split()


def is_heading(el) -> bool:
    return bool(re.fullmatch(r"h[1-6]", local(el))) or any(re.match(r"h\d", c) for c in classes(el))


def is_verse(el) -> bool:
    return any(re.search(r"poem|verse|stanza", c) for c in classes(el))


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split())


def _drop(el) -> None:
    """Remove el but keep its tail text."""
    parent, tail = el.getparent(), el.tail or ""
    prev = el.getprevious()
    if prev is not None:
        prev.tail = (prev.tail or "") + tail
    else:
        parent.text = (parent.text or "") + tail
    parent.remove(el)


def _is_note_ref(a) -> bool:
    if "noteref" in (a.get(EPUB_TYPE) or "") or "doc-noteref" in (a.get("role") or ""):
        return True
    return "#" in (a.get("href") or "") and bool(NOTE_REF_TEXT.match(_text(a) or "x"))


def _text_before(block, el) -> str:
    out = []
    for node in block.iter():
        if node is el:
            break
        out.append(node.text or "")
        if node is not block and el not in node.iterancestors():
            out.append(node.tail or "")
    return "".join(out)


def _strip_refs(block, notes: bool) -> None:
    for span in [e for e in block.iter() if "pagebreak" in (e.get(EPUB_TYPE) or "") or e.get("role") == "doc-pagebreak"]:
        _drop(span)
    refs = [a for a in block.iter() if local(a) == "a" and _is_note_ref(a)]
    for i, a in enumerate(refs):
        if notes and i == 0 and not _text_before(block, a).strip():
            num = _text(a)
            a.tail = a.tail or ""
            if not a.tail.startswith("."):
                a.tail = "." + a.tail
            for c in list(a):
                a.remove(c)
            a.text = f"Note {num}"
            continue
        parent = a.getparent()
        _drop(a)
        if local(parent) == "sup" and not _text(parent):
            _drop(parent)
    # ponytail: bare <sup>12</sup> markers are dropped; a real exponent (10<sup>6</sup>) would be too
    for sup in [e for e in block.iter() if local(e) == "sup" and len(e) == 0 and NOTE_REF_TEXT.match(e.text or "")]:
        _drop(sup)


def _lines(el) -> list[str]:
    """Text of el, split at <br>."""
    def walk(e):
        parts = [e.text or ""]
        for c in e:
            parts.append("\n" if local(c) == "br" else walk(c))
            parts.append(c.tail or "")
        return "".join(parts)
    return [t for t in (normalize_text(l) for l in walk(el).split("\n")) if t]


def normalize_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s)   # accents stay: pronunciation reads them, synth strips them
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"\b(\d\d)(\d\d)\s*–\s*(\d\d)\b(?!\d)", r"\1\2 to \1\3", s)
    s = re.sub(r"(\d+)\s*–\s*(\d+)", r"\1 to \2", s)
    s = re.sub(r"\s*—\s*", ", ", s)
    return " ".join(s.split())


def uncap(s: str) -> str:
    """All-caps words are said as words, not spelled out. Runs after chant detection, which needs the capitals."""
    # ponytail: real acronyms (USA) become Usa; add an allowlist if a book needs it
    return re.sub(r"\b[^\W\d_]{2,}\b", lambda m: m.group(0).capitalize()
                  if m.group(0).isupper() and not ROMAN.match(m.group(0)) else m.group(0), s)


def _img_kind(img) -> str:
    try:
        w, h = int(img.get("width") or 0), int(img.get("height") or 0)
    except ValueError:
        w, h = 0, 0
    if h and (h <= 4 or w / h > 20):
        return "rule"
    if w and h and w <= 60 and h <= 60:
        return "ornament"
    return "figure"


def _alt(img) -> str | None:
    alt = " ".join((img.get("alt") or "").split())
    if alt.lower() in JUNK_ALT or len(alt) <= 3 or re.search(r"\.\w{3,4}$", alt):
        return None
    return alt


def _src(img) -> str:
    return re.sub(r"^(\.\./)+", "", img.get("src") or "?")


def _image_block(el, imgs) -> tuple[list[Segment], list[str]]:
    kinds = [_img_kind(i) for i in imgs]
    figures = [i for i, k in zip(imgs, kinds) if k == "figure"]
    if not figures:
        return ([Segment("", SECTION)] if "ornament" in kinds else []), []
    cap = next((c for c in el.iter() if local(c) == "figcaption"), None)
    caption = normalize_text(_text(cap)) if cap is not None and _text(cap) else _alt(figures[0])
    if caption:
        return [Segment(f"Figure: {normalize_text(caption).rstrip('.')}.", PARAGRAPH)], []
    return [], [f"figure: {_src(i)}" for i in figures]


def _table(el) -> tuple[list[Segment], list[str]]:
    rows = [[normalize_text(_text(c)) for c in tr if local(c) in ("td", "th")]
            for tr in el.iter() if local(tr) == "tr"]
    if len(rows) > 6 or max((len(r) for r in rows), default=0) > 4:
        return [Segment(TABLE_NOTE, PARAGRAPH)], [f"table ({len(rows)} rows)"]
    if not rows:
        return [], []
    head = rows[0]
    if len(rows) == 1:
        return [Segment("; ".join(head) + ".", PARAGRAPH)], []
    return [Segment("; ".join(f"{h}: {v}" for h, v in zip(head, r)) + ".", PARAGRAPH) for r in rows[1:]], []


def segments_for(blocks: list, *, notes: bool = False) -> tuple[list[Segment], list[str]]:
    segs: list[Segment] = []
    omitted: list[str] = []
    for i, block in enumerate(blocks):
        if local(block) == "table":
            s, o = _table(block)
            segs += s
            omitted += o
            continue
        el = copy.deepcopy(block)
        _strip_refs(el, notes)
        imgs = [e for e in el.iter() if local(e) == "img"]
        lines = [] if local(el) == "figure" else _lines(el)
        if imgs and not lines:
            s, o = _image_block(el, imgs)
            segs += s
            omitted += o
            continue
        if not lines:
            continue
        if is_heading(el):
            pause = HEADING
        elif is_verse(el):
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None
            end = any(re.search(r"-(bs|last|end)$", c) for c in classes(el)) or nxt is None or not is_verse(nxt)
            pause = STANZA if end else VERSE
        else:
            pause = PARAGRAPH
        segs += [Segment(t, VERSE) for t in lines[:-1]] + [Segment(lines[-1], pause)]
        omitted += [f"figure: {_src(im)}" for im in imgs if _img_kind(im) == "figure"]
    return segs, omitted
