import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np
import pytest

GARUDA = Path(r"D:\Books\The Flight of the Garuda_ The Dzogchen Tradition of Tibetan Buddhism (eng)"
              r"\The Flight of the Garuda_ The Dzogchen Tradition of Tibetan Buddhism - Keith Dowman.epub")

XHTML = ('<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml" '
         'xmlns:epub="http://www.idpf.org/2007/ops"><head><title>x</title></head><body>{}</body></html>')


def _nav_ol(items):
    lis = "".join(f'<li><a href="{h}">{escape(t)}</a>{_nav_ol(c) if c else ""}</li>' for t, h, c in items)
    return f"<ol>{lis}</ol>"


def _ncx_points(items, counter):
    out = ""
    for t, h, c in items:
        counter[0] += 1
        out += (f'<navPoint id="n{counter[0]}" playOrder="{counter[0]}"><navLabel><text>{escape(t)}</text></navLabel>'
                f'<content src="{h}"/>{_ncx_points(c, counter)}</navPoint>')
    return out


def make_epub(tmp_path, docs, toc, *, meta=None, nav=True, cover=b"\xff\xd8fake"):
    meta = {"title": "Test Book", **(meta or {})}
    path = Path(tmp_path) / "book.epub"
    md = [f"<dc:title>{escape(meta['title'])}</dc:title>"]
    if "creator" in meta:
        md.append(f"<dc:creator>{escape(meta['creator'])}</dc:creator>")
    if "publisher" in meta:
        md.append(f"<dc:publisher>{escape(meta['publisher'])}</dc:publisher>")
    if "date" in meta:
        md.append(f"<dc:date>{meta['date']}</dc:date>")
    md.append('<dc:identifier id="uid">uuid:1234</dc:identifier>')
    if "isbn" in meta:
        md.append(f"<dc:identifier>{meta['isbn']}</dc:identifier>")
    if "description" in meta:
        md.append(f"<dc:description>{escape(meta['description'])}</dc:description>")
    md += [f"<dc:subject>{escape(s)}</dc:subject>" for s in meta.get("subjects", [])]
    md.append("<dc:language>en</dc:language>")
    if cover:
        md.append('<meta name="cover" content="cover-img"/>')
    items = [f'<item id="d{i}" href="{h}" media-type="application/xhtml+xml"/>' for i, h in enumerate(docs)]
    items.append('<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>')
    if nav:
        items.append('<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>')
    if cover:
        items.append('<item id="cover-img" href="images/cover.jpg" media-type="image/jpeg"/>')
    spine = "".join(f'<itemref idref="d{i}"/>' for i in range(len(docs)))
    opf = ('<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">'
           '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">' + "".join(md) + "</metadata>"
           "<manifest>" + "".join(items) + f'</manifest><spine toc="ncx">{spine}</spine></package>')
    ncx = ('<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><navMap>'
           + _ncx_points(toc, [0]) + "</navMap></ncx>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
                   '<rootfiles><rootfile full-path="OEBPS/package.opf" media-type="application/oebps-package+xml"/>'
                   "</rootfiles></container>")
        z.writestr("OEBPS/package.opf", opf)
        z.writestr("OEBPS/toc.ncx", ncx)
        if nav:
            z.writestr("OEBPS/nav.xhtml", XHTML.format(f'<nav epub:type="toc">{_nav_ol(toc)}</nav>'))
        for h, body in docs.items():
            doc = XHTML.format(body) if not body.startswith("<body") else XHTML.replace("<body>{}</body>", body)
            z.writestr(f"OEBPS/{h}", doc)
        if cover:
            z.writestr("OEBPS/images/cover.jpg", cover)
    return path


@pytest.fixture
def fake_tts(monkeypatch, tmp_path):
    import e2a.cli as cli

    class Fake:
        made: list[int] = []                 # threads of each narrator built
        spoken: list[tuple[int, str]] = []   # (threads, text) per synth call

        def __init__(self, *a, sid=26, speed=1.0, threads=8, **k):
            self.sid, self.speed, self.threads = sid, speed, threads
            Fake.made.append(threads)

        max_chars = 400

        def set_threads(self, n):
            self.threads = n

        def synth(self, text):
            Fake.spoken.append((self.threads, text))
            return np.zeros(2400, np.float32)

    monkeypatch.setattr(cli, "Narrator", Fake)

    def no_align(*a, **k):
        from e2a.align import AlignError
        raise AlignError("disabled in tests")
    monkeypatch.setattr(cli, "align", no_align, raising=False)
    monkeypatch.setattr(cli.power, "set_priority", lambda m: None)   # leave the test run's priority alone
    monkeypatch.setattr(cli, "ensure_model", lambda d: tmp_path)
    monkeypatch.setattr(cli, "load_lexicon_words", lambda d: {"words", "here", "again", "preface", "a"})
    return Fake


def make_pdf(tmp_path, name="book.pdf", title="Test Book:Sub", author="Ann Author", chapters=("One", "Two", "Three")):
    """A small text PDF: a picture cover page, then a page per chapter with an 18pt heading, body text, a footer,
    and a footnote on the second chapter page."""
    import pymupdf
    w, h = 432.0, 648.0
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 60), False)
    pix.clear_with(200)
    doc.new_page(width=w, height=h).insert_image(pymupdf.Rect(0, 0, w, h), stream=pix.tobytes("png"))
    words = "The quick reader goes on through this page of plain words and more words. " * 8
    for n, ch in enumerate(chapters, 2):
        page = doc.new_page(width=w, height=h)
        page.insert_text((60, 120), f"Chapter {ch}", fontname="hebo", fontsize=18)
        page.insert_textbox(pymupdf.Rect(60, 150, 380, 450), words, fontname="helv", fontsize=10)
        page.insert_text((60, 0.96 * h), f"{n} Running Footer", fontname="helv", fontsize=8)
        if n == 3:
            page.insert_text((60, 0.85 * h), "1 A footnote about the source.", fontname="helv", fontsize=8)
    doc.set_metadata({"title": title, "author": author})
    path = Path(tmp_path) / name
    doc.save(path)
    return path
