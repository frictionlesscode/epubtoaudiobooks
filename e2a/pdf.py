"""Read a text PDF: lines with their fonts and positions, cleaned of page furniture, symbol fonts and footnotes."""
import re
import statistics
from difflib import SequenceMatcher
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from pathlib import Path

import pymupdf

from e2a.clean import HEADING, PARAGRAPH, STANZA, VERSE, normalize_text
from e2a.epub import fill_meta
from e2a.model import Book, BookError, BookMeta, Chapter, Segment
from e2a.pronounce import _is_known, fold
from e2a.structure import TITLE_PAUSE, _skip_reason

MARGIN = 0.08          # top/bottom share of the page where headers and footers live
HIDDEN = 3.0           # text this small (pt) is an invisible marker, not reading text
REF_MARK = re.compile(r"[\d*†‡]+")
PAGE_NO = re.compile(r"(\d+|[ivxlcdm]+)", re.I)


@dataclass
class Line:
    page: int; x0: float; y0: float; x1: float; y1: float
    page_w: float; page_h: float
    text: str; size: float; font: str; bold: bool; italic: bool


def extract_lines(doc) -> tuple[list[Line], dict[int, list[tuple]]]:
    """One Line per PDF text line (pages numbered from 1), plus each page's image rectangles."""
    lines, images = [], {}
    for pno, page in enumerate(doc, 1):
        w, h = page.rect.width, page.rect.height
        images[pno] = [tuple(i["bbox"]) for i in page.get_image_info()]
        for block in page.get_text("dict")["blocks"]:
            for ln in block.get("lines", []):
                spans = [s for s in ln["spans"] if not (s["flags"] & 1 and REF_MARK.fullmatch(s["text"].strip()))]
                text = unicodedata.normalize("NFKC", "".join(s["text"] for s in spans))
                if not text.strip():
                    continue
                main = max(spans, key=lambda s: len(s["text"].strip()))
                x0, y0, x1, y1 = ln["bbox"]
                lines.append(Line(pno, x0, y0, x1, y1, w, h, text, round(main["size"], 1), main["font"],
                                  bool(main["flags"] & 16) or "bold" in main["font"].lower(),
                                  bool(main["flags"] & 2) or "italic" in main["font"].lower()))
    return lines, images


def body_size(lines: list[Line]) -> float:
    sizes = Counter()
    for l in lines:
        sizes[l.size] += len(l.text.strip())
    return sizes.most_common(1)[0][0] if sizes else 10.0


def _bad_chars(text: str) -> int:
    return sum(unicodedata.category(c) in ("Cc", "Co", "Cn") and c != "\t" for c in text)


def _in_margin(l: Line) -> bool:
    return l.y0 < MARGIN * l.page_h or l.y1 > (1 - MARGIN) * l.page_h


def _furniture_key(text: str) -> str:
    return " ".join(re.sub(r"\d+", " ", text).split()).casefold()


