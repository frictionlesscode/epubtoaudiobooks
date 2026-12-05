"""Write a plain EPUB3 from a Book (a PDF's chapters), so PDFs can get a read-along EPUB too."""
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from lxml import etree
from lxml.builder import ElementMaker

from e2a.clean import HEADING
from e2a.model import Book

XHTML_NS, OPS_NS = "http://www.w3.org/1999/xhtml", "http://www.idpf.org/2007/ops"
H = ElementMaker(namespace=XHTML_NS, nsmap={None: XHTML_NS, "epub": OPS_NS})
CONTAINER = ('<?xml version="1.0" encoding="utf-8"?><container version="1.0" '
             'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')


def _page(title: str, *body) -> bytes:
    return etree.tostring(H.html(H.head(H.title(title)), H.body(*body)), xml_declaration=True, encoding="utf-8",
                          doctype="<!DOCTYPE html>")


def write_epub(book: Book, out: Path) -> Path:
    meta, out = book.meta, Path(out)
    files = {}
    for n, ch in enumerate(book.chapters, 1):
        body = [H.h1(ch.title)]
        for s in ch.segments[1:]:   # segments[0] is the spoken chapter title
            if s.text:
                body.append((H.h2 if s.pause >= HEADING else H.p)(s.text))
        files[f"c{n:03}.xhtml"] = _page(ch.title, *body)
    nav = H.nav(H.ol(*[H.li(H.a(ch.title, href=f"c{n:03}.xhtml")) for n, ch in enumerate(book.chapters, 1)]))
    nav.set(f"{{{OPS_NS}}}type", "toc")
    files["nav.xhtml"] = _page(meta.title, nav)
    cover = None
    if book.cover:
        cover = "cover.png" if book.cover.startswith(b"\x89PNG") else "cover.jpg"
        files[cover] = book.cover

    O = ElementMaker(namespace="http://www.idpf.org/2007/opf",
                     nsmap={None: "http://www.idpf.org/2007/opf", "dc": "http://purl.org/dc/elements/1.1/"})
    D = ElementMaker(namespace="http://purl.org/dc/elements/1.1/")
    title = f"{meta.title}: {meta.subtitle}" if meta.subtitle else meta.title
    uid = uuid.uuid5(uuid.NAMESPACE_URL, "|".join([title, *meta.authors]))
    md = O.metadata(D.identifier(f"urn:uuid:{uid}", id="uid"), D.title(title), D.language(meta.language or "en"),
                    *[D.creator(a) for a in meta.authors],
                    O.meta(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), property="dcterms:modified"))
    items = [O.item(id="nav", href="nav.xhtml", properties="nav", **{"media-type": "application/xhtml+xml"})]
    items += [O.item(id=f"c{n:03}", href=f"c{n:03}.xhtml", **{"media-type": "application/xhtml+xml"})
              for n in range(1, len(book.chapters) + 1)]
    if cover:
        items.append(O.item(id="cover", href=cover, properties="cover-image",
                            **{"media-type": "image/png" if cover.endswith("png") else "image/jpeg"}))
    spine = O.spine(*[O.itemref(idref=f"c{n:03}") for n in range(1, len(book.chapters) + 1)])
    opf = O.package(md, O.manifest(*items), spine, version="3.0", **{"unique-identifier": "uid"})

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", etree.tostring(opf, xml_declaration=True, encoding="utf-8"))
        for name, data in files.items():
            z.writestr(f"OEBPS/{name}", data)
    return out
