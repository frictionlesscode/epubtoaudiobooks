import pymupdf
import pytest

from e2a.pdf import Line, body_size, clean_lines, extract_lines

W, H = 432.0, 648.0


def L(page, y0, text, size=9.6, font="Palatino-Roman", bold=False, italic=False, x0=58.7, x1=380.0):
    return Line(page, x0, y0, x1, y0 + size, W, H, text, size, font, bold, italic)


def body_pages(n, start=1):
    return [L(p, 71 + 14 * i, f"Body text line {i} on page {p} with enough words.") for p in range(start, start + n)
            for i in range(10)]


def test_footer_with_page_number_is_furniture():
    lines = body_pages(4) + [L(p, 0.95 * H, f"{p + 11} Being Guru Rinpoche", size=8.5) for p in range(1, 5)]
    body, notes, counts = clean_lines(lines)
    assert not [l for l in body if "Guru" in l.text] and counts["furniture"] == 4 and len(body) == 40


def test_running_chapter_heads_dropped_first_lines_kept():   # Review Focus 1
    heads = ([L(p, 47.8, "Introduction: Some Aspects of Tantra", size=8.5) for p in range(1, 4)] +
             [L(p, 47.8, "A. First Prayers", size=8.5) for p in range(4, 8)] +
             [L(p, 47.8, str(p + 10), size=8.5, x0=379.7) for p in range(1, 8)])
    unique_top = L(8, 40, "A real line that happens to sit high on one page.")
    body, _, counts = clean_lines(body_pages(20) + heads + [unique_top])
    texts = {l.text for l in body}
    assert "Introduction: Some Aspects of Tantra" not in texts and "A. First Prayers" not in texts
    assert unique_top.text in texts and counts["furniture"] == 14 and len(body) == 201


def test_digitless_footer_dropped():   # Review Focus 1
    lines = body_pages(5) + [L(p, 0.94 * H, "Being Guru Rinpoche", size=8.5) for p in range(1, 6)]
    body, _, counts = clean_lines(lines)
    assert not [l for l in body if "Guru" in l.text] and counts["furniture"] == 5


def test_symbol_font_dropped():
    sym = [L(1, 250 + 23 * i, "\x10\x14\x04\x01\r \t\x01\x06#\x13\x01\x15", size=16, font="XenoTypeTibetanNew")
           for i in range(4)]
    clean_one = L(1, 400, "OK", size=16, font="XenoTypeTibetanNew")
    body, _, counts = clean_lines(body_pages(2) + sym + [clean_one])
    assert not [l for l in body if l.font == "XenoTypeTibetanNew"] and counts["garbage"] == 5


def test_hidden_text_dropped_and_control_marks_stripped():
    hidden = L(1, 67, "Commentary on the Vidyadhara Guru Sadhana", size=1.0, font="BellMTBold", bold=True)
    head = L(1, 148, "A.\x01 First Prayers", size=18, font="BellMTBold", bold=True)
    body, _, _ = clean_lines(body_pages(2) + [hidden, head])
    assert "A. First Prayers" in {l.text for l in body} and hidden.text not in {l.text for l in body}


def test_footnotes_split_out():
    page = body_pages(1) + [L(1, 590.9, "5 See Chapter 1 of Simply Being (James Low: Vajra Press, 1998)", size=8),
                            L(1, 601, "and its sequel.", size=8)]
    chant_page = ([L(2, 360 + 13 * i, "OG MIN CHOE KYI YING KYI PHO DRANG NA", size=8, font="ArialRoundedMTBold",
                     bold=True) for i in range(4)] +
                  [L(2, 438 + 14 * i, "In the palace of Akanishta", size=11, font="Baskerville-Italic", italic=True)
                   for i in range(4)])
    body, notes, _ = clean_lines(page + chant_page + body_pages(3, start=3))
    assert [l.text for l in notes] == ["5 See Chapter 1 of Simply Being (James Low: Vajra Press, 1998)", "and its sequel."]
    assert sum("OG MIN" in l.text for l in body) == 4
    assert body_size(body) == 9.6