def clean_lines(lines: list[Line]) -> tuple[list[Line], list[Line], dict[str, int]]:
    """Split lines into body and footnotes, dropping furniture (running heads, footers, page numbers) and
    garbage (symbol/script fonts that extract as control characters, invisible text)."""
    font_chars, font_bad = Counter(), Counter()
    for l in lines:
        font_chars[l.font] += len(l.text)
        font_bad[l.font] += _bad_chars(l.text)
    bad_fonts = {f for f in font_chars if font_bad[f] > font_chars[f] / 2}
    is_garbage = lambda l: l.font in bad_fonts or _bad_chars(l.text) > 0.3 * len(l.text) or l.size < HIDDEN
    kept = [l for l in lines if not is_garbage(l)]
    garbage = len(lines) - len(kept)

    # ponytail: any margin line repeated on 3+ pages is furniture; running heads change per chapter, so no % floor
    pages_with = defaultdict(set)
    for l in kept:
        if _in_margin(l):
            pages_with[_furniture_key(l.text)].add(l.page)
    repeated = lambda l: (_in_margin(l) and _furniture_key(l.text) != ""   # bare numbers are judged below
                          and len(pages_with[_furniture_key(l.text)]) >= 3)
    # a short chapter's running head shows on only 1-2 pages, but it sits where the other running heads sit
    slots = {(l.size, l.font, round(l.y0)) for l in kept if repeated(l)}
    in_slot = lambda l: _in_margin(l) and any((l.size, l.font, round(l.y0) + dy) in slots for dy in (-1, 0, 1))
    head = lambda l: repeated(l) or in_slot(l)
    centre = lambda l: (l.y0 + l.y1) / 2
    beside_text = lambda l: any(o is not l and o.page == l.page and abs(centre(o) - centre(l)) < 3 and not head(o)
                                for o in kept)   # a contents entry's page number, not the page's own
    is_furniture = lambda l: head(l) or (_in_margin(l) and bool(PAGE_NO.fullmatch(l.text.strip()))
                                         and not beside_text(l))
    n = len(kept)
    kept = [l if not _bad_chars(l.text) else replace(l, text=" ".join("".join(" " if _bad_chars(c) else c
                                                                           for c in l.text).split()))
            for l in kept if not is_furniture(l)]
    furniture = n - len(kept)

    size = body_size(kept)
    last_big = {}
    for l in kept:
        if l.size >= size - 0.5:
            last_big[l.page] = max(last_big.get(l.page, 0.0), l.y0)
    is_note = lambda l: (l.size <= size - 1 and not l.bold and l.y0 > 0.6 * l.page_h
                         and l.page in last_big and l.y0 > last_big[l.page])
    return ([l for l in kept if not is_note(l)], [l for l in kept if is_note(l)],
            {"furniture": furniture, "garbage": garbage})


CLOSERS = tuple(".,;:!?\"”’)-—")


@dataclass
class Para:
    page: int
    text: str
    kind: str        # "text" | "verse" | "heading" | "caption"
    size: float
    bold: bool


def _rows(lines: list[Line]) -> list[Line]:
    """Lines side by side on one baseline (a contents title and its page number) become one line."""
    out: list[Line] = []
    for l in sorted(lines, key=lambda l: (l.page, round((l.y0 + l.y1) / 2))):
        prev = out[-1] if out else None
        if prev and prev.page == l.page and abs((prev.y0 + prev.y1) / 2 - (l.y0 + l.y1) / 2) < 3:
            first, second = (prev, l) if prev.x0 <= l.x0 else (l, prev)
            main = max(prev, l, key=lambda x: len(x.text.strip()))
            out[-1] = replace(main, x0=first.x0, x1=max(prev.x1, l.x1),
                              text=f"{first.text.strip()} {second.text.strip()}")
        else:
            out.append(l)
    return out


def _known(w: str, english) -> bool:
    return w in english or _is_known(w, english)


def _join(left: str, right: str, english) -> str:
    """Join two lines; an end-of-line hyphen goes unless both halves are words and the joined word isn't."""
    left, right = left.rstrip(), right.strip()
    m = re.search(r"([^\W\d_]+)-$", left)
    if m and right[:1].isalpha():
        head = re.match(r"[^\W\d_]+", right).group(0)
        a, b = fold(m.group(1)), fold(head)
        keep = a in english and b in english and not _known(a + b, english)   # halves exact: padmasam is no word
        return left + right if keep else left[:-1] + right
    return f"{left} {right}"


