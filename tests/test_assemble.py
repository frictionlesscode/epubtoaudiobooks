import json
from pathlib import Path
import subprocess

import numpy as np
import pytest
import soundfile as sf

from e2a.assemble import ChapterMark, book_dir, build_m4b, install, metadata_json
from e2a.model import BookMeta


def tone(path, seconds):
    t = np.arange(int(24000 * seconds)) / 24000
    sf.write(path, (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), 24000)
    return path


@pytest.fixture(scope="module")
def jpeg_bytes(tmp_path_factory):
    p = tmp_path_factory.mktemp("img") / "x.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=8x8", "-frames:v", "1", str(p)], check=True)
    return p.read_bytes()


def ffprobe_json(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-show_format", "-show_streams", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_build_m4b_chapters_and_tags(tmp_path, jpeg_bytes):
    wavs = [("Opening", tone(tmp_path / "a.wav", 1.0)), ("Preface", tone(tmp_path / "b.wav", 2.0))]
    meta = BookMeta("The Flight of the Garuda", "The Dzogchen Tradition", ["Keith Dowman"], "Wisdom Publications",
                    "2012", "Desc; with = and # chars", "9780861718535", "en", ["Buddhism"])
    marks = build_m4b(wavs, meta, jpeg_bytes, tmp_path / "o.m4b", "AI (Kokoro bm_george)")
    assert [(m.title, round(m.start, 1), round(m.end, 1)) for m in marks] == [("Opening", 0.0, 3.0), ("Preface", 3.0, 5.0)]
    probe = ffprobe_json(tmp_path / "o.m4b")
    assert [c["tags"]["title"] for c in probe["chapters"]] == ["Opening", "Preface"]
    tags = probe["format"]["tags"]
    assert tags["title"] == "The Flight of the Garuda" and tags["artist"] == "Keith Dowman"
    assert tags["composer"] == "AI (Kokoro bm_george)" and tags["comment"] == "Desc; with = and # chars"
    assert any(s.get("disposition", {}).get("attached_pic") == 1 for s in probe["streams"])
    audio = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    assert audio["codec_name"] == "aac" and audio["channels"] == 1


def test_build_without_cover(tmp_path):
    meta = BookMeta("Plain", None, ["A"], None, None, None, None, None, [])
    build_m4b([("Opening", tone(tmp_path / "a.wav", 1.0))], meta, None, tmp_path / "o.m4b", "n")
    assert (tmp_path / "o.m4b").exists()


def test_book_dir_sanitizes(tmp_path):
    meta = BookMeta('What? "Is" Mind: A/B', None, ["Dowman, K."], None, None, None, None, None, [])
    assert book_dir(tmp_path, meta) == tmp_path / "Dowman, K" / "What- -Is- Mind- A-B"
    assert book_dir(tmp_path, BookMeta("T", None, [], None, None, None, None, None, [])) == tmp_path / "Unknown" / "T"


def test_metadata_json_schema():
    d = metadata_json(BookMeta("T", None, ["A"], None, "2012", None, None, None, ["g"]), [ChapterMark(0, 3.0, "Opening")], "N")
    assert d["chapters"] == [{"start": 0, "end": 3.0, "title": "Opening", "id": 0}]
    assert d["narrators"] == ["N"] and d["publishedYear"] == "2012" and d["isbn"] is None and d["abridged"] is False
    assert set(d) == {"tags", "chapters", "title", "subtitle", "authors", "narrators", "series", "genres", "publishedYear",
                      "publishedDate", "publisher", "description", "isbn", "asin", "language", "explicit", "abridged"}


def test_install_refuses_overwrite(tmp_path, jpeg_bytes):
    meta = BookMeta("T", None, ["A"], None, None, None, None, None, [])
    w = [("Opening", tone(tmp_path / "a.wav", 1.0))]
    out = install(tmp_path / "lib", meta, w, jpeg_bytes, "N")
    assert out == tmp_path / "lib" / "A" / "T" / "T.m4b"
    assert (out.parent / "metadata.json").exists() and (out.parent / "cover.jpg").read_bytes() == jpeg_bytes
    assert not list(out.parent.glob("*.tmp.m4b"))
    with pytest.raises(FileExistsError):
        install(tmp_path / "lib", meta, w, None, "N")
    install(tmp_path / "lib", meta, w, None, "N", force=True)


def test_build_with_apostrophe_in_path(tmp_path):
    d = tmp_path / "Kunzang's"
    d.mkdir()
    meta = BookMeta("Plain", None, ["A"], None, None, None, None, None, [])
    marks = build_m4b([("Opening", tone(d / "a.wav", 1.0))], meta, None, tmp_path / "o.m4b", "n")
    assert len(marks) == 1 and (tmp_path / "o.m4b").exists()


def test_install_builds_outside_library_and_failure_leaves_it_clean(tmp_path, monkeypatch):   # final review I5
    import e2a.assemble as asm
    meta = BookMeta("T", None, ["A"], None, None, None, None, None, [])
    w = [("Opening", tone(tmp_path / "a.wav", 1.0))]
    seen = []
    real = asm.build_m4b
    monkeypatch.setattr(asm, "build_m4b", lambda ch, m, c, out, n: (seen.append(out), real(ch, m, c, out, n))[1])
    out = install(tmp_path / "lib", meta, w, None, "N", build_dir=tmp_path / "work")
    assert (tmp_path / "work") in seen[0].parents and out.exists()
    def boom(*a):
        (tmp_path / "work" / "T.tmp.m4b").write_bytes(b"partial")
        raise subprocess.CalledProcessError(1, "ffmpeg", stderr=b"bad")
    monkeypatch.setattr(asm, "build_m4b", boom)
    with pytest.raises(subprocess.CalledProcessError):
        install(tmp_path / "lib2", meta, w, None, "N", build_dir=tmp_path / "work")
    assert not (tmp_path / "lib2" / "A" / "T").exists() and not (tmp_path / "work" / "T.tmp.m4b").exists()


def test_install_folder_name_override(tmp_path):   # final review I2
    meta = BookMeta("Dhammapada", None, ["Buddha"], None, None, None, None, None, [])
    out = install(tmp_path / "lib", meta, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N",
                  folder_name="Dhammapada (Fronsdal)")
    assert out == tmp_path / "lib" / "Buddha" / "Dhammapada (Fronsdal)" / "Dhammapada (Fronsdal).m4b"


def test_install_copies_ebook(tmp_path):
    meta = BookMeta("T", None, ["A"], None, None, None, None, None, [])
    src = tmp_path / "My Book.epub"
    src.write_bytes(b"PK ebook")
    out = install(tmp_path / "lib", meta, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N", ebook=src)
    assert (out.parent / "T - A.epub").read_bytes() == b"PK ebook"


def test_install_replaces_old_ebook_copy(tmp_path):
    meta = BookMeta("T", None, ["A"], None, None, None, None, None, [])
    w = [("Opening", tone(tmp_path / "a.wav", 1.0))]
    old, new = tmp_path / "Old Name.pdf", tmp_path / "New Name.pdf"
    old.write_bytes(b"old"); new.write_bytes(b"new")
    install(tmp_path / "lib", meta, w, None, "N", ebook=old)
    out = install(tmp_path / "lib", meta, w, None, "N", force=True, ebook=new)
    assert [p.name for p in out.parent.glob("*.pdf")] == ["T - A.pdf"]
    assert (out.parent / "T - A.pdf").read_bytes() == b"new"


def test_ebook_named_title_subtitle_author(tmp_path):   # not the long download-style file name
    meta = BookMeta("Simply Being", "Texts in the Dzogchen Tradition", ["James Low"], None, None, None, None, None, [])
    src = tmp_path / "Simply being _ texts -- James Low -- isbn13 9781907571015 -- 5f3a.pdf"
    src.write_bytes(b"%PDF")
    out = install(tmp_path / "lib", meta, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N", ebook=src)
    assert [p.name for p in out.parent.glob("*.pdf")] == ["Simply Being - Texts in the Dzogchen Tradition - James Low.pdf"]


def test_interrupted_install_still_marks_the_folder_as_ours(tmp_path, monkeypatch):   # final review I5
    import e2a.assemble as asm
    meta = BookMeta("T", None, ["A"], None, None, None, None, None, [])
    def die(*a, **k):
        raise KeyboardInterrupt("reboot mid-copy")
    monkeypatch.setattr(asm.shutil, "copyfile", die)
    monkeypatch.setattr(asm.shutil, "move", die)
    with pytest.raises(KeyboardInterrupt):
        install(tmp_path / "lib", meta, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "AI (Kokoro x)",
                build_dir=tmp_path / "w")
    d = tmp_path / "lib" / "A" / "T"
    assert json.loads((d / "metadata.json").read_text(encoding="utf-8"))["narrators"] == ["AI (Kokoro x)"]
    assert not (d / "T.m4b").exists()


META_TA = BookMeta("T", None, ["A"], None, None, None, None, None, [])


def test_install_uses_read_along_epub(tmp_path):
    src = tmp_path / "src.pdf"
    src.write_bytes(b"%PDF plain")
    ra = tmp_path / "ra.epub"

    def read_along(m4b):
        assert m4b.exists() and m4b.name.endswith(".tmp.m4b")
        ra.write_bytes(b"PK narrated")
        return ra
    out = install(tmp_path / "lib", META_TA, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N", ebook=src,
                  read_along=read_along)
    assert (out.parent / "T - A.epub").read_bytes() == b"PK narrated"
    assert not list(out.parent.glob("*.pdf")) and not ra.exists()


def test_install_read_along_none_keeps_plain(tmp_path):
    src = tmp_path / "src.epub"
    src.write_bytes(b"PK plain")
    out = install(tmp_path / "lib", META_TA, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N", ebook=src,
                  read_along=lambda m4b: None)
    assert (out.parent / "T - A.epub").read_bytes() == b"PK plain"


def test_force_reinstall_leaves_one_ebook(tmp_path):   # Review Focus 3
    w = [("Opening", tone(tmp_path / "a.wav", 1.0))]
    pdf, ra = tmp_path / "x.pdf", tmp_path / "ra.epub"
    pdf.write_bytes(b"%PDF")
    install(tmp_path / "lib", META_TA, w, None, "N", ebook=pdf)

    def read_along(m4b):
        ra.write_bytes(b"PK narrated")
        return ra
    out = install(tmp_path / "lib", META_TA, w, None, "N", force=True, ebook=pdf, read_along=read_along)
    assert [p.name for p in out.parent.iterdir() if p.suffix in (".epub", ".pdf")] == ["T - A.epub"]


def test_read_along_runs_before_library_folder_exists(tmp_path):
    lib = tmp_path / "lib"

    def read_along(m4b):
        assert not book_dir(lib, META_TA).exists()
        return None
    install(lib, META_TA, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N", read_along=read_along)


def test_ebook_arrives_via_part_file(tmp_path, monkeypatch):   # narrated EPUBs are m4b-sized; ABS must never see half
    import e2a.assemble as asm
    seen, real = [], asm.shutil.copyfile
    monkeypatch.setattr(asm.shutil, "copyfile", lambda s, d: (seen.append(Path(d).name), real(s, d))[1])
    src = tmp_path / "src.epub"
    src.write_bytes(b"PK plain")
    install(tmp_path / "lib", META_TA, [("Opening", tone(tmp_path / "a.wav", 1.0))], None, "N", ebook=src)
    assert "T - A.epub.part" in seen
