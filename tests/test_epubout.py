import zipfile

from conftest import make_pdf

from e2a.book import load_book
from e2a.clean import HEADING, PARAGRAPH
from e2a.epubout import write_epub
from e2a.model import Book, BookMeta, Chapter, Segment
from e2a.structure import TITLE_PAUSE

JPEG = b"\xff\xd8\xff\xe0fake jpeg"


def book(cover=None):
    meta = BookMeta("Test Book", "Sub", ["Ann Author"], None, None, None, None, "en", [])
    ch1 = Chapter("p1#1", "One", True, None,
                  [Segment("One", TITLE_PAUSE), Segment("First words here.", PARAGRAPH)], [])
    ch2 = Chapter("p5#2", "Notes", False, "notes",
                  [Segment("Notes", TITLE_PAUSE), Segment("A Part", HEADING), Segment("A & B <c>", PARAGRAPH),
                   Segment("", PARAGRAPH)], [])
    return Book(meta, [ch1, ch2], [], cover, [])


def segment_texts(ch):
    return [s.text for s in ch.segments]


def test_write_epub_roundtrips(tmp_path):
    out = write_epub(book(), tmp_path / "b.epub")
    bk = load_book(out)
    assert [c.title for c in bk.chapters] == ["One", "Notes"]
    assert "A & B <c>" in segment_texts(bk.chapters[1])
    assert "First words here." in segment_texts(bk.chapters[0])
    assert bk.meta.title == "Test Book" and bk.meta.authors == ["Ann Author"]


def test_write_epub_mimetype_first(tmp_path):
    first = zipfile.ZipFile(write_epub(book(), tmp_path / "b.epub")).infolist()[0]
    assert first.filename == "mimetype" and first.compress_type == zipfile.ZIP_STORED


def test_write_epub_cover(tmp_path):
    out = write_epub(book(cover=JPEG), tmp_path / "b.epub")
    opf = zipfile.ZipFile(out).read("OEBPS/content.opf").decode()
    assert 'properties="cover-image"' in opf
    assert load_book(out).cover == JPEG


def test_write_epub_from_real_pdf_book(tmp_path):
    pdf = load_book(make_pdf(tmp_path))
    again = load_book(write_epub(pdf, tmp_path / "b.epub"))
    assert len(again.chapters) == len(pdf.chapters)
