from pathlib import Path

import pytest

from conftest import GARUDA, make_epub
from e2a.epub import find_cover, isbn_from_filename, load_epub


def test_metadata_from_opf(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p id='a'>Hi</p>"}, [("A", "xhtml/a.xhtml#a", [])],
                  meta={"title": "The Flight of the Garuda: The Dzogchen Tradition of Tibetan Buddhism",
                        "creator": "Keith Dowman", "publisher": "Wisdom Publications",
                        "date": "2012-08-18T23:00:00+00:00", "isbn": "isbn:9780861718535",
                        "description": "<div><p>Dzogchen is <b>great</b>.</p><p> </p><p>Second.</p></div>",
                        "subjects": ["Buddhism", "Meditation", "Published:"]})
    m = load_epub(p).meta
    assert (m.title, m.subtitle) == ("The Flight of the Garuda", "The Dzogchen Tradition of Tibetan Buddhism")
    assert m.authors == ["Keith Dowman"] and m.publisher == "Wisdom Publications"
    assert m.year == "2012" and m.isbn == "9780861718535"
    assert m.description == "Dzogchen is great.\n\nSecond."
    assert m.genres == ["Buddhism", "Meditation"]


def test_nested_toc_flattened(tmp_path):
    p = make_epub(tmp_path, {"xhtml/c.xhtml": "<p id='ch3'>x</p><p id='sec5'>y</p>"},
                  [("Garuda", "xhtml/c.xhtml#ch3", [("Introduction", "xhtml/c.xhtml#sec5", [])])])
    toc = load_epub(p).toc
    assert [(t.title, t.anchor, t.depth, t.parent) for t in toc] == [("Garuda", "ch3", 0, None), ("Introduction", "sec5", 1, 0)]
    assert toc[0].href == "xhtml/c.xhtml"


def test_ncx_only_toc(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p id='a'>x</p>"}, [("A", "xhtml/a.xhtml#a", [])], nav=False)
    assert [t.title for t in load_epub(p).toc] == ["A"]


def test_sparse_metadata(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p>x</p>"}, [("A", "xhtml/a.xhtml", [])],
                  meta={"title": "Plain"}, cover=None)
    e = load_epub(p)
    assert e.meta.subtitle is None and e.meta.isbn is None and e.meta.description is None and e.cover is None
    assert e.meta.authors == []


def test_cover_and_isbn_fallbacks(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p>x</p>"}, [("A", "xhtml/a.xhtml", [])], meta={"title": "Plain"}, cover=None)
    (tmp_path / "Other Book.jpg").write_bytes(b"other")
    assert find_cover(load_epub(p).cover, load_epub(p).meta, p) == (None, "missing")
    (tmp_path / "Cover.JPG").write_bytes(b"img")
    assert find_cover(load_epub(p).cover, load_epub(p).meta, p) == (b"img", "folder: Cover.JPG")
    assert isbn_from_filename("Dowman - Garuda 978-0-86171-853-5.epub") == "9780861718535"
    assert isbn_from_filename("Book 1234567890123.epub") is None


def test_cover_from_epub(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p>x</p>"}, [("A", "xhtml/a.xhtml", [])])
    assert find_cover(load_epub(p).cover, load_epub(p).meta, p) == (b"\xff\xd8fake", "epub")


@pytest.mark.skipif(not GARUDA.exists(), reason="real book absent")
def test_garuda_reads():
    e = load_epub(GARUDA)
    assert len(e.toc) == 37 and e.cover is not None and e.meta.isbn == "9780861718535"
    assert e.toc[4].href == "xhtml/Preface.xhtml" and e.toc[4].anchor == "pre"


SAMPLE = ("Being Guru Rinpoche_A Commentary on Nuden Dorje's Terma -- James Low, Trafford Publishing -- 2006 -- "
          "Trafford Holdings Ltd_ _ Trafford Publishing -- isbn13 9781412204637 -- book.pdf")


def test_meta_from_long_filename():
    from e2a.epub import meta_from_filename
    assert meta_from_filename(SAMPLE) == {"title": "Being Guru Rinpoche", "subtitle": "A Commentary on Nuden Dorje's Terma",
                                          "author": "James Low", "publisher": "Trafford Publishing", "year": "2006"}
    assert meta_from_filename("Plain Book.epub") == {"title": "Plain Book"}


def test_fill_meta_never_overwrites():
    from e2a.epub import fill_meta
    from e2a.model import BookMeta
    m = fill_meta(BookMeta("Being Guru Rinpoche", None, ["K. Dowman"], None, None, None, None, None), Path(SAMPLE))
    assert m.authors == ["K. Dowman"] and m.publisher == "Trafford Publishing" and m.year == "2006"
    assert m.subtitle == "A Commentary on Nuden Dorje's Terma"
    stem = BookMeta(Path(SAMPLE).stem, None, [], None, None, None, None, None)
    assert fill_meta(stem, Path(SAMPLE)).title == "Being Guru Rinpoche"
    other = fill_meta(BookMeta("Another Title", None, [], None, None, None, None, None), Path(SAMPLE))
    assert other.title == "Another Title" and other.subtitle is None and other.authors == ["James Low"]


def test_meta_from_author_dash_title_filename():
    from e2a.epub import fill_meta, meta_from_filename
    from e2a.model import BookMeta
    assert meta_from_filename("Lyle McDonald - The Protein Book.pdf") == {"title": "The Protein Book",
                                                                          "author": "Lyle McDonald"}
    empty = BookMeta("", None, [], None, None, None, None, None)
    m = fill_meta(empty, Path("Lyle McDonald - A Guide to Flexible Dieting.pdf"))
    assert (m.title, m.authors) == ("A Guide to Flexible Dieting", ["Lyle McDonald"])
    kept = fill_meta(BookMeta("", None, ["Lyle McDonald"], None, None, None, None, None),
                     Path("Lyle McDonald - Optimal Nutrition Injury Recovery.pdf"))
    assert (kept.title, kept.authors) == ("Optimal Nutrition Injury Recovery", ["Lyle McDonald"])