def test_extract_lines_from_real_pdf():
    doc = pymupdf.open()
    for n in range(2):
        page = doc.new_page(width=W, height=H)
        page.insert_text((60, 120), f"Chapter {n + 1}", fontname="hebo", fontsize=18)
        page.insert_htmlbox(pymupdf.Rect(60, 200, 380, 260), "<p>The ﬁrst word<sup>3</sup> after</p>")
        page.insert_text((60, 300), "Plain body text in Helvetica.", fontname="helv", fontsize=10)
    lines, images = extract_lines(doc)
    assert images == {1: [], 2: []}
    title = next(l for l in lines if l.text == "Chapter 1")
    assert title.page == 1 and title.size == 18 and title.bold and not title.italic
    sup = next(l for l in lines if "word" in l.text)
    assert sup.text == "The first word after"
    plain = next(l for l in lines if l.text.startswith("Plain") and l.page == 2)
    assert plain.size == 10 and not plain.bold and plain.page_h == H


def test_italic_footnote_kept_bold_chant_at_page_foot_is_not_a_note():
    page = body_pages(1) + [L(1, 579.9, "2 Alex Wayman: Yoga of the Guhyasamajatantra.", size=8, font="Palatino-Italic",
                              italic=True), L(1, 591.2, "(Motilal Banarsidass, 1991)", size=8)]
    chants = [L(2, 120, "Body line above the chant.")] + [
        L(2, 564.6 + 13 * i, "NA MO CHI NANG SANG WAI MANDAL KOD DE BUL", size=8, font="ArialRoundedMTBold", bold=True)
        for i in range(3)]
    _, notes, _ = clean_lines(page + chants + body_pages(3, start=3))
    assert [l.text for l in notes] == ["2 Alex Wayman: Yoga of the Guhyasamajatantra.", "(Motilal Banarsidass, 1991)"]


from e2a.clean import HEADING, PARAGRAPH, STANZA, VERSE
from e2a.pdf import Para, para_segments, paragraphs


def lines_at(page, texts, x0=58.7, start=71, step=13.6, **kw):
    return [L(page, start + step * i, t, x0=x0, **kw) for i, t in enumerate(texts)]


def test_hyphen_joins_across_lines():
    paras = paragraphs(lines_at(1, ["A lotus sur-", "rounded by light."]), {"a", "lotus", "surrounded", "by", "light"})
    assert [p.text for p in paras] == ["A lotus surrounded by light."]


def test_real_compound_keeps_hyphen():
    paras = paragraphs(lines_at(1, ["She is self-", "aware now."]), {"she", "is", "self", "aware", "now"})
    assert paras[0].text == "She is self-aware now."


def test_unknown_halves_join():
    assert paragraphs(lines_at(1, ["From Padmasam-", "bhava on."]), {"from", "on"})[0].text == "From Padmasambhava on."


def test_paragraph_breaks_at_indent_and_continues_across_page():
    page1 = lines_at(1, ["First paragraph starts", "and goes on"]) + [L(1, 71 + 13.6 * 2, "A new one, indented,", x0=70.0),
                                                                     L(1, 71 + 13.6 * 3, "runs to the page end and")]
    page2 = lines_at(2, ["continues here.", "Still the same."], x0=46.2) + [L(2, 71 + 13.6 * 2, "Next.", x0=57.5)]
    paras = paragraphs(page1 + page2, set())
    assert [p.text for p in paras] == ["First paragraph starts and goes on",
                                       "A new one, indented, runs to the page end and continues here. Still the same.",
                                       "Next."]


def test_italic_short_lines_are_verse_and_caps_chant_lines_stay_separate():
    body = lines_at(1, ["Some prose line that is long enough to set the column width here.",
                        "More prose that is also a full line of the column width."])
    chant = lines_at(1, ["OG MIN CHOE KYI YING", "DUE SUM SANG GYE KUN"], start=200, size=8, font="ArialRoundedMTBold",
                     bold=True, x1=200)
    verse = lines_at(1, ["In the palace of Akanishta", "I pray to you my root guru."], start=260, size=11,
                     font="Baskerville-Italic", italic=True, x1=250)
    paras = paragraphs(body + chant + verse + lines_at(1, ["After."], start=320), set())
    assert [(p.kind, p.text) for p in paras[1:]] == [
        ("verse", "OG MIN CHOE KYI YING"), ("verse", "DUE SUM SANG GYE KUN"),
        ("verse", "In the palace of Akanishta"), ("verse", "I pray to you my root guru."), ("text", "After.")]
    segs, _ = para_segments(paras)
    assert [s.pause for s in segs] == [PARAGRAPH, VERSE, STANZA, VERSE, STANZA, PARAGRAPH]


