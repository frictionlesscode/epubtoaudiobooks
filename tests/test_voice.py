import numpy as np
import pytest

import e2a.voice as v

PHIXIE = "PhixiePixie"
SPIKE = [   # ytsearch results for "Keith Dowman talk dzogchen", 2026-11-09
    {"id": "yhhX6uh8IN8", "title": "“Heal-in: Gift of Love” Ep.32.21 Keith Dowman’s “The Radical Dzogchen View Made Plain”",
     "channel": PHIXIE, "duration": 564},
    {"id": "RqPHKyu1xYw", "title": "“Heal-in: Gift of Love” Ep.32.18 Keith Dowman’s “Dzogchen Compassion”",
     "channel": PHIXIE, "duration": 751},
    {"id": "FBNBdedDvlM", "title": "“HEAL-IN: GIFT OF LOVE” EP.11.55 KEITH DOWMAN’S “DZOGCHEN SAMAYA”, INTRO PP12-15.",
     "channel": PHIXIE, "duration": 504},
    {"id": "uT7a5OFsLv8", "title": "“Heal-in: Gift of Love” Ep.32.23 Keith Dowman’s “Dzogchen Compassion” p.21",
     "channel": PHIXIE, "duration": 319},
    {"id": "i9vzkwXFzWw", "title": "K. Dowman: Dzogchen atiyoga and Phet-mantra", "channel": "Open Heart", "duration": 597},
    {"id": "Rom90_snU4k", "title": "“Heal-in: Gift of Love” Ep.34 Keith Dowman’s “The Radical Dzogchen View Made Plain”",
     "channel": PHIXIE, "duration": 486},
    {"id": "Y9PxvFPCrWk", "title": "The Difference Between Zen and Dzogchen", "channel": "PBC YouTube", "duration": 395},
    {"id": "C3jGuqqcdeY", "title": "The Mahasiddhas -  Introduction", "channel": "Khenpo Drimed Dawa", "duration": 851},
]


@pytest.fixture
def lookup(monkeypatch):
    calls = {"search": 0, "cut": []}

    def search(author):
        calls["search"] += 1
        return [{"id": "a", "url": "https://youtu.be/a", "title": "Ann Author on writing", "channel": "Talks",
                 "duration": 600},
                {"id": "b", "url": "https://youtu.be/b", "title": "Interview with Ann Author", "channel": "Pod",
                 "duration": 900}]

    def cut(url, out):
        calls["cut"].append(url)
        out.write_bytes(url.encode())

    monkeypatch.setattr(v, "search", search)
    monkeypatch.setattr(v, "cut_clip", cut)
    return calls


def test_rank_picks_dowman_himself():
    assert [e["id"] for e in v.rank(SPIKE, "Keith Dowman")] == ["i9vzkwXFzWw"]


def test_ensure_searches_once_and_is_pending(tmp_path, lookup):
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], changed, d["source"], d["file"]) == ("pending", True, "search", "book.epub")
    assert (tmp_path / "voice.wav").read_bytes() == b"https://youtu.be/a"
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], changed, lookup["search"]) == ("pending", False, 1)


def test_owner_wav_skips_search(tmp_path, monkeypatch):
    (tmp_path / "voice.wav").write_bytes(b"mine")
    monkeypatch.setattr(v, "search", lambda a: pytest.fail("should not search"))
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], d["source"], changed) == ("pending", "owner", True)


def test_no_author_is_none(tmp_path, monkeypatch):   # Review Focus 3
    monkeypatch.setattr(v, "search", lambda a: pytest.fail("should not search"))
    d, _ = v.ensure(tmp_path, None, "book.epub")
    assert d["state"] == "none" and v.choose(tmp_path, "george")["state"] == "george"
    assert v.clone_wav(tmp_path) is None


def test_lookup_error_is_none_not_raise(tmp_path, monkeypatch):
    def boom(author):
        raise OSError("HTTP Error 403: Forbidden")
    monkeypatch.setattr(v, "search", boom)
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], changed) == ("none", True) and "403" in d["error"]


def test_replaced_wav_after_approval_is_pending_again(tmp_path, lookup):   # Review Focus 2
    v.ensure(tmp_path, "Ann Author", "book.epub")
    v.choose(tmp_path, "approve")
    assert v.clone_wav(tmp_path) == tmp_path / "voice.wav"
    (tmp_path / "voice.wav").write_bytes(b"a different voice")
    assert v.clone_wav(tmp_path) is None
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], changed) == ("pending", True)


def test_next_candidate_walks_then_runs_out(tmp_path, lookup):
    v.ensure(tmp_path, "Ann Author", "book.epub")
    d = v.next_candidate(tmp_path)
    assert (d["state"], d["index"], lookup["cut"][-1]) == ("pending", 1, "https://youtu.be/b")
    assert v.next_candidate(tmp_path)["state"] == "none"


def test_choose_rejects_unknown(tmp_path, lookup):
    v.ensure(tmp_path, "Ann Author", "book.epub")
    with pytest.raises(ValueError):
        v.choose(tmp_path, "delete")


