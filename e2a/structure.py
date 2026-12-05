"""Split spine documents into chapters by TOC anchors; pick read/skip defaults."""
import copy
import posixpath
from collections import Counter
from urllib.parse import unquote

from lxml import etree, html

from e2a.clean import EPUB_TYPE, _is_note_ref, is_heading, local, segments_for
from e2a.epub import Epub
from e2a.model import Chapter, Segment, TocEntry

TITLE_PAUSE = 1.5
CONTINUATION_WORDS = 200  # an unlisted spine file this long is treated as more of the current chapter
BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "div", "section", "article", "aside",
          "figure", "table", "pre", "dd", "dt", "header", "footer", "ol", "ul", "dl", "nav", "main", "center",
          "address", "details", "summary"}
UNSPOKEN = {"style", "script", "svg", "math"}   # loose ones are never read
LEAF_ALWAYS = {"figure", "table"}
SKIP_EXACT = {"cover": "cover", "title": "title page", "title page": "title page", "half title": "title page",
              "halftitle": "title page", "copyright": "copyright", "copyright page": "copyright",
              "contents": "table of contents", "table of contents": "table of contents"}


def _parse(data: bytes):
    doc = etree.fromstring(data, etree.XMLParser(recover=True))
    return doc if doc is not None else html.fromstring(data)


def _body(doc):
    return next((e for e in doc.iter() if local(e) == "body"), doc)


def _is_leaf(el) -> bool:
    return local(el) in LEAF_ALWAYS or not any(local(d) in BLOCKS for d in el.iterdescendants())


def _unspoken(el) -> bool:
    return local(el) in UNSPOKEN or "pagebreak" in (el.get(EPUB_TYPE) or "") or el.get("role") == "doc-pagebreak"


def _walk(el, on_id, on_leaf, splits=lambda id_: False):
    """Visit containers for ids, emit leaf blocks in document order. Text and inline elements between blocks
    (Calibre writes whole paragraphs as bare text under <body>) are emitted as one paragraph per run; a run
    is split where an id that splits(id) (a TOC anchor) begins."""
    run = [el.text or ""]

    def flush():
        p, last = etree.Element("p"), None
        for item in run:
            if not isinstance(item, str):
                p.append(item)
                last = item
            elif last is not None:
                last.tail = (last.tail or "") + item
            else:
                p.text = (p.text or "") + item
        run.clear()
        if "".join(p.itertext()).strip():
            on_leaf(p)
        else:
            for e in p.iterdescendants():
                if isinstance(e.tag, str) and e.get("id"):
                    on_id(e.get("id"))

    for child in el:
        if isinstance(child.tag, str):
            name = local(child)
            if name in BLOCKS or not _is_leaf(child):
                flush()
                if name in BLOCKS and _is_leaf(child):
                    on_leaf(child)
                else:
                    if child.get("id"):
                        on_id(child.get("id"))
                    _walk(child, on_id, on_leaf, splits)
            else:
                ids = [e.get("id") for e in child.iter() if isinstance(e.tag, str) and e.get("id")]
                if any(map(splits, ids)):
                    flush()
                if _unspoken(child):
                    for id_ in ids:   # a TOC entry may point at a page number
                        on_id(id_)
                else:
                    c = copy.deepcopy(child)
                    c.tail = None
                    run.append(c)
        run.append(child.tail or "")
    flush()


def _skip_reason(title: str, publisher: str | None) -> str | None:
    t = " ".join(title.lower().split())
    if t in SKIP_EXACT:
        return SKIP_EXACT[t]
    if t.startswith("index"):
        return "index"
    if "bibliography" in t:
        return "bibliography"
    if t.startswith("also available") or "newsletter" in t or t == "about the publisher" \
            or (publisher and t == f"about {publisher.lower()}"):
        return "publisher page"
    return None


def _heading_title(doc) -> str | None:
    found = []
    _walk(_body(doc), lambda _: None, lambda b: found.append(b) if not found and is_heading(b) else None)
    return " ".join("".join(found[0].itertext()).split()) or None if found else None


def _spine_toc(ep: Epub) -> list[TocEntry]:
    """Fallback when the TOC is empty or points at a single file: one chapter per spine file."""
    out = []
    for n, href in enumerate(ep.spine, 1):
        try:
            title = _heading_title(_parse(ep.read(href)))
        except KeyError:
            continue
        out.append(TocEntry(title or f"Part {n}", href, None, 0, None))
    return out


def build_chapters(ep: Epub) -> tuple[list[Chapter], list[tuple[str, int]]]:
    toc = ep.toc
    if len({t.href for t in toc}) < 2 and len(ep.spine) >= 2:
        toc = _spine_toc(ep)
    by_file: dict[str, list[int]] = {}
    for i, t in enumerate(toc):
        by_file.setdefault(t.href, []).append(i)
    anchors = {(t.href, t.anchor): i for i, t in enumerate(toc) if t.anchor}

    blocks: dict[int, list] = {}
    order: list[int] = []
    unlisted: list[tuple[str, int]] = []
    note_targets: Counter = Counter()
    current: int | None = None

    def start(i):
        nonlocal current
        if i not in blocks:
            blocks[i] = []
            order.append(i)
        current = i

    for href in ep.spine:
        try:
            doc = _parse(ep.read(href))
        except KeyError:
            continue
        for a in doc.iter():
            if local(a) == "a" and a.get("href") and _is_note_ref(a):
                path = unquote(a.get("href")).partition("#")[0]
                if path:
                    note_targets[posixpath.normpath(posixpath.join(posixpath.dirname(href), path))] += 1
        if href not in by_file:
            words = len("".join(_body(doc).itertext()).split())
            if current is None or ("_split_" not in href and words <= CONTINUATION_WORDS):
                unlisted.append((href, words))
                continue
        for i in by_file.get(href, []):
            if not toc[i].anchor:
                start(i)
        pending: list[str] = []

        def on_id(id_):
            if (href, id_) in anchors:
                pending.append(id_)

        def on_leaf(block):
            ids = pending + [e.get("id") for e in block.iter() if isinstance(e.tag, str) and e.get("id")]
            pending.clear()
            for id_ in ids:
                if (href, id_) in anchors:
                    start(anchors[(href, id_)])
            if current is not None:
                blocks[current].append(block)

        if _body(doc).get("id"):
            on_id(_body(doc).get("id"))
        _walk(_body(doc), on_id, on_leaf, lambda id_: (href, id_) in anchors)

    counts = Counter(t.title for t in toc)
    notes_file = note_targets.most_common(1)[0][0] if note_targets else None
    chapters: list[Chapter] = []
    for i in order:
        t = toc[i]
        parent = toc[t.parent] if t.parent is not None else None
        if parent and t.title == parent.title:
            title = parent.title
        elif parent and counts[t.title] > 1:
            title = f"{parent.title} — {t.title}"
        else:
            title = t.title
        bl = blocks[i]
        if bl and (is_heading(bl[0]) or " ".join("".join(bl[0].itertext()).split()).lower() == t.title.lower()):
            bl = bl[1:]
        notes = t.title.strip().lower() in ("notes", "endnotes") or t.href == notes_file
        segs, omitted = segments_for(bl, notes=notes)
        if not segs:
            continue
        reason, j = None, i
        while j is not None and reason is None:
            reason = _skip_reason(toc[j].title, ep.meta.publisher)
            j = toc[j].parent
        cid = f"{t.href}#{t.anchor}" if t.anchor else t.href
        chapters.append(Chapter(cid, title, reason is None, reason, [Segment(title, TITLE_PAUSE)] + segs, omitted))
    return chapters, unlisted