def paragraphs(lines: list[Line], english, images: dict[int, list[tuple]] | None = None) -> list[Para]:
    images = images or {}
    lines = _rows(lines)
    size = body_size(lines)
    fonts = Counter()
    for l in lines:
        fonts[l.font] += len(l.text)
    body_font = fonts.most_common(1)[0][0] if fonts else ""
    body = [l for l in lines if abs(l.size - size) < 0.5]
    gaps = [b.y0 - a.y0 for a, b in zip(body, body[1:]) if a.page == b.page and 0 < b.y0 - a.y0 < 3 * size]
    spacing = statistics.median(gaps) if gaps else 1.4 * size
    widths = [l.x1 - l.x0 for l in body]
    column = statistics.median(widths) if widths else 300.0
    left = {}
    for p in {l.page for l in body}:
        left[p] = Counter(round(l.x0) for l in body if l.page == p).most_common(1)[0][0]
    margin = min(left.values(), default=0)

    def picture_page(l):
        return sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in images.get(l.page, [])) > 0.5 * l.page_w * l.page_h

    def under_image(l):
        return any(y1 - 5 <= l.y0 <= y1 + 40 and l.x0 < x1 and l.x1 > x0 for x0, y0, x1, y1 in images.get(l.page, []))

    def kind(l):
        words = len(l.text.split())
        if words <= 12 and (picture_page(l) or under_image(l)):
            return "caption"
        if words <= 12 and (l.size >= size + 1.5 or (l.bold and l.size >= size - 0.5)):
            return "heading"
        short = (l.x1 - l.x0 < 0.6 * column or l.x0 - margin > 3 * size) and l.font != body_font   # short or centred
        if short and (l.italic or (l.text == l.text.upper() and any(c.isalpha() for c in l.text))):
            return "verse?"
        return "text"

    kinds = [kind(l) for l in lines]
    for i, k in enumerate(kinds):   # verse needs company: a lone short italic line is just text
        if k == "verse?":
            run = (i > 0 and kinds[i - 1] in ("verse?", "verse")) or (i + 1 < len(kinds) and kinds[i + 1] == "verse?")
            kinds[i] = "verse" if run else "text"

    paras: list[Para] = []
    prev = None
    for l, k in zip(lines, kinds):
        last = paras[-1] if paras else None
        if k == "text" and last and last.kind == "text" and prev is not None:
            if prev.page == l.page:
                brk = (l.y0 - prev.y0 > 1.5 * spacing or l.x0 - left.get(l.page, l.x0) > 0.8 * size)
            else:
                brk = (prev.text.rstrip().endswith((".", "?", "!", '"', "”"))
                       or l.x0 - left.get(l.page, l.x0) > 0.8 * size)
            brk = brk or abs(l.size - prev.size) >= 0.5 or l.font != prev.font and not (l.italic or prev.italic)
            # wrapped prose fills the line; a short line with no closing punctuation, followed by a capital, is a
            # list or contents entry
            brk = brk or (prev.x1 - prev.x0 < 0.85 * column and not prev.text.rstrip().endswith(CLOSERS)
                          and l.text.lstrip()[:1].isupper())
            if not brk:
                last.text = _join(last.text, l.text, english)
                prev = l
                continue
        if (k == "verse" and last and last.kind == "verse" and last.text.endswith("-") and prev is not None
                and abs(prev.size - l.size) < 0.5):
            last.text = _join(last.text, l.text, english)   # a word broken across two verse lines
            prev = l
            continue
        if k == "heading" and last and last.kind == "heading" and prev is not None and prev.page == l.page \
                and abs(prev.size - l.size) < 0.5 and l.y0 - prev.y1 < 0.6 * l.size:
            last.text = f"{last.text} {l.text.strip()}"   # a title wrapped onto two lines
            prev = l
            continue
        paras.append(Para(l.page, " ".join(l.text.split()), k, l.size, l.bold))
        prev = l
    return paras


def para_segments(paras: list[Para]) -> tuple[list[Segment], list[str]]:
    segs, omitted = [], []
    for i, p in enumerate(paras):
        text = normalize_text(p.text)
        if not text:
            continue
        if p.kind == "caption":
            omitted.append(f"picture: {text}")
            continue
        if p.kind == "verse":
            nxt = paras[i + 1] if i + 1 < len(paras) else None
            pause = VERSE if nxt and nxt.kind == "verse" and abs(nxt.size - p.size) < 0.5 else STANZA
        else:
            pause = HEADING if p.kind == "heading" else PARAGRAPH
        segs.append(Segment(text, pause))
    return segs, omitted


PART_WORDS = 4500      # about 30 minutes of audio
CONTENTS = {"contents", "table of contents", "table of content"}
ENTRY = re.compile(r"(\D+?)\s+(\d{1,4})(?=\s|$)")


