import json

import numpy as np

from conftest import make_epub, make_pdf
from e2a.cli import INSTALLED, main, slug, work_dir


def only_dir(work):
    (d,) = [p for p in work.iterdir() if p.is_dir()]
    return d


def test_prepare_then_render(tmp_path, fake_tts, capsys):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>Dzogchen words here. Dzogchen again.</p>",
                                "xhtml/i.xhtml": "<p id='i'>Index</p><p>a, 1</p>"},
                     [("Preface", "xhtml/p.xhtml#p", []), ("Index", "xhtml/i.xhtml#i", [])],
                     meta={"title": "Test Book: Sub", "creator": "Ann Author"})
    work, lib = tmp_path / "work", tmp_path / "lib"
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    wd = only_dir(work)
    assert wd.name.startswith("test-book-")
    plan = (wd / "plan.txt").read_text(encoding="utf-8")
    assert "read | xhtml/p.xhtml#p | Preface" in plan and "skip | xhtml/i.xhtml#i | Index" in plan
    assert (wd / "pronunciations.txt").exists() and (wd / "report.txt").exists()
    assert "dzogchen" in (wd / "words.txt").read_text(encoding="utf-8") and (wd / "clips" / "dzogchen.wav").exists()
    assert (wd / "sample.wav").exists() and list((wd / "text").glob("*.txt"))
    (wd / "plan.txt").write_text(plan.replace("| Preface", "| Foreword"), encoding="utf-8")
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    assert "| Foreword" in (wd / "plan.txt").read_text(encoding="utf-8")
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    meta = json.loads((lib / "Ann Author" / "Test Book" / "metadata.json").read_text(encoding="utf-8"))
    assert [c["title"] for c in meta["chapters"]] == ["Opening", "Foreword"]
    assert meta["narrators"] == ["AI (Kokoro bm_george)"] and meta["subtitle"] == "Sub"
    assert (lib / "Ann Author" / "Test Book" / "Test Book - Sub - Ann Author.epub").read_bytes() == book.read_bytes()
    assert "cover could not be read" in capsys.readouterr().err   # fixture cover bytes are not a real image
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 1   # refuses overwrite


def test_respelling_reaches_spoken_text(tmp_path, fake_tts):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>Dzogchen words.</p>"},
                     [("Preface", "xhtml/p.xhtml#p", [])], meta={"title": "Spell"})
    work = tmp_path / "work"
    main(["prepare", str(book), "--work", str(work)])
    (only_dir(work) / "pronunciations.txt").write_text("Dzogchen = Dzog-chen\n", encoding="utf-8")
    main(["prepare", str(book), "--work", str(work)])
    text = next((only_dir(work) / "text").glob("*.txt")).read_text(encoding="utf-8")
    assert "Dzog-chen words." in text and "Dzogchen" not in text