def test_heading_detected_by_size_and_bold_and_row_merged():
    lines = ([L(1, 148, "A. First Prayers", size=18, font="BellMTBold", bold=True, x0=161.7),
              L(1, 209, "Invocation of the Guru", size=10, font="BellMTBold", bold=True, x0=172.4)] +
             lines_at(1, ["Body text follows here."], start=240) +
             [L(2, 141, "Preface", size=12, font="BellMTBold", bold=True), L(2, 140.2, "7", size=11, x0=382.7)])
    paras = paragraphs(lines, set())
    assert [(p.kind, p.text) for p in paras] == [("heading", "A. First Prayers"), ("heading", "Invocation of the Guru"),
                                                 ("text", "Body text follows here."), ("heading", "Preface 7")]
    assert paras[0].size == 18 and paras[0].bold
    assert para_segments(paras)[0][0].pause == HEADING


def test_caption_on_picture_page_is_omitted():
    lines = lines_at(1, ["Prose before."]) + [L(2, 540, "Padmasambhava and his consorts", x0=120, x1=300)]
    paras = paragraphs(lines, set(), {1: [], 2: [(32, 116, 393, 521)]})
    segs, omitted = para_segments(paras)
    assert omitted == ["picture: Padmasambhava and his consorts"]
    assert not [s for s in segs if "consorts" in s.text]


def test_centered_prayer_lines_are_verse_even_when_wide():
    body = lines_at(1, ["Some prose line that is long enough to set the column width here."] * 6, x1=380)
    prayer = [L(2, 438 + 14 * i, t, size=11, font="Baskerville-Italic", italic=True, x0=115, x1=332)
              for i, t in enumerate(["who have the nature of all buddhas of the three times,",
                                     "the one who directly shows me my mind as dharmakaya."])]
    chant = [L(2, 380 + 13 * i, "RANG SEM CHOE KUR NGON SUM TON DZAD PAI", size=8, font="ArialRoundedMTBold", bold=True,
               x0=118, x1=328) for i in range(2)]
    assert [p.kind for p in paragraphs(body + chant + prayer, set())] == ["text", "verse", "verse", "verse", "verse"]


def test_hyphen_halves_must_be_whole_words():
    english = {"from", "on", "padma", "bha"}   # "padmasam" looks like an inflection of "padma"; it isn't a word
    assert paragraphs(lines_at(1, ["From Padmasam-", "bhava on."]), english)[0].text == "From Padmasambhava on."


def test_verse_line_ending_in_hyphen_joins_the_next():
    body = lines_at(1, ["Some prose line that is long enough to set the column width here."] * 6)
    verse = [L(2, 438 + 14 * i, t, size=11, font="Baskerville-Italic", italic=True, x0=115, x1=250)
             for i, t in enumerate(["thoughts flow down, u-ru-ru. The melo-", "dy of your voice.", "Next line."])]
    assert [p.text for p in paragraphs(body + verse, set())][1:] == [
        "thoughts flow down, u-ru-ru. The melody of your voice.", "Next line."]


from e2a.book import BookError
from e2a.pdf import load_pdf, pdf_chapters
from e2a.structure import TITLE_PAUSE


def P(page, text, kind="text", size=9.6, bold=False):
    return Para(page, text, kind, size, bold)


def HD(page, text, size=18.0):
    return P(page, text, "heading", size, True)


def titles(chs):
    return [(c.title, c.read) for c in chs]


