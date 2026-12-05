"""Checks against the real espeak front end (skipped when the model is not downloaded)."""
import re
from pathlib import Path

import pytest

MODEL = Path("models") / "kokoro-multi-lang-v1_0"
pytestmark = pytest.mark.skipif(not (MODEL / "model.onnx").exists(), reason="model not downloaded")


def test_phonemes_reads_back_espeak():
    from e2a.phonemes import phonemes
    shay, dzog = phonemes(["rin-po-shay", "dzog"], MODEL)
    assert "ʃ" in shay and "eɪ" in shay
    assert dzog.replace("ˈ", "").startswith("diːz")   # measured 2026-10-19: espeak spells a leading "dz" as the letter D


LISTS = [Path("pronunciations") / "tibetan.txt", Path("pronunciations") / "sanskrit.txt"]
SPELLED_OUT = ["diːz", "dˌiːz", "ˈeɪtʃ", "ˌeɪtʃ"]   # espeak reading letter names (dz -> "dee-z", h -> "aitch")


def faults(spelled: str, ph: str) -> list[str]:
    """What a teacher would not say: a reduced vowel (chen -> chun), a letter name, ky/ny read as kai/nai."""
    out = []
    if re.search("[əʌɚ]", ph):
        out.append("reduced vowel")
    if any(s in ph for s in SPELLED_OUT):
        out.append("letter name")
    if re.search("aɪ[əɑɛɪeoɔu]", ph):
        out.append("glide read as 'ai'")
    return [f"{spelled} -> {ph}: {', '.join(out)}"] if out else []


def test_rule_spellings_keep_full_vowels():   # owner 2026-10-20: Dzogchen is ZOG-chen, not duh-ZOG-chun
    from e2a.phonemes import phonemes
    from test_terms import IAST, READER, WYLIE
    spelled = [s for _, s in WYLIE + IAST + READER]
    bad = [f for sp, ph in zip(spelled, phonemes(spelled, MODEL)) for f in faults(sp, ph)]
    assert not bad, "\n".join(bad)


@pytest.mark.slow
def test_seed_lists_sound_right():
    from e2a.phonemes import phonemes
    from e2a.pronounce import load_respellings
    table = load_respellings(LISTS)
    assert len(table) >= 150
    words = list(table)
    bad = [f"{w}: {f}" for w, ph in zip(words, phonemes([table[w] for w in words], MODEL)) for f in faults(table[w], ph)]
    assert not bad, "\n".join(bad)
