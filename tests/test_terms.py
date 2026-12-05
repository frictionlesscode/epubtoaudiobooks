from pathlib import Path

import pytest

from e2a.pronounce import load_lexicon_words
from e2a.terms import book_signals, has_signal, iast_sound, is_iast, read_foreign, resolve, wylie_runs, wylie_sound

MODEL = Path("models") / "kokoro-multi-lang-v1_0"

WYLIE = [("rdzogs chen", "zog-chen"), ("gsal ba", "sel-wah"), ("lta ba", "tah-wah"), ("sprul sku", "trool-koo"),
         ("'bras bu", "dray-boo"), ("byang chub sems dpa'", "jahng-choob sem-pah"), ("phung po'i bdud", "poong-pur doo"),
         ("kyi", "kee"), ("rgyud", "ghew"), ("nyid", "nee"), ("snying", "ning"), ("nyi ma", "nee-mah"),
         ("bde gshegs", "day-sheg"), ("lhun grub", "loon-droob"), ("Dzong", "zong"), ("thod rgal", "tur-ghel"),
         ("rgyal ba", "ghee-yel-wah"), ("bka' brgyud", "kahg-yoo")]


@pytest.mark.parametrize("wylie,sound", WYLIE)
def test_wylie_pairs(wylie, sound):
    assert wylie_sound(wylie) == sound


def test_wylie_runs_need_an_anchor():
    assert wylie_runs("Don and the gang saw a spa in Po; the chen ba de.") == []
    text = "rdzogs pa chen po, contracted"
    assert [text[a:b] for a, b in wylie_runs(text)] == ["rdzogs pa chen po"]


def test_wylie_runs_stop_at_english_words():
    text = "In the Notes rdzogs chen is the term. Bdud bzhi, catturmara: phung po'i bdud."
    assert [text[a:b] for a, b in wylie_runs(text)] == ["rdzogs chen", "Bdud bzhi", "phung po'i bdud"]


def test_english_and_sanskrit_words_are_not_anchors():
    assert wylie_runs("Sri Singha and the red dye, dying", english={"red", "dye", "dying"}) == []


IAST = [("ākāśa", "ah-kah-shah"), ("dharmakāya", "dar-mah kye-yah"), ("Śākyamuni", "shahk-yah-moo-nee"),
        ("prajñāpāramitā", "prahg-yah-pah-rah-mee-tah"), ("Avalokiteśvara", "ah-vah-loh-kee-taysh-vah-rah"),
        ("mahāmudrā", "mah-hah-moo-drah"), ("saṃbhogakāya", "sahm-boh-gah kye-yah"),
        ("kāya", "kye-yah"), ("Mañjuśrī", "mahn-joo-shree"), ("khaṭvāṅga", "kaht-vahn-gah")]


@pytest.mark.parametrize("word,sound", IAST)
def test_iast_pairs(word, sound):
    assert is_iast(word) and iast_sound(word) == sound


def test_plain_words_are_not_iast():
    assert not is_iast("Shabkar") and not is_iast("dharmakaya")


READER = [("Rinpoche", "rin-poh-chay"), ("Gyelwai", "ghee-yel-wye"), ("Nyugu", "nee-yoo-goo"), ("Shabkar", "shahb-kar"),
          ("Nisargadatta", "nee-sar-gah-daht-tah"), ("Buddha", "bood-dah"), ("Khyentse", "kee-yen-tsay"), ("dharmakaya", "dar-mah kye-yah"),
          ("Ngakyi", "nah-kee"), ("Lhatse", "lah-tsay"), ("Gyurme", "ghee-yoor-may"), ("Dzogchenpa", "zog-chen-pah")]


@pytest.mark.parametrize("word,sound", READER)
def test_reader_pairs(word, sound):
    assert read_foreign(word) == sound


@pytest.mark.parametrize("word", ["Rinpoche", "Gyelwai", "Nyugu", "Shabkar", "Nisargadatta", "Khyentse", "Longchenpa",
                                  "Namkhai", "Padmasambhava", "Lhodrag", "Vajrasattva", "Abhidharma"])
def test_tibetan_and_sanskrit_spellings_have_a_signal(word):
    assert has_signal(word, english=set(), seen_foreign={})


@pytest.mark.skipif(not (MODEL / "model.onnx").exists(), reason="model not downloaded")
def test_reader_leaves_english_names_alone():
    english = load_lexicon_words(MODEL)
    for w in ["Dowman", "Spira", "Lucille", "thoughtforms", "nondual", "Francis", "Klein"]:
        assert not has_signal(w, english, seen_foreign={}), w