def test_owner_wav_overrides_a_failed_lookup(tmp_path, monkeypatch):   # final review 1
    monkeypatch.setattr(v, "search", lambda a: [])
    assert v.ensure(tmp_path, "Ann Author", "book.epub")[0]["state"] == "none"
    (tmp_path / "voice.wav").write_bytes(b"mine")
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], d["source"], changed) == ("pending", "owner", True)


def test_owner_wav_replacing_a_search_clip_is_labelled_owner(tmp_path, lookup):   # final review 1/7
    v.ensure(tmp_path, "Ann Author", "book.epub")
    (tmp_path / "voice.wav").write_bytes(b"mine")
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], d["source"], changed) == ("pending", "owner", True)


def test_search_error_retries_on_the_next_run(tmp_path, lookup, monkeypatch):   # final review 1
    real = v.search
    monkeypatch.setattr(v, "search", lambda a: (_ for _ in ()).throw(OSError("network down")))
    assert v.ensure(tmp_path, "Ann Author", "book.epub")[0]["state"] == "none"
    monkeypatch.setattr(v, "search", real)
    d, changed = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], changed) == ("pending", True)


def test_try_next_on_owner_clip_searches(tmp_path, lookup):   # final review 2
    (tmp_path / "voice.wav").write_bytes(b"mine")
    v.ensure(tmp_path, "Ann Author", "book.epub")
    d = v.next_candidate(tmp_path)
    assert (d["state"], d["source"], lookup["cut"]) == ("pending", "search", ["https://youtu.be/a"])


def test_stale_actions_change_nothing(tmp_path, lookup):   # final review 4
    v.ensure(tmp_path, "Ann Author", "book.epub")
    v.choose(tmp_path, "approve")
    before = (tmp_path / "voice.json").read_bytes(), (tmp_path / "voice.wav").read_bytes()
    for act in (lambda: v.next_candidate(tmp_path), lambda: v.choose(tmp_path, "george"),
                lambda: v.choose(tmp_path, "approve")):
        with pytest.raises(ValueError):
            act()
    assert ((tmp_path / "voice.json").read_bytes(), (tmp_path / "voice.wav").read_bytes()) == before


def test_use_link_replaces_the_clip_and_try_next_resumes(tmp_path, lookup):
    v.ensure(tmp_path, "Ann Author", "book.epub")
    d = v.use_link(tmp_path, "https://youtu.be/mine")
    assert (d["state"], d["index"], (tmp_path / "voice.wav").read_bytes()) == ("pending", 0, b"https://youtu.be/mine")
    assert v.next_candidate(tmp_path)["candidates"][1]["url"] == "https://youtu.be/a"   # the search list is kept


def test_use_link_works_after_nothing_was_found(tmp_path, monkeypatch, lookup):
    monkeypatch.setattr(v, "search", lambda a: [])
    assert v.ensure(tmp_path, "Ann Author", "book.epub")[0]["state"] == "none"
    assert v.use_link(tmp_path, "https://www.youtube.com/watch?v=x")["state"] == "pending"


def test_use_link_rejects_non_youtube_and_approved(tmp_path, lookup):
    v.ensure(tmp_path, "Ann Author", "book.epub")
    with pytest.raises(ValueError):
        v.use_link(tmp_path, "file:///C:/secret.wav")
    v.choose(tmp_path, "approve")
    with pytest.raises(ValueError):
        v.use_link(tmp_path, "https://youtu.be/mine")


def test_use_link_bad_video_keeps_old_clip_and_says_why(tmp_path, lookup, monkeypatch):
    v.ensure(tmp_path, "Ann Author", "book.epub")
    monkeypatch.setattr(v, "cut_clip", lambda url, out: (_ for _ in ()).throw(OSError("Video unavailable")))
    d = v.use_link(tmp_path, "https://youtu.be/dead")
    assert (d["state"], (tmp_path / "voice.wav").read_bytes()) == ("pending", b"https://youtu.be/a")
    assert "Video unavailable" in d["error"]


SR = 24000


