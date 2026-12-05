from lxml import etree

from conftest import XHTML
from e2a.clean import HEADING, PARAGRAPH, SECTION, STANZA, VERSE, normalize_text, segments_for, uncap


def blocks(html):
    doc = etree.fromstring(XHTML.format(html).encode())
    return list(doc.find("{http://www.w3.org/1999/xhtml}body"))


def texts(html, **kw):
    return [s.text for s in segments_for(blocks(html), **kw)[0] if s.text]


def test_footnote_refs_removed():
    assert texts('<p>upon Kuntu Zangpo,<sup><a href="Notes.xhtml#en70" id="ren70">70</a></sup> who</p>') == ["upon Kuntu Zangpo, who"]
    assert texts('<p>x<a epub:type="noteref" href="#n1">*</a> y</p>') == ["x y"]


def test_note_backlink_becomes_note_number():
    html = ('<p class="note" id="en1"><span class="hide"> </span><a href="Chapter01.xhtml#ren1">1</a>.'
            '<span class="spacec"/> The introduction.</p>')
    assert texts(html, notes=True) == ["Note 1. The introduction."]


def test_pagebreaks_and_hidden_whitespace_dropped():
    assert texts('<p><span epub:type="pagebreak" id="page_100" title="100"/>When you observe</p>') == ["When you observe"]


def test_diacritics_caps_dashes_dates():
    assert uncap(normalize_text("HŪṂ! Avalokiteśvara")) == "Hūṃ! Avalokiteśvara"   # accents kept for pronunciation
    assert uncap(normalize_text("INTRODUCTION to Part II")) == "Introduction to Part II"
    assert normalize_text("Khyentse Wangpo (1820–92)") == "Khyentse Wangpo (1820 to 1892)"
    assert normalize_text("songs 4–7") == "songs 4 to 7"
    assert normalize_text("was — and still is — renowned") == "was, and still is, renowned"
    assert normalize_text("Kunzang’s “pure”") == "Kunzang's \"pure\""


def test_verse_pauses():
    segs, _ = segments_for(blocks('<p class="poem">line one</p><p class="poem-bs">line two</p><p class="normal">prose</p>'))
    assert [s.pause for s in segs] == [VERSE, STANZA, PARAGRAPH]
    segs, _ = segments_for(blocks('<p>a<br/>b</p>'))
    assert [(s.text, s.pause) for s in segs] == [("a", VERSE), ("b", PARAGRAPH)]


def test_images():
    segs, om = segments_for(blocks(
        '<p>a</p><p class="imagec"><img alt="image" height="2" width="500" src="../images/line.jpg"/></p>'
        '<p>b</p><p class="image"><img alt="image" height="17" width="33" src="../images/common.jpg"/></p><p>c</p>'
        '<figure><img src="f.png" width="600" height="400" alt="image"/><figcaption>The nine vehicles</figcaption></figure>'
        '<p><img src="g.png" width="600" height="400" alt="image"/></p>'))
    assert [(s.text, s.pause) for s in segs] == [("a", PARAGRAPH), ("b", PARAGRAPH), ("", SECTION), ("c", PARAGRAPH),
                                                 ("Figure: The nine vehicles.", PARAGRAPH)]
    assert om == ["figure: g.png"]


def test_meaningful_alt_text_is_read():
    assert texts('<p><img src="g.png" width="600" height="400" alt="A mandala of five buddhas"/></p>') == \
        ["Figure: A mandala of five buddhas."]


def test_tables():
    small = '<table><tr><th>Term</th><th>Meaning</th></tr><tr><td>rigpa</td><td>presence</td></tr></table>'
    assert texts(small) == ["Term: rigpa; Meaning: presence."]
    big = "<table>" + "<tr><td>a</td><td>b</td></tr>" * 12 + "</table>"
    t, om = segments_for(blocks(big))
    assert t[0].text == "A table follows in the print edition; it is omitted here." and om == ["table (12 rows)"]


def test_headings_get_heading_pause():
    segs, _ = segments_for(blocks('<p class="h4b"><i>Song One</i></p><p>text</p>'))
    assert [(s.text, s.pause) for s in segs] == [("Song One", HEADING), ("text", PARAGRAPH)]


def test_two_letter_small_caps_lead_in():
    assert uncap(normalize_text("IN The First Years OF the work, Part II")) == "In The First Years Of the work, Part II"


def test_bracketed_and_role_noterefs_removed():   # final review I3
    assert texts('<p>24 percent.<a role="doc-noteref" href="24_Notes.xhtml#n1">[1]</a> The</p>') == ["24 percent. The"]
    assert texts('<p>a claim<sup>12</sup> here, the 1<sup>st</sup> time</p>') == ["a claim here, the 1st time"]
