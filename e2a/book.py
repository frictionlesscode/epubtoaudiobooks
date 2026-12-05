"""One Book record for any source file."""
import zipfile
from pathlib import Path

from lxml import etree

from e2a.epub import fill_meta, load_epub
from e2a.model import Book, BookError
from e2a.pdf import load_pdf
from e2a.structure import build_chapters

__all__ = ["Book", "BookError", "load_book"]


def load_book(path: Path, english=frozenset()) -> Book:
    path = Path(path)
    kind = path.suffix.lower()
    if kind == ".epub":
        try:
            ep = load_epub(path)
            try:
                chs, unlisted = build_chapters(ep)
            finally:
                ep.zf.close()   # the queue moves the file afterwards
        except (zipfile.BadZipFile, KeyError, AttributeError, etree.XMLSyntaxError) as e:
            raise BookError(f"broken EPUB: {e}") from e
        return Book(fill_meta(ep.meta, path), chs, unlisted, ep.cover, ["Chapters: from the table of contents"])
    if kind == ".pdf":
        return load_pdf(path, english)
    raise BookError(f"unsupported file type: {path.suffix or '(none)'}")