def test_missing_isbn_and_cover_flagged(tmp_path, fake_tts, capsys):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>x</p><p>words here</p>"}, [("P", "xhtml/p.xhtml#p", [])],
                     meta={"title": "Bare"}, cover=None)
    assert main(["prepare", str(book), "--work", str(tmp_path / "w")]) == 0
    out = capsys.readouterr().out
    wd = only_dir(tmp_path / "w")
    report = (wd / "report.txt").read_text(encoding="utf-8")
    assert report.startswith("MISSING: ISBN") and "MISSING: cover" in report and "MISSING: ISBN" in out
    plan_path = wd / "plan.txt"
    plan_path.write_text(plan_path.read_text(encoding="utf-8").replace("isbn =", "isbn = 9780861718535", 1), encoding="utf-8")
    assert main(["render", str(book), "--work", str(tmp_path / "w"), "--library", str(tmp_path / "l")]) == 0
    meta = json.loads((tmp_path / "l" / "Unknown" / "Bare" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["isbn"] == "9780861718535"


def test_render_without_prepare_fails(tmp_path, fake_tts, capsys):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>x</p>"}, [("P", "xhtml/p.xhtml#p", [])])
    assert main(["render", str(book), "--work", str(tmp_path / "w"), "--library", str(tmp_path / "l")]) == 1
    assert "run prepare first" in capsys.readouterr().err


def test_same_title_different_books_get_separate_work_dirs(tmp_path, fake_tts):   # final review I2
    (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
    a = make_epub(tmp_path / "a", {"xhtml/p.xhtml": "<p id='p'>x</p><p>one</p>"}, [("P", "xhtml/p.xhtml#p", [])], meta={"title": "Gita"})
    b = make_epub(tmp_path / "b", {"xhtml/p.xhtml": "<p id='p'>x</p><p>two</p>"}, [("P", "xhtml/p.xhtml#p", [])], meta={"title": "Gita"})
    work = tmp_path / "w"
    b = b.rename(b.with_name("gita-other.epub"))   # work folders follow the file name
    main(["prepare", str(a), "--work", str(work)]); main(["prepare", str(b), "--work", str(work)])
    assert len([p for p in work.iterdir() if p.is_dir()]) == 2


def test_render_refuses_when_nothing_to_read(tmp_path, fake_tts, capsys):   # final review C1 guard
    book = make_epub(tmp_path, {"xhtml/i.xhtml": "<p id='i'>Index</p><p>a, 1</p>"}, [("Index", "xhtml/i.xhtml#i", [])])
    main(["prepare", str(book), "--work", str(tmp_path / "w")])
    assert main(["render", str(book), "--work", str(tmp_path / "w"), "--library", str(tmp_path / "l")]) == 1
    assert "nothing to read" in capsys.readouterr().err and not (tmp_path / "l").exists()


def test_render_refuses_on_plan_mismatch(tmp_path, fake_tts, capsys):   # final review I4
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>x</p><p>words here</p>"}, [("P", "xhtml/p.xhtml#p", [])])
    main(["prepare", str(book), "--work", str(tmp_path / "w")])
    plan_path = only_dir(tmp_path / "w") / "plan.txt"
    plan_path.write_text(plan_path.read_text(encoding="utf-8").replace("xhtml/p.xhtml#p", "xhtml/p.xhtml#q"), encoding="utf-8")
    assert main(["render", str(book), "--work", str(tmp_path / "w"), "--library", str(tmp_path / "l")]) == 1
    err = capsys.readouterr().err
    assert "xhtml/p.xhtml#q" in err and "xhtml/p.xhtml#p" in err


def test_prepare_reports_broken_plan_cleanly(tmp_path, fake_tts, capsys):   # final review I4
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>x</p><p>words</p>"}, [("P", "xhtml/p.xhtml#p", [])])
    main(["prepare", str(book), "--work", str(tmp_path / "w")])
    (only_dir(tmp_path / "w") / "plan.txt").write_text("speed = fast\n", encoding="utf-8")
    assert main(["prepare", str(book), "--work", str(tmp_path / "w")]) == 1
    assert "line 1" in capsys.readouterr().err


def test_words_txt_has_sources(tmp_path, fake_tts):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Ākāśa</p><p>Gyelwai said rdzogs chen. Gyelwai again, "
                                                 "rdzogs chen again.</p>"},
                     [("Ākāśa", "xhtml/p.xhtml#p", [])], meta={"title": "Terms"})
    work, lib = tmp_path / "work", tmp_path / "lib"
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    wd = only_dir(work)
    rows = [l.split("  ") for l in (wd / "words.txt").read_text(encoding="utf-8").splitlines()]
    assert ["gyelwai", "2", "ghee-yel-wye", "reader"] == rows[0][:4]
    assert any(r[0] == "rdzogs chen" and r[3] == "wylie" for r in rows)
    assert "Pronunciation:" in (wd / "report.txt").read_text(encoding="utf-8")
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    meta = json.loads((lib / "Unknown" / "Terms" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["chapters"][1]["title"] == "Ākāśa"


def test_work_dir_follows_file_name(tmp_path):
    a, b = tmp_path / "inbox" / "Book.epub", tmp_path / "done" / "Book.epub"
    assert work_dir(tmp_path / "w", a, "Book") == work_dir(tmp_path / "w", b, "Book")


def test_render_records_install(tmp_path, fake_tts):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p>"}, [("Preface", "xhtml/p.xhtml#p", [])],
                     meta={"title": "Kept", "creator": "Ann Author"})
    work, lib = tmp_path / "work", tmp_path / "lib"
    main(["prepare", str(book), "--work", str(work)])
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    assert (only_dir(work) / INSTALLED).read_text(encoding="utf-8").strip() == str(lib / "Ann Author" / "Kept")


def test_load_book_rejects_unknown_type(tmp_path):
    import pytest
    from e2a.book import BookError, load_book
    (tmp_path / "x.txt").write_text("hi")
    with pytest.raises(BookError):
        load_book(tmp_path / "x.txt")


def test_load_book_wraps_broken_epub(tmp_path):
    import pytest
    from e2a.book import BookError, load_book
    (tmp_path / "x.epub").write_bytes(b"not a zip")
    with pytest.raises(BookError):
        load_book(tmp_path / "x.epub")


def test_prepare_drops_epub_chant_but_keeps_caps_words_spoken(tmp_path, fake_tts):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>OG MIN CHOE KYI YING<br/>DUE SUM SANG GYE KUN</p>"
                                                 "<p>HERE words again.</p>"},
                     [("Preface", "xhtml/p.xhtml#p", [])], meta={"title": "Chant"})
    assert main(["prepare", str(book), "--work", str(tmp_path / "w")]) == 0
    text = next((only_dir(tmp_path / "w") / "text").glob("*.txt")).read_text(encoding="utf-8")
    assert "choe" not in text.lower() and "Here words again." in text