def _speech(seconds, bed=0.0, level=0.3, seed=0):
    """Phrases of noise with silent gaps between them, like speech; `bed` is a steady tone under it, like music."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    on = (t % 1.5) < 1.0   # 1 s phrase, 0.5 s pause
    room = 0.001 * rng.standard_normal(len(t))   # a real room is never digital zero (about -60 dBFS)
    return (level * rng.standard_normal(len(t)) * on + room + bed * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_best_window_scores_music_under_the_voice_lower():
    clean, music = v.best_window(_speech(30), SR)[1], v.best_window(_speech(30, bed=0.05), SR)[1]
    assert clean >= v.CLEAN > music


def test_best_window_finds_the_clean_stretch_and_skips_silence():
    a = np.concatenate([_speech(40, bed=0.05), np.zeros(40 * SR, np.float32), _speech(40, seed=1)])
    start, score = v.best_window(a, SR)
    assert start >= 80 * SR - SR and score >= v.CLEAN   # not the music, not the digital silence


def test_cut_clip_is_25s_of_the_clean_part_at_a_normal_level(tmp_path, monkeypatch):
    import soundfile as sf
    src = np.concatenate([_speech(100, bed=0.05), _speech(60, level=0.01, seed=2)])   # quiet but clean at the end

    class Y:
        def __init__(self, opts): self.tmpl = opts["outtmpl"]
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def download(self, urls): sf.write(self.tmpl.replace("%(ext)s", "wav"), src, SR)

    monkeypatch.setattr(v, "_ydl", Y)
    q = v.cut_clip("https://youtu.be/x", tmp_path / "voice.wav")
    a, sr = sf.read(tmp_path / "voice.wav", dtype="float32")
    assert sr == SR and abs(len(a) / SR - v.LENGTH) < 0.1 and q >= v.CLEAN
    assert -22 < 20 * np.log10(np.percentile(np.abs(a), 99)) < 0   # turned up from -40 dBFS


def test_cut_clip_short_video_uses_what_there_is(tmp_path, monkeypatch):   # deferred minor: under 85 s
    import soundfile as sf

    class Y:
        def __init__(self, opts): self.tmpl = opts["outtmpl"]
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def download(self, urls): sf.write(self.tmpl.replace("%(ext)s", "wav"), _speech(40), SR)

    monkeypatch.setattr(v, "_ydl", Y)
    v.cut_clip("https://youtu.be/x", tmp_path / "voice.wav")
    assert abs(sf.info(tmp_path / "voice.wav").duration - v.LENGTH) < 0.1


def test_cut_clip_shortens_long_pauses(tmp_path, monkeypatch):
    import soundfile as sf   # the clone learns from speech; a 1.5 s pause is 1.5 s of nothing to learn
    rng = np.random.default_rng(0)
    t = np.arange(200 * SR) / SR
    src = (0.3 * rng.standard_normal(len(t)) * ((t % 2.5) < 1.0) + 0.001 * rng.standard_normal(len(t))).astype(np.float32)

    class Y:
        def __init__(self, opts): self.tmpl = opts["outtmpl"]
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def download(self, urls): sf.write(self.tmpl.replace("%(ext)s", "wav"), src, SR)

    monkeypatch.setattr(v, "_ydl", Y)
    v.cut_clip("https://youtu.be/x", tmp_path / "voice.wav")
    a, _ = sf.read(tmp_path / "voice.wav", dtype="float32")
    db = v._levels(a, SR)
    quiet, run, longest = db < db.max() - 30, 0, 0
    for q in quiet:
        run = run + 1 if q else 0
        longest = max(longest, run)
    assert longest * v.FRAME <= 0.3 and abs(len(a) / SR - v.LENGTH) < 0.1


def test_cut_clip_takes_the_video_not_its_playlist(tmp_path, monkeypatch):
    import soundfile as sf   # a watch?v=X&list=... link: item 1 of the list may be private or someone else

    class Y:
        def __init__(self, opts): self.opts = opts
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def download(self, urls):
            assert self.opts.get("noplaylist") is True
            sf.write(self.opts["outtmpl"].replace("%(ext)s", "wav"), _speech(40), SR)

    monkeypatch.setattr(v, "_ydl", Y)
    v.cut_clip("https://www.youtube.com/watch?v=zR9cPJ5zZNU&list=PLx&index=3", tmp_path / "voice.wav")


@pytest.fixture
def scored(monkeypatch):
    """Four candidates; the cut clip's quality is set per URL."""
    quality = {}
    monkeypatch.setattr(v, "search", lambda a: [{"id": k, "url": k, "title": f"Ann Author on {k}", "channel": "Talks",
                                                 "duration": 600} for k in "abcde"])

    def cut(url, out):
        out.write_bytes(url.encode())
        return quality.get(url, 40.0)
    monkeypatch.setattr(v, "cut_clip", cut)
    return quality


def test_noisy_candidates_are_passed_over(tmp_path, scored):
    scored.update(a=12.0, b=18.0)
    d, _ = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], d["index"], d["quality"], (tmp_path / "voice.wav").read_bytes()) == ("pending", 2, 40.0, b"c")


def test_all_noisy_takes_the_cleanest_tried_and_try_next_moves_past_them(tmp_path, scored):
    scored.update(a=12.0, b=20.0, c=15.0, d=10.0, e=11.0)
    d, _ = v.ensure(tmp_path, "Ann Author", "book.epub")
    assert (d["state"], d["index"], (tmp_path / "voice.wav").read_bytes()) == ("pending", 1, b"b")   # 4 tried
    d = v.next_candidate(tmp_path)
    assert (d["index"], (tmp_path / "voice.wav").read_bytes()) == (4, b"e")   # not a, b, c or d again


def test_rank_puts_interviews_and_podcasts_last():
    e = lambda i, t, ch="Somebody": {"id": i, "title": t, "channel": ch, "duration": 1200}
    got = v.rank([e("p", "Pete Holmes & Rupert Spira Discuss Non-Duality"), e("i", "Rupert Spira interview with Renate"),
                  e("t", "Rupert Spira: The Nature of Awareness"), e("own", "Time Is Never Experienced", "Rupert Spira")],
                 "Rupert Spira")
    assert [x["id"] for x in got] == ["own", "t", "p", "i"]