def test_seen_accented_elsewhere_is_a_signal():
    assert has_signal("Dakini", english={"dakini"}, seen_foreign={"dakini"})


def test_resolve_order_and_sources():
    shared = {"rinpoche": "rinposhay", "dzogchen": "d'zogchen"}
    book = {"dzogchen": "zogchen"}
    text, changes = resolve("Rinpoche taught Dzogchen and Shabkar.", book, shared, english=set(), seen_foreign={})
    assert text == "rinposhay taught zogchen and shahb-kar."
    assert changes == [("Rinpoche", "rinposhay", "list"), ("Dzogchen", "zogchen", "book"), ("Shabkar", "shahb-kar", "reader")]


def test_resolve_keeps_punctuation_and_possessive():
    text, _ = resolve("Longchenpa's (rdzogs chen), Rinpoche, ākāśa.", {}, {}, english=set(), seen_foreign={})
    assert text == "long-chen-pah's (zog-chen), rin-poh-chay, ah-kah-shah."


def test_resolve_notes_pair():
    text, changes = resolve("Bdud bzhi, catturmāra: phung po'i bdud.", {}, {}, english=set(), seen_foreign={})
    assert text == "doo-shee, chaht-toor-mah-rah: poong-pur doo."
    assert [s for _, _, s in changes] == ["wylie", "sanskrit", "wylie"]


ENGLISH_PROSE = "Don and the gang saw a spa in Po; the chen ba de. Then Francis Lucille met Dowman in a pagoda."


def test_resolve_leaves_english_prose(tmp_path):
    english = {w.lower() for w in "don and the gang saw a spa in po then met pagoda chen ba de".split()}
    assert resolve(ENGLISH_PROSE, {}, {}, english, seen_foreign={}) == (ENGLISH_PROSE, [])


def test_book_signals_collects_accented_and_long_wylie_words():
    seen = book_signals(["The ḍākinī and rdzogs pa chen po."], english=set())
    assert seen["dakini"] == "sanskrit" and seen["rdzogs"] == "wylie" and "pa" not in seen


def test_wylie_never_splits_an_accented_word():   # Amitābha: "bha" is not a Wylie syllable
    assert wylie_runs("the Buddha Amitābha and Ākāśa") == []


def test_a_wylie_run_beats_list_words_inside_it():   # "chod" and "shri" are list words
    text, changes = resolve("khregs chod lta ba", {}, {"chod": "churd"}, english=set(), seen_foreign={})
    assert text == "treg-chur tah-wah" and [s for _, _, s in changes] == ["wylie"]


def test_lone_syllable_seen_in_wylie_uses_wylie_rules():
    assert resolve("mind (sems).", {}, {}, english={"mind"}, seen_foreign={"sems": "wylie"})[0] == "mind (sem)."


def test_list_word_plus_english_compound():
    text, _ = resolve("buddhafields and gurubuddha", {}, {"buddha": "boodda", "guru": "gooroo"},
                      english={"field", "and"}, seen_foreign={})
    assert text == "boodda fields and gooroo boodda"


@pytest.mark.skipif(not (MODEL / "model.onnx").exists(), reason="model not downloaded")
def test_common_english_words_never_change():   # final review 1-4: the owner's hard anti-goal
    from e2a.cli import SHARED
    from e2a.pronounce import load_respellings
    english, shared = load_lexicon_words(MODEL), load_respellings(SHARED)
    assert not {"shine", "mala", "ani", "ati", "bon"} & set(shared)   # common English words stay out of the lists
    sample = [w for w in sorted(w for w in english if w.isalpha())[::40] if w not in shared] + [
        "shrieked", "shriveled", "malaria", "maladroit", "shrine", "ramadan", "shine", "rang", "sang", "long",
        "song", "ring", "drag", "dang", "mala", "ani", "ati", "bon"]
    seen = book_signals(["sang rgyas, rang bzhin, long chen ring, drag po, bon po, ati yoga."], english)
    out, changes = resolve(" ".join(sample), {}, shared, english, seen)
    assert changes == [], changes[:20]


def test_one_syllable_run_needs_a_strong_anchor():   # final review 5: Lyle -> ylay
    assert wylie_runs("Lyle and Zhang met Dzung") == []
    assert [len(wylie_runs(t)) for t in ("Khyung", "'bras", "po'i", "dbyings")] == [1, 1, 1, 1]


def test_quoted_english_word_is_not_wylie():   # Spira: 'I, the body' was read as Tibetan 'i -> "ee"
    text = "it is not 'I, the body' that is aware; it is 'I, awareness' that is aware. Ask 'me' or 'us'."
    assert wylie_runs(text) == []
    assert resolve(text, {}, {}, frozenset(), {})[0] == text