def test_bookmarks_win():
    paras = [P(1, "Before."), HD(2, "One"), P(2, "One text."), P(3, "Two starts mid page."), P(3, "More two.")]
    chs, source = pdf_chapters(paras, [[1, "One", 2], [1, "Two", 3]], [])
    assert source == "bookmarks" and titles(chs) == [("Front matter", True), ("One", True), ("Two", True)]
    assert [s.text for s in chs[1].segments] == ["One", "One text."] and chs[1].segments[0].pause == TITLE_PAUSE
    assert [s.text for s in chs[2].segments] == ["Two", "Two starts mid page.", "More two."]
    assert chs[1].id == "p2#2"


def test_contents_page_drives_chapters():
    paras = [HD(1, "Table of Content"), HD(1, "Preface 7", 12), HD(1, "Introduction 11", 12), HD(1, "A. First Prayers 31", 12),
             HD(2, "Preface"), P(2, "Preface text."), HD(3, "Introduction"), P(3, "Intro text."),
             HD(3, "False Heading", 12), P(3, "More intro."), HD(4, "A. First Prayers"), P(4, "Prayers.")]
    chs, source = pdf_chapters(paras, [], [])
    assert source == "headings + contents page"
    assert titles(chs) == [("Table of Content", False), ("Preface", True), ("Introduction", True),
                           ("A. First Prayers", True)]
    assert chs[0].reason == "table of contents"
    assert "False Heading" in [s.text for s in chs[2].segments]


def test_contents_entries_joined_into_one_paragraph_still_match():
    paras = [HD(1, "Contents"), P(1, "a. The Four Reflections 42 b. Refuge 47 c. Seven Branch Practice 48"),
             HD(2, "a. The Four Reflections", 12), P(2, "x."), HD(3, "b. Refuge", 12), P(3, "y."),
             HD(4, "c. Seven Branch Practice", 12), P(4, "z.")]
    chs, source = pdf_chapters(paras, [], [])
    assert source == "headings + contents page" and [c.title for c in chs][1:] == [
        "a. The Four Reflections", "b. Refuge", "c. Seven Branch Practice"]


def test_headings_without_contents():
    paras = [HD(1, "One"), P(1, "a."), HD(1, "Sub", 12), P(1, "b."), HD(2, "Two"), P(2, "c.")]
    chs, source = pdf_chapters(paras, [], [])
    assert source == "headings" and titles(chs) == [("One", True), ("Two", True)]
    assert [s.text for s in chs[0].segments] == ["One", "a.", "Sub", "b."]


def test_fixed_parts_when_no_headings():
    paras = [P(1 + i // 10, " ".join(["word"] * 100)) for i in range(100)]
    chs, source = pdf_chapters(paras, [], [])
    assert source == "fixed parts" and [c.title for c in chs] == ["Part 1", "Part 2", "Part 3"]


def test_footnotes_become_notes_chapter():
    chs, _ = pdf_chapters([HD(1, "One"), P(1, "a."), HD(2, "Two"), P(2, "b.")], [], [P(1, "1 A note."), P(2, "2 Another.")])
    assert titles(chs)[-1] == ("Notes", True)
    assert [s.text for s in chs[-1].segments] == ["Notes", "1 A note.", "2 Another."]


def _png():
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 60), False)
    pix.clear_with(200)
    return pix.tobytes("png")


def test_scanned_pdf_is_a_book_error(tmp_path):
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page(width=W, height=H).insert_image(pymupdf.Rect(0, 0, W, H), stream=_png())
    doc.save(tmp_path / "scan.pdf")
    with pytest.raises(BookError, match="scanned PDF"):
        load_pdf(tmp_path / "scan.pdf", set())


def test_broken_pdf_is_a_book_error(tmp_path):
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf at all")
    with pytest.raises(BookError):
        load_pdf(tmp_path / "bad.pdf", set())


