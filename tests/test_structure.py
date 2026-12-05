import re

import pytest

from conftest import GARUDA, make_epub
from e2a.epub import load_epub
from e2a.structure import TITLE_PAUSE, build_chapters


def test_split_one_file_into_entries_and_name_children(tmp_path):
    body = ("<p class='h2a' id='ch3'>THE FLIGHT</p>"
            "<p class='h3a' id='sec5'>INTRODUCTION</p><p>intro text</p>"
            "<p class='h3la' id='sec6'>THE FLIGHT</p><p>song text</p>")
    p = make_epub(tmp_path, {"xhtml/c.xhtml": body,
                             "xhtml/x.xhtml": "<p class='h3a' id='i'>INTRODUCTION</p><p>other intro</p>",
                             "xhtml/n.xhtml": "<p>ad</p>"},
                  [("The Flight of the Garuda", "xhtml/c.xhtml#ch3",
                    [("Introduction", "xhtml/c.xhtml#sec5", []), ("The Flight of the Garuda", "xhtml/c.xhtml#sec6", [])]),
                   ("Other", "xhtml/x.xhtml", [("Introduction", "xhtml/x.xhtml#i", [])])])
    chs, unlisted = build_chapters(load_epub(p))
    # parents "The Flight of the Garuda" (#ch3) and "Other" have no text of their own → dropped
    assert [c.title for c in chs if c.read] == ["The Flight of the Garuda — Introduction", "The Flight of the Garuda",
                                                "Other — Introduction"]
    intro = chs[0]
    assert [s.text for s in intro.segments] == ["The Flight of the Garuda — Introduction", "intro text"]
    assert intro.segments[0].pause == TITLE_PAUSE
    assert unlisted == [("xhtml/n.xhtml", 1)]


def test_anchor_on_wrapper_section(tmp_path):
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<p>before</p><section id='s'><h2>Part</h2><p>inside</p></section>"},
                  [("Pre", "xhtml/a.xhtml", []), ("Part", "xhtml/a.xhtml#s", [])])
    chs, _ = build_chapters(load_epub(p))
    assert [[s.text for s in c.segments] for c in chs] == [["Pre", "before"], ["Part", "inside"]]


def test_skip_defaults(tmp_path):
    names = ["Cover", "Title", "Dedication", "Contents", "Preface", "Notes", "Glossaries", "Selected Bibliography",
             "Index of Tibetan Names and Terms", "About the Author", "About Wisdom Publications",
             "Also Available from Wisdom Publications", "Copyright"]
    docs = {f"xhtml/{i}.xhtml": f"<p id='a{i}'>words here</p>" for i in range(len(names))}
    p = make_epub(tmp_path, docs, [(n, f"xhtml/{i}.xhtml#a{i}", []) for i, n in enumerate(names)],
                  meta={"publisher": "Wisdom Publications"})
    chs = build_chapters(load_epub(p))[0]
    read = {c.title: c.read for c in chs}
    assert [n for n in names if read[n]] == ["Dedication", "Preface", "Notes", "Glossaries", "About the Author"]
    assert all(c.reason for c in chs if not c.read)


def test_notes_chapter_uses_notes_mode(tmp_path):
    p = make_epub(tmp_path, {"xhtml/Notes.xhtml": "<p id='notes'>Notes</p><p class='note'><a href='c.xhtml#r1'>1</a>. Text.</p>"},
                  [("Notes", "xhtml/Notes.xhtml#notes", [])])
    assert build_chapters(load_epub(p))[0][0].segments[1].text == "Note 1. Text."


@pytest.mark.skipif(not GARUDA.exists(), reason="real book absent")
def test_garuda_chapters():
    chs, unlisted = build_chapters(load_epub(GARUDA))
    read = [c.title for c in chs if c.read]
    assert "The Flight of the Garuda — Introduction" in read and "Notes" in read
    assert not any(t.startswith(("Index", "Selected Bibliography", "Contents", "Copyright")) for t in read)
    spoken = " ".join(s.text for c in chs if c.read and c.title != "Notes" for s in c.segments)
    assert not re.search(r"[A-Za-z][,.;:!?'\"]?\d", spoken)
    assert 20 <= len(read) <= 32
    assert {"xhtml/Newsletter.xhtml", "xhtml/Halftitle.xhtml"} <= {h for h, _ in unlisted}


def test_anchor_on_body_element(tmp_path):   # final review C1 (Calibre puts the TOC id on <body>)
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<body id='b1'><p>first chapter</p></body>",
                             "xhtml/b.xhtml": "<body id='b2'><p>second chapter</p></body>"},
                  [("One", "xhtml/a.xhtml#b1", []), ("Two", "xhtml/b.xhtml#b2", [])])
    chs, _ = build_chapters(load_epub(p))
    assert [[s.text for s in c.segments] for c in chs] == [["One", "first chapter"], ["Two", "second chapter"]]


