from pathlib import Path

import pytest

from e2a.pronounce import load_lexicon_words, load_respellings, unusual_words
from e2a.terms import resolve

MODEL = Path("models") / "kokoro-multi-lang-v1_0"


def test_layers_and_apply(tmp_path):
    (tmp_path / "shared.txt").write_text("# c\nDzogchen = Dzog-chen\nShabkar = Shahb-kar\n", encoding="utf-8")
    (tmp_path / "book.txt").write_text("shabkar = Shab-car\nKuntu Zangpo = Koon-too Zahng-po\n", encoding="utf-8")
    t = load_respellings([tmp_path / "shared.txt", tmp_path / "book.txt", tmp_path / "missing.txt"])
    text, _ = resolve("Shabkar taught Dzogchen to Kuntu Zangpo. Dzogchenpa", {}, t, {"taught", "to"}, {})
    assert text == "Shab-car taught Dzog-chen to Koon-too Zahng-po. zog-chen-pah"   # whole words only


def test_unusual_words():
    texts = ["Dzogchen is vast. The lama taught Dzogchen.", "rigpa once"]
    assert unusual_words(texts, known={"is", "vast", "the", "lama", "taught", "once"}) == [("dzogchen", 2, "Dzogchen is vast.")]


@pytest.mark.skipif(not MODEL.exists(), reason="model not downloaded")
def test_lexicon_has_common_words_not_tibetan():
    words = load_lexicon_words(MODEL)
    assert "meditation" in words and "dzogchen" not in words


def test_inflected_forms_of_known_words_are_known():
    texts = ["Elements translated. Elements translated. Deities indicates. Deities indicates. Yogins yogins."]
    known = {"element", "translate", "deity", "indicate"}
    assert [w for w, _, _ in unusual_words(texts, known)] == ["yogins"]


def test_accented_key_matches_plain_and_accented(tmp_path):
    (tmp_path / "s.txt").write_text("ākāśa = ah-kah-sha\n", encoding="utf-8")
    t = load_respellings([tmp_path / "s.txt"])
    assert resolve("ākāśa and Akasa.", {}, t, {"and"}, {})[0] == "ah-kah-sha and ah-kah-sha."


def test_accented_and_plain_spellings_count_as_one_word():
    assert unusual_words(["ākāśa is akasa. Akasa."], known={"is"}) == [("akasa", 3, "ākāśa is akasa.")]


def _ch(texts):
    from e2a.model import Chapter, Segment
    return Chapter("c", "Prayer", True, None, [Segment(t, 0.5 + i) for i, t in enumerate(texts)], [])


def test_drop_chants_removes_caps_transliteration():
    from e2a.pronounce import drop_chants
    ch = _ch(["Before.", "OG MIN CHOE KYI YING KYI PHO DRANG NA", "DUE SUM SANG GYE KUN GYI NGO WO NYID",
              "In the palace of Akanishta"])
    out, counts = drop_chants([ch], {"in", "the", "palace", "of", "before"})
    assert [s.text for s in out[0].segments] == ["Before.", "In the palace of Akanishta"]
    assert out[0].segments[0].pause == 2.5   # the run's last pause moves onto the line before it
    assert counts == {"Prayer": 2}


def test_drop_chants_keeps_caps_english_and_single_lines():
    from e2a.pronounce import drop_chants
    english = {"here", "we", "see", "the", "usual", "structure", "notes", "part", "one", "body", "prose"}
    texts = ["HERE WE SEE THE USUAL STRUCTURE.", "NOTES", "PART ONE", "Body.", "Prose.", "OM AH HUNG", "Prose."]
    out, counts = drop_chants([_ch(texts)], english)
    assert [s.text for s in out[0].segments] == texts
    assert counts == {}


def test_drop_chants_judges_the_whole_run_when_syllables_look_like_words():
    from e2a.pronounce import drop_chants
    english = {"min", "ying", "pho", "drang", "na", "la", "sol", "wa", "deb", "due", "sum", "sang", "wo", "in", "the",
               "being", "guru", "a", "commentary", "on", "by", "james", "low", "om", "aa", "hung"}
    chant = ["OG MIN CHOE KYI YING KYI PHO DRANG NA", "DUE SUM SANG GYE KUN GYI NGO WO NYID",
             "RANG SEM CHOE KUR NGON SUM TON DZAD PAI", "TSA WAI LA MAI ZHAB LA SOL WA DEB"]
    out, counts = drop_chants([_ch(chant + ["In the palace."])], english)
    assert [s.text for s in out[0].segments] == ["In the palace."] and counts == {"Prayer": 4}
    title = ["BEING", "GURU RINPOCHE", "A COMMENTARY ON THE", "VIDYADHARA GURU", "BY", "JAMES LOW"]
    assert [s.text for s in drop_chants([_ch(title)], english)[0][0].segments] == title


def test_drop_chants_keeps_english_majority_caps_and_the_title():   # final review I6
    from e2a.model import Chapter, Segment
    from e2a.pronounce import drop_chants
    from e2a.structure import TITLE_PAUSE
    english = {"the", "teachings", "of", "min", "ying", "pho", "drang", "la", "sol", "deb", "due", "sum", "sang"}
    keep = Chapter("c", "THE DZOGCHEN TEACHINGS", True, None, [Segment("THE DZOGCHEN TEACHINGS", TITLE_PAUSE),
                                                            Segment("THE DZOGCHEN TEACHINGS", 1.0),
                                                            Segment("OF LONGCHENPA", 1.0), Segment("Prose.", 1.0)], [])
    out, counts = drop_chants([keep], english)
    assert len(out[0].segments) == 4 and counts == {}
    title_then_chant = Chapter("c", "OG MIN", True, None, [Segment("OG MIN", TITLE_PAUSE),
                               Segment("OG MIN CHOE KYI YING KYI PHO DRANG NA", 0.45),
                               Segment("TSA WAI LA MAI ZHAB LA SOL WA DEB", 0.9), Segment("Prose.", 0.75)], [])
    out, _ = drop_chants([title_then_chant], english)
    assert [(s.text, s.pause) for s in out[0].segments] == [("OG MIN", TITLE_PAUSE), ("Prose.", 0.75)]


def test_half_known_chant_dropped_but_caps_english_with_function_words_kept():   # final review I6, sample p.256
    from e2a.pronounce import drop_chants
    english = {"dag", "dang", "tar", "sol", "tab", "chin", "sum", "par", "tog", "nasa", "and", "the", "ussr", "icbm"}
    chant = ["DE TAR SOL TAB CHOE NYID JEN PAR TOG", "DAG DANG SUM CHIN GYI NGO WO NYID"]
    out, counts = drop_chants([_ch(["Before."] + chant + ["After."])], english)
    assert [s.text for s in out[0].segments] == ["Before.", "After."]
    english_caps = ["NASA AND THE USSR", "ICBM"]
    assert [s.text for s in drop_chants([_ch(english_caps)], english)[0][0].segments] == english_caps


def test_lexicon_heavy_chant_with_tibetan_words_is_dropped():   # sample p.267: 7 of 8 syllables are lexicon words
    from e2a.pronounce import drop_chants
    english = {"jor", "dang", "lhag", "chad", "part", "one", "notes"}
    chant = ["MA JOR WA DANG NYAM PA DANG", "LHAG PA DANG NI CHAD PA DANG"]
    assert [s.text for s in drop_chants([_ch(["Before."] + chant)], english)[0][0].segments] == ["Before."]
    caps = ["PART ONE", "NOTES"]
    assert [s.text for s in drop_chants([_ch(caps)], english)[0][0].segments] == caps