def test_load_pdf_end_to_end(tmp_path):
    doc = pymupdf.open()
    png = _png()
    doc.new_page(width=W, height=H).insert_image(pymupdf.Rect(0, 0, W, H), stream=png)
    words = "The quick reader goes on through this page of plain words and more words. " * 8
    for n, name in enumerate(["One", "Two", "Three"], 2):
        page = doc.new_page(width=W, height=H)
        page.insert_text((60, 120), f"Chapter {name}", fontname="hebo", fontsize=18)
        page.insert_textbox(pymupdf.Rect(60, 150, 380, 450), words, fontname="helv", fontsize=10)
        page.insert_text((60, 0.96 * H), f"{n} Test Book", fontname="helv", fontsize=8)
        if n == 3:
            page.insert_text((60, 0.85 * H), "1 A footnote about the source.", fontname="helv", fontsize=8)
    doc.set_metadata({"title": "Test Book:Sub", "author": "Ann Author"})
    doc.save(tmp_path / "book.pdf")
    bk = load_pdf(tmp_path / "book.pdf", set())
    assert [c.title for c in bk.chapters] == ["Chapter One", "Chapter Two", "Chapter Three", "Notes"]
    assert not [s for c in bk.chapters for s in c.segments if "Test Book" in s.text]
    assert bk.chapters[-1].segments[1].text == "1 A footnote about the source."
    assert bk.cover.startswith(b"\x89PNG")
    assert (bk.meta.title, bk.meta.subtitle, bk.meta.authors) == ("Test Book", "Sub", ["Ann Author"])
    assert bk.unlisted == [] and bk.notes[0] == "Chapters: from headings" and "3 page header/footer lines" in bk.notes[1]


def test_contents_page_number_at_page_foot_is_not_a_page_number():
    entry = [L(1, 588.2, "f. Mantra Recitation", size=11, font="BellMT"), L(1, 589.8, "168", size=10, x0=377)]
    numbers = [L(p, 0.95 * H, str(p), size=8.5) for p in (2, 3)]
    body, _, counts = clean_lines(body_pages(3) + entry + numbers)
    assert "168" in {l.text for l in body} and counts["furniture"] == 2


def test_each_footnote_is_its_own_paragraph():
    from e2a.pdf import footnote_paras
    lines = [L(17, 579.9, "2 Alex Wayman: Yoga of the Guhyasamaja-", size=8), L(17, 591.2, "tantra (Motilal, 1991)", size=8),
             L(23, 579.9, "3 Herbert Marcuse: One-dimensional Man", size=8), L(23, 591.2, "(Routledge, 1964)", size=8),
             L(23, 600, "4 Kamalashila: Stages of Meditation", size=8)]
    assert [p.text for p in footnote_paras(lines, set())] == [
        "2 Alex Wayman: Yoga of the Guhyasamajatantra (Motilal, 1991)", "3 Herbert Marcuse: One-dimensional Man (Routledge, 1964)",
        "4 Kamalashila: Stages of Meditation"]


def test_short_chapter_running_head_in_the_furniture_band_is_dropped():   # final review I2
    heads = ([L(p, 47.8, "Introduction: Some Aspects of Tantra", size=8.5, x0=135.6) for p in range(1, 6)] +
             [L(p, 47.8, str(p + 7), size=8.5, x0=379.7) for p in range(1, 6)] +
             [L(6, 47.8, "Preface", size=8.5, x0=135.6), L(6, 47.8, "9", size=8.5, x0=379.7)])
    body, _, _ = clean_lines(body_pages(8) + heads)
    assert not [l for l in body if l.y0 < 50]


def test_contents_page_without_page_numbers():   # Lyle McDonald, Optimal Nutrition for Injury Recovery
    paras = [HD(1, "TABLE OF CONTENTS", 14), HD(1, "INTRODUCTION", 12), HD(1, "CHAPTER 1: MUSCLE", 12),
             HD(1, "CHAPTER 2: STAGES", 12), HD(2, "INTRODUCTION", 12), P(2, "Intro."), HD(3, "CHAPTER 1: MUSCLE", 12),
             P(3, "One."), HD(3, "Muscle", 12), P(3, "Muscle text."), HD(4, "CHAPTER 2: STAGES", 12), P(4, "Two.")]
    chs, source = pdf_chapters(paras, [], [])
    assert source == "headings + contents page"
    assert titles(chs) == [("TABLE OF CONTENTS", False), ("INTRODUCTION", True), ("CHAPTER 1: MUSCLE", True),
                           ("CHAPTER 2: STAGES", True)]
    assert "Muscle" in [s.text for s in chs[2].segments]