def _key(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", fold(text)).split())


def _chapter(n: int, title: str, paras: list[Para], publisher: str | None, reason: str | None = None,
             page: int | None = None) -> Chapter:
    segs, omitted = para_segments(paras)
    reason = reason or _skip_reason(title, publisher)
    page = page or (paras[0].page if paras else 0)
    return Chapter(f"p{page}#{n}", title, reason is None, reason, [Segment(title, TITLE_PAUSE)] + segs, omitted)


def _listed(key: str, entries: set[str]) -> bool:
    """In the contents, exactly or but for a typo ("INURY"); "d offerings" and "g offerings" stay apart."""
    return key in entries or any(abs(len(e) - len(key)) <= 3 and SequenceMatcher(None, key, e).ratio() >= 0.97
                                 for e in entries)


def _contents(paras: list[Para]) -> tuple[int, int, set[str]] | None:
    """(start, end, entry keys) of a printed contents page: its heading, then title + page-number pairs."""
    start = next((i for i, p in enumerate(paras) if p.kind == "heading" and _key(p.text) in CONTENTS), None)
    if start is None:
        return None
    head = paras[start]
    end, entries = start + 1, []
    while end < len(paras) and paras[end].page <= head.page + 2 and not (paras[end].kind == "heading" and (
            paras[end].size >= head.size - 0.5 or _key(paras[end].text) in entries)):   # the first chapter
        found = [_key(t) for t, _ in ENTRY.findall(paras[end].text)]
        if not found and len(paras[end].text.split()) <= 12:   # a contents page that lists titles without numbers
            found = [_key(paras[end].text)]
        entries += found
        end += 1
    return (start, end, set(entries)) if len(entries) >= 3 else None


def _bookmark_starts(paras: list[Para], toc: list) -> list[tuple[int, str]]:
    """(para index, title) per bookmark: the matching heading on its page, else the page's first paragraph."""
    out = []
    for _, title, page in toc:
        on_page = [i for i, p in enumerate(paras) if p.page == page]
        hit = next((i for i in on_page if paras[i].kind == "heading" and _key(paras[i].text) == _key(title)),
                   on_page[0] if on_page else None)
        if hit is not None and hit not in [i for i, _ in out]:
            out.append((hit, " ".join(title.split())))
    return sorted(out)


CHAPTER_WORDS = 2 * PART_WORDS   # about an hour: a longer "chapter" means the headings chosen were too few


def _heading_starts(paras: list[Para]) -> list[tuple[int, str]]:
    """Chapter starts from heading sizes seen on 2+ pages (a title page doesn't count): the largest size whose
    chapters all stay under an hour, else the largest size. Bigger repeated headings start chapters too."""
    pages = defaultdict(set)
    for p in paras:
        if p.kind == "heading":
            pages[p.size].add(p.page)
    sizes = sorted((s for s, pg in pages.items() if len(pg) >= 2), reverse=True)

    def at(size):
        return [(i, " ".join(p.text.split())) for i, p in enumerate(paras)
                if p.kind == "heading" and p.size >= size and p.size in sizes]

    def longest(starts):
        ends = [i for i, _ in starts[1:]] + [len(paras)]
        return max(sum(len(p.text.split()) for p in paras[a:b]) for (a, _), b in zip(starts, ends))

    return next((at(s) for s in sizes if longest(at(s)) <= CHAPTER_WORDS), at(sizes[0]) if sizes else [])


def pdf_chapters(paras: list[Para], toc: list, notes: list[Para],
                 publisher: str | None = None) -> tuple[list[Chapter], str]:
    """Chapters from bookmarks, else headings matching a printed contents page, else the largest repeated heading
    size, else fixed parts. Text before the first chapter is "Front matter"; footnotes end in "Notes"."""
    starts: list[tuple[int, str]] = []
    contents: tuple[int, int, set[str]] | None = None
    source = ""
    if len(toc) >= 2:
        starts, source = _bookmark_starts(paras, toc), "bookmarks"
    if not starts and (contents := _contents(paras)):
        s, e, entries = contents
        hits = [i for i in range(e, len(paras)) if paras[i].kind == "heading" and _listed(_key(paras[i].text), entries)]
        if len({_key(paras[i].text) for i in hits}) >= len(entries) / 2:
            starts, source = [(i, " ".join(paras[i].text.split())) for i in hits], "headings + contents page"
        else:
            contents = None
    if not starts:
        starts = _heading_starts(paras)
        source = "headings" if starts else source

    chapters: list[Chapter] = []
    n = lambda: len(chapters) + 1
    if not starts:
        source, part, count = "fixed parts", [], 0
        for p in paras:
            part.append(p)
            count += len(p.text.split())
            if count >= PART_WORDS:
                chapters.append(_chapter(n(), f"Part {n()}", part, publisher))
                part, count = [], 0
        if part:
            chapters.append(_chapter(n(), f"Part {n()}", part, publisher))
    else:
        first = min(starts[0][0], contents[0] if contents else len(paras))
        if first > 0:
            chapters.append(_chapter(n(), "Front matter", paras[:first], publisher))
        if contents:
            s, e, _ = contents
            chapters.append(_chapter(n(), " ".join(paras[s].text.split()), paras[s + 1:starts[0][0]], publisher,
                                     "table of contents", paras[s].page))
        ends = [i for i, _ in starts[1:]] + [len(paras)]
        for (a, title), b in zip(starts, ends):
            own_heading = paras[a].kind == "heading" and _key(paras[a].text) == _key(title)
            chapters.append(_chapter(n(), title, paras[a + 1 if own_heading else a:b], publisher, page=paras[a].page))
    if notes:
        chapters.append(_chapter(n(), "Notes", notes, publisher))
    return chapters, source


NOTE_START = re.compile(r"\d{1,3}\s+\S")


def footnote_paras(lines: list[Line], english) -> list[Para]:
    """One paragraph per footnote: a new one starts at each line that begins with its number."""
    groups: list[list[Line]] = []
    for l in lines:
        if not groups or NOTE_START.match(l.text.strip()):
            groups.append([])
        groups[-1].append(l)
    return [p for g in groups for p in paragraphs(g, english)]


def _cover(doc) -> bytes | None:
    """Page 1's picture when it fills most of the page, else page 1 drawn about 1000px tall."""
    page = doc[0]
    area = page.rect.width * page.rect.height
    for info in page.get_image_info(xrefs=True):
        x0, y0, x1, y1 = info["bbox"]
        if (x1 - x0) * (y1 - y0) > 0.5 * area and info.get("xref"):
            img = doc.extract_image(info["xref"])
            if img and img.get("ext") in ("png", "jpeg", "jpg"):
                return img["image"]
    zoom = 1000 / page.rect.height
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def load_pdf(path: Path, english) -> Book:
    try:
        doc = pymupdf.open(path)
    except Exception as e:   # pymupdf raises its own FileDataError and friends
        raise BookError(f"broken PDF: {e}") from e
    with doc:   # closed even on a rejection: an open handle stops the queue moving the file out of the inbox
        return _load(doc, path, english)


def _load(doc, path: Path, english) -> Book:
    if not doc.is_pdf or not len(doc):
        raise BookError("broken PDF: no pages")
    if sum(len(page.get_text().strip()) > 200 for page in doc) < 0.1 * len(doc):
        raise BookError("scanned PDF (no text layer); OCR is not supported")
    md = doc.metadata or {}
    title, _, subtitle = (md.get("title") or "").partition(":")
    author = (md.get("author") or "").strip()
    meta = fill_meta(BookMeta(title.strip(), subtitle.strip() or None, [author] if author else [], None, None, None,
                              None, None), Path(path))
    lines, images = extract_lines(doc)
    body, foot, counts = clean_lines(lines)
    chapters, source = pdf_chapters(paragraphs(body, english, images), doc.get_toc(), footnote_paras(foot, english),
                                    meta.publisher)
    notes = [f"Chapters: from {source}", f"Dropped: {counts['furniture']} page header/footer lines, "
                                          f"{counts['garbage']} unreadable symbol-font lines"]
    return Book(meta, chapters, [], _cover(doc), notes)