def test_prepare_and_render_a_pdf(tmp_path, fake_tts):
    book = make_pdf(tmp_path)
    work, lib = tmp_path / "work", tmp_path / "lib"
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    wd = only_dir(work)
    texts = [p.read_text(encoding="utf-8") for p in sorted((wd / "text").glob("*.txt"))]
    assert len(texts) == 4 and texts[0].startswith("Chapter One") and not [t for t in texts if "Running Footer" in t]
    report = (wd / "report.txt").read_text(encoding="utf-8")
    assert "Chapters: from headings" in report and "Chant lines dropped: 0" in report
    assert report.index("Author:") < report.index("Chapters: from")
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    folder = lib / "Ann Author" / "Test Book"
    assert (folder / "Test Book.m4b").exists() and (folder / "Test Book - Sub - Ann Author.pdf").read_bytes() == book.read_bytes()


def test_night_starts_mid_chapter(tmp_path, fake_tts):   # Review Focus 4: full threads at 22:00, not at chapter end
    from datetime import datetime
    from e2a.cli import prepare, render
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p><p>again words</p>"},
                     [("Preface", "xhtml/p.xhtml#p", [])], meta={"title": "Clock"})
    wd = tmp_path / "w"
    assert prepare(book, wd, tmp_path) == 0
    fake_tts.made.clear(); fake_tts.spoken.clear()
    clock = lambda: datetime(2026, 10, 20, 22, 0) if len(fake_tts.spoken) >= 2 else datetime(2026, 10, 20, 21, 59)
    assert render(book, wd, tmp_path, tmp_path / "lib", False, clock=clock) == 0
    assert fake_tts.made == [2]   # one narrator; its threads change in place
    chapter = [t for t, text in fake_tts.spoken if text in ("Preface", "words here", "again words")]
    assert chapter == [2, 8, 8]   # 22:00 arrived after the chapter's first chunk


def test_legacy_work_folder_follows_the_file_once_found(tmp_path):   # final review I7
    import hashlib
    src = tmp_path / "Book.epub"
    legacy = tmp_path / "w" / f"book-{hashlib.sha1(str(src.resolve()).lower().encode()).hexdigest()[:6]}"
    legacy.mkdir(parents=True)
    (legacy / "plan.txt").write_text("kept")
    wd = work_dir(tmp_path / "w", src, "Book")
    assert wd != legacy and (wd / "plan.txt").read_text() == "kept" and not legacy.exists()
    assert work_dir(tmp_path / "w", tmp_path / "inbox" / "Book.epub", "Book") == wd


def _approve_voice(wd):
    import soundfile as sf
    from e2a import voice
    from e2a.xtts import voice_id
    wd.mkdir(parents=True, exist_ok=True)
    sf.write(wd / "voice.wav", np.zeros(2400, np.float32), 24000)
    voice.save(wd, {"file": "book.epub", "author": "Ann Author", "state": "approved", "source": "owner",
                    "candidates": [], "index": 0, "hash": voice_id(wd / "voice.wav"), "error": None})