def test_heading_level_keeps_chapters_under_an_hour():   # Lyle McDonald, A Guide to Flexible Dieting
    long = " ".join(["word"] * 800)
    paras = ([HD(1, "A Guide to Flexible Dieting", 24), HD(1, "How Being Less Strict", 18), HD(1, "Can Work Better", 18),
              HD(3, "Acknowledgments", 14), P(3, "Thanks.")] +
             [p for n in range(4, 20) for p in (HD(n, f"Section {n}", 12), P(n, long))] +
             [HD(20, "Part 1", 14), P(20, "Last.")])
    chs, source = pdf_chapters(paras, [], [])
    assert source == "headings"
    assert [c.title for c in chs][:3] == ["Front matter", "Acknowledgments", "Section 4"] and len(chs) == 19
    assert "A Guide to Flexible Dieting" in [s.text for s in chs[0].segments]


def test_short_unpunctuated_lines_are_separate_paragraphs():
    prose = lines_at(1, ["Some prose line that is long enough to set the column width here and"] * 6
                     + ["it ends here."], x1=380)
    listing = lines_at(2, ["INTRODUCTION", "CHAPTER 1: MUSCLE, TENDON, BONE AND LIGAMENT INJURY", "CHAPTER 2: STAGES"],
                       x1=300)   # 75% of the column, as in the real contents page
    paras = paragraphs(prose + listing, set())
    assert [p.text for p in paras[1:]] == ["INTRODUCTION", "CHAPTER 1: MUSCLE, TENDON, BONE AND LIGAMENT INJURY",
                                           "CHAPTER 2: STAGES"]
    assert paras[0].text.endswith("and it ends here.")


def test_contents_entries_in_body_text_without_numbers():
    paras = [HD(1, "TABLE OF CONTENTS", 14), P(1, "INTRODUCTION"), P(1, "CHAPTER 1: MUSCLE"), P(1, "CHAPTER 2: STAGES"),
             HD(2, "INTRODUCTION", 12), P(2, "Intro."), HD(3, "CHAPTER 1: MUSCLE", 12), P(3, "One."),
             HD(3, "Muscle", 12), P(3, "x."), HD(4, "CHAPTER 2: STAGES", 12), P(4, "Two.")]
    chs, source = pdf_chapters(paras, [], [])
    assert source == "headings + contents page" and [c.title for c in chs][1:] == [
        "INTRODUCTION", "CHAPTER 1: MUSCLE", "CHAPTER 2: STAGES"]


def test_contents_typo_still_matches_but_sibling_sections_do_not():
    paras = [HD(1, "TABLE OF CONTENTS", 14), P(1, "CHAPTER 2: STAGES OF INURY RECOVERY"), P(1, "d. Offerings"),
             P(1, "INTRODUCTION"),
             HD(2, "INTRODUCTION", 12), P(2, "Intro."), HD(3, "CHAPTER 2: STAGES OF INJURY RECOVERY", 12), P(3, "Two."),
             HD(4, "d. Offerings", 12), P(4, "d."), HD(5, "g. Offerings", 12), P(5, "g."),
             HD(6, "Making Confession", 12), P(6, "a sub-heading, not the listed 'b. Making Confession'")]
    paras.insert(3, P(1, "b. Making Confession"))
    chs, _ = pdf_chapters(paras, [], [])
    assert [c.title for c in chs][1:] == ["INTRODUCTION", "CHAPTER 2: STAGES OF INJURY RECOVERY", "d. Offerings"]


def test_rejected_pdf_is_closed_so_the_queue_can_move_it(tmp_path):   # The Heart of Prayer stuck in inbox, queue crashed
    import pymupdf
    from e2a.model import BookError
    p = tmp_path / "scan.pdf"
    doc = pymupdf.open()
    doc.new_page()
    doc.save(p)
    doc.close()
    try:
        load_pdf(p, lambda w: True)
    except BookError as e:
        kept = e   # the queue holds the exception (and its traceback) while it moves the file
        p.unlink()
        assert "scanned" in str(kept)
    else:
        pytest.fail("a page with no text should be rejected")
