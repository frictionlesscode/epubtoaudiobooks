from e2a import settings


def test_defaults_when_no_file(tmp_path):
    s = settings.load(tmp_path)
    assert s["libraries"] == ["D:/AudioBookShelf/audiobooks"] and s["watch"] == []
    assert s["night"] == [22, 5] and s["threads"] == {"night": 8, "day": 2}


def test_save_then_load_roundtrips_and_keeps_defaults_for_missing_keys(tmp_path):
    settings.save(tmp_path, {"night": [23, 6]})
    s = settings.load(tmp_path)
    assert s["night"] == [23, 6] and s["threads"] == {"night": 8, "day": 2}


def test_broken_file_falls_back_to_defaults(tmp_path):
    (tmp_path / "settings.json").write_text("{nope", encoding="utf-8")
    assert settings.load(tmp_path)["night"] == [22, 5]


def form(tmp_path, **kw):
    lib = tmp_path / "lib"
    lib.mkdir(exist_ok=True)
    f = {"libraries": str(lib), "watch": "", "night_start": "22", "night_end": "5", "threads_night": "8",
         "threads_day": "2", "email": "me@example.com"}
    f.update(kw)
    return {k: [v] for k, v in f.items()}


def test_parse_accepts_a_good_form(tmp_path):
    (tmp_path / "drop").mkdir()
    s, errors = settings.parse(form(tmp_path, watch=f"{tmp_path / 'drop'}\r\n\r\n", night_start="21"), tmp_path / "q")
    assert errors == []
    assert s["libraries"] == [str(tmp_path / "lib")] and s["watch"] == [str(tmp_path / "drop")]
    assert s["night"] == [21, 5] and s["threads"] == {"night": 8, "day": 2} and s["email"] == "me@example.com"


def test_parse_rejects_bad_values(tmp_path):
    _, errors = settings.parse(form(tmp_path, libraries="", night_start="24", threads_day="0", email="nope",
                                    watch=str(tmp_path / "missing")), tmp_path / "q")
    text = " ".join(errors)
    assert "library" in text and "hour" in text and "threads" in text and "email" in text and "missing" in text


def test_parse_rejects_a_drop_folder_inside_a_library_or_the_queue(tmp_path):
    root = tmp_path / "q"
    (root / "inbox").mkdir(parents=True)
    (tmp_path / "lib" / "Author").mkdir(parents=True)
    for bad in (tmp_path / "lib" / "Author", root / "inbox"):
        _, errors = settings.parse(form(tmp_path, watch=str(bad)), root)
        assert errors, bad