def test_render_uses_approved_clone(tmp_path, fake_tts, monkeypatch):
    import json
    import e2a.cli as cli
    spoken = []

    class Clone:
        max_chars = 240

        def __init__(self, model_dir, voice_wav, speed=1.0, threads=8):
            self.sid, self.speed, self.threads = "xtts:clone", speed, threads

        def set_threads(self, n):
            self.threads = n

        def synth(self, text):
            spoken.append(text)
            return np.zeros(240, np.float32)

    monkeypatch.setattr(cli, "CloneNarrator", Clone)
    monkeypatch.setattr(cli, "ensure_xtts", lambda m: tmp_path)
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p>"}, [("Preface", "xhtml/p.xhtml#p", [])],
                     meta={"creator": "Ann Author"})
    wd, lib = tmp_path / "w", tmp_path / "lib"
    _approve_voice(wd)
    assert cli.prepare(book, wd, tmp_path) == 0
    fake_tts.spoken.clear()
    assert cli.render(book, wd, tmp_path, lib, False) == 0
    assert "words here" in spoken and not fake_tts.spoken
    meta = json.loads((lib / "Ann Author" / "Test Book" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["narrators"] == ["AI (XTTS clone of Ann Author)"]


def test_render_without_voice_is_george(tmp_path, fake_tts, capsys):
    import json
    import e2a.cli as cli
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p>"}, [("Preface", "xhtml/p.xhtml#p", [])],
                     meta={"creator": "Ann Author"})
    wd, lib = tmp_path / "w", tmp_path / "lib"
    assert cli.prepare(book, wd, tmp_path) == 0
    assert cli.render(book, wd, tmp_path, lib, False) == 0
    assert "Voice: George" in capsys.readouterr().out
    meta = json.loads((lib / "Ann Author" / "Test Book" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["narrators"] == ["AI (Kokoro bm_george)"]


def _fake_align(expect_name=None):
    def align(audio, src, out, work, language=None):
        assert audio.exists() and audio.name.endswith(".tmp.m4b")
        if expect_name:
            assert src.name == expect_name
        out.write_bytes(b"PK narrated:" + src.read_bytes()[:20])
        return "1 chapters, 2 sentences"
    return align


def test_render_installs_read_along(tmp_path, fake_tts, monkeypatch, capsys):
    import e2a.cli as cli
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p>"}, [("Preface", "xhtml/p.xhtml#p", [])],
                     meta={"title": "Kept", "creator": "Ann Author"})
    monkeypatch.setattr(cli, "align", _fake_align("book.epub"))
    work, lib = tmp_path / "work", tmp_path / "lib"
    main(["prepare", str(book), "--work", str(work)])
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    assert "read-along: 1 chapters, 2 sentences" in capsys.readouterr().out
    assert (lib / "Ann Author" / "Kept" / "Kept - Ann Author.epub").read_bytes() == b"PK narrated:" + book.read_bytes()[:20]


def test_render_pdf_gets_epub(tmp_path, fake_tts, monkeypatch):
    import e2a.cli as cli
    book = make_pdf(tmp_path)
    monkeypatch.setattr(cli, "align", _fake_align("readalong-src.epub"))
    work, lib = tmp_path / "work", tmp_path / "lib"
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    folder = lib / "Ann Author" / "Test Book"
    assert (folder / "Test Book - Sub - Ann Author.epub").read_bytes().startswith(b"PK narrated:")
    assert not list(folder.glob("*.pdf"))


def test_render_survives_align_failure(tmp_path, fake_tts, capsys):
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p>"}, [("Preface", "xhtml/p.xhtml#p", [])],
                     meta={"title": "Kept", "creator": "Ann Author"})
    work, lib = tmp_path / "work", tmp_path / "lib"
    main(["prepare", str(book), "--work", str(work)])
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    assert "read-along: skipped (disabled in tests)" in capsys.readouterr().err
    assert (lib / "Ann Author" / "Kept" / "Kept - Ann Author.epub").read_bytes() == book.read_bytes()


def test_render_survives_epub_writer_bug(tmp_path, fake_tts, monkeypatch):
    import e2a.cli as cli

    def broken(*a):
        raise ValueError("bug")
    monkeypatch.setattr(cli, "write_epub", broken)
    book = make_pdf(tmp_path)
    work, lib = tmp_path / "work", tmp_path / "lib"
    assert main(["prepare", str(book), "--work", str(work)]) == 0
    assert main(["render", str(book), "--work", str(work), "--library", str(lib)]) == 0
    assert (lib / "Ann Author" / "Test Book" / "Test Book - Sub - Ann Author.pdf").read_bytes() == book.read_bytes()


def test_narrator_released_before_alignment(tmp_path, fake_tts, monkeypatch, capsys):   # trial: node needs ~1.4 GB; XTTS holds GBs
    import gc
    import weakref
    import e2a.cli as cli
    refs = []
    real_init = fake_tts.__init__

    def init(self, *a, **k):
        real_init(self, *a, **k)
        refs.append(weakref.ref(self))
    monkeypatch.setattr(fake_tts, "__init__", init)

    def align(*a, **k):
        gc.collect()
        assert refs and all(r() is None for r in refs), "narrator still loaded during alignment"
        from e2a.align import AlignError
        raise AlignError("checked")
    monkeypatch.setattr(cli, "align", align)
    book = make_epub(tmp_path, {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here</p>"}, [("Preface", "xhtml/p.xhtml#p", [])],
                     meta={"title": "Kept", "creator": "Ann Author"})
    work = tmp_path / "work"
    main(["prepare", str(book), "--work", str(work)])
    assert main(["render", str(book), "--work", str(work), "--library", str(tmp_path / "lib")]) == 0
    assert "read-along: skipped (checked)" in capsys.readouterr().err