def test_unlisted_split_and_long_files_continue_chapter(tmp_path):   # final review C2
    long_text = "<p>" + "word " * 250 + "</p>"
    p = make_epub(tmp_path, {"xhtml/c1.xhtml": "<p id='c'>start</p>",
                             "xhtml/c1_split_001.xhtml": "<p>more of chapter one</p>",
                             "xhtml/ad.xhtml": "<p>buy our books</p>",
                             "xhtml/c1b.xhtml": long_text,
                             "xhtml/c2.xhtml": "<p id='d'>two</p>"},
                  [("One", "xhtml/c1.xhtml#c", []), ("Two", "xhtml/c2.xhtml#d", [])])
    chs, unlisted = build_chapters(load_epub(p))
    texts = [s.text for s in chs[0].segments]
    assert texts[:3] == ["One", "start", "more of chapter one"] and len(texts) == 4
    assert unlisted == [("xhtml/ad.xhtml", 3)]


def test_empty_toc_falls_back_to_spine(tmp_path):   # final review I1
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<h1>Chapter One</h1><p>alpha</p>", "xhtml/b.xhtml": "<p>beta</p>"}, [])
    chs, _ = build_chapters(load_epub(p))
    assert [(c.title, [s.text for s in c.segments][1:]) for c in chs] == [("Chapter One", ["alpha"]), ("Part 2", ["beta"])]


def test_loose_text_and_inline_elements_between_blocks_are_read(tmp_path):
    # Calibre output of The Perfume of Silence: questions in a bare <em>, answers as bare text after an empty <p>
    body = ("<h2 id='c'>The Mother</h2><p> </p><em>Does this create separation? </em>"
            "<p> </p> It is not the experience. It is our interpretation. "
            "<p>A real paragraph.</p><div><p>inside</p>tail of the div's paragraph</div>"
            "<a id='x'></a><!-- note --> after a comment")
    p = make_epub(tmp_path, {"xhtml/a.xhtml": body}, [("The Mother", "xhtml/a.xhtml", [])])
    chs, _ = build_chapters(load_epub(p))
    assert [s.text for s in chs[0].segments] == [
        "The Mother", "Does this create separation?", "It is not the experience. It is our interpretation.",
        "A real paragraph.", "inside", "tail of the div's paragraph", "after a comment"]


def test_a_toc_anchor_inside_loose_text_starts_its_chapter_there(tmp_path):
    body = "<h2>Four</h2>end of four.<br/><a id='c5'/>Five begins. <em>More five.</em>"
    p = make_epub(tmp_path, {"xhtml/a.xhtml": body}, [("Four", "xhtml/a.xhtml", []), ("Five", "xhtml/a.xhtml#c5", [])])
    chs, _ = build_chapters(load_epub(p))
    assert [[s.text for s in c.segments] for c in chs] == [["Four", "end of four."], ["Five", "Five begins. More five."]]


def test_loose_styles_images_and_page_numbers_are_not_read(tmp_path):
    body = ("<style>p{color:red}</style><svg><title>Cover image</title></svg><span epub:type='pagebreak'>1</span>"
            "<h1>Ch</h1>Hello<center>CHAPTER ONE</center><center>The Beginning</center>")
    p = make_epub(tmp_path, {"xhtml/a.xhtml": body}, [("Ch", "xhtml/a.xhtml", [])])
    chs, _ = build_chapters(load_epub(p))
    assert [s.text for s in chs[0].segments] == ["Ch", "Hello", "CHAPTER ONE", "The Beginning"]


def test_a_long_run_of_loose_lines_is_fast(tmp_path):   # final review: len(p) per item was quadratic
    import time
    p = make_epub(tmp_path, {"xhtml/a.xhtml": "<em>a b</em> text <br/>" * 20000}, [("Ch", "xhtml/a.xhtml", [])])
    ep, t = load_epub(p), time.perf_counter()
    build_chapters(ep)
    assert time.perf_counter() - t < 3


def test_a_toc_entry_pointing_at_a_page_number_still_starts_its_chapter(tmp_path):
    body = "<p>first</p>more one <span epub:type='pagebreak' id='p2'>2</span>two text"
    p = make_epub(tmp_path, {"xhtml/a.xhtml": body}, [("One", "xhtml/a.xhtml", []), ("Two", "xhtml/a.xhtml#p2", [])])
    chs, _ = build_chapters(load_epub(p))
    assert [[s.text for s in c.segments] for c in chs] == [["One", "first", "more one"], ["Two", "two text"]]
