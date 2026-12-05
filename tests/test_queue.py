import json
import os
import urllib.parse

import pytest

import e2a.queue as q
from conftest import make_epub
from e2a import voice
from e2a.queue import existing_copies, run_queue

AI = "AI (Kokoro bm_george)"
REAL_ENSURE = voice.ensure
sent: list[tuple[str, str]] = []


@pytest.fixture
def env(tmp_path, fake_tts, monkeypatch):
    monkeypatch.setattr(q, "check_setup", lambda library, models, work: None)
    sent.clear()
    monkeypatch.setattr(q, "send_email", lambda subject, text, to=None: sent.append((subject, text)))   # never the real API

    def george(wd, author, file):   # existing tests: every book reads in George, no lookup
        return voice.load(wd) or voice.save(wd, {"file": file, "author": author, "state": "george", "source": "search",
                                                  "candidates": [], "index": 0, "hash": None, "error": None}), False
    monkeypatch.setattr(voice, "ensure", george)
    root, lib = tmp_path / "root", tmp_path / "lib"
    (root / "inbox").mkdir(parents=True)
    lib.mkdir()
    from e2a import settings   # never the real library from the defaults
    settings.save(root, {"libraries": [str(lib)]})
    return root, lib, tmp_path


def drop(root, tmp_path, name, title="Test Book", author="Ann Author"):
    (tmp_path / f"src-{name}").mkdir()
    src = make_epub(tmp_path / f"src-{name}", {"xhtml/p.xhtml": "<p id='p'>Preface</p><p>words here again</p>"},
                    [("Preface", "xhtml/p.xhtml#p", [])], meta={"title": title, "creator": author})
    return src.rename(root / "inbox" / name)


def run(root, lib, tmp_path, **kw):
    return run_queue(root, lib, tmp_path / "models", settle=kw.pop("settle", 0), **kw)


def log(root):
    return (root / "queue.log").read_text(encoding="utf-8")


def test_success_moves_to_done_and_installs(env):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "done" / "Test Book.epub").exists() and not list((root / "inbox").iterdir())
    folder = lib / "Ann Author" / "Test Book"
    assert (folder / "Test Book.m4b").exists() and (folder / "Test Book - Ann Author.epub").exists()
    text = log(root)
    assert "picked up" in text and "Chapter 2/2" in text and "installed" in text
    assert not (root / "queue.lock").exists()


def test_live_lock_exits_and_stale_lock_is_taken(env):   # Review Focus 3
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    (root / "queue.lock").write_text(str(os.getpid()))
    assert run(root, lib, tmp) == 0
    assert (root / "inbox" / "Test Book.epub").exists() and (root / "queue.lock").read_text() == str(os.getpid())
    (root / "queue.lock").write_text("999999")
    assert run(root, lib, tmp) == 0
    assert (root / "done" / "Test Book.epub").exists() and not (root / "queue.lock").exists()


def test_growing_file_waits(env):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp, settle=120) == 0
    assert (root / "inbox" / "Test Book.epub").exists() and not (lib / "Ann Author").exists()


def test_oldest_dropped_first(env):
    root, lib, tmp = env
    first = drop(root, tmp, "First.epub", title="First")
    second = drop(root, tmp, "Second.epub", title="Second")
    os.utime(second, (1_550_000_000, 1_550_000_000))   # a 2019 download copied in later must not jump the queue
    run(root, lib, tmp)
    text = log(root)
    assert text.index("picked up  First.epub") < text.index("picked up  Second.epub")


def test_bad_book_goes_to_failed_and_queue_continues(env):
    root, lib, tmp = env
    (root / "inbox" / "Broken.epub").write_bytes(b"not a zip")
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "failed" / "Broken.epub").exists() and "broken EPUB" in (
        root / "failed" / "Broken.epub.txt").read_text(encoding="utf-8")
    assert (root / "done" / "Test Book.epub").exists()


def test_setup_error_leaves_file_in_inbox(env, monkeypatch):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    def broken(library, models, work):
        raise q.SetupError("ffmpeg not found")
    monkeypatch.setattr(q, "check_setup", broken)
    assert run(root, lib, tmp) == 0
    assert (root / "inbox" / "Test Book.epub").exists() and "ffmpeg not found" in log(root)


def test_human_narrated_copy_is_skipped(env):   # Review Focus 2
    root, lib, tmp = env
    human = lib / "Other Author Spelling" / "Test Book"
    human.mkdir(parents=True)
    (human / "Test Book.m4b").write_bytes(b"a real narrator")
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "skipped" / "Test Book.epub").exists()
    assert str(human) in (root / "skipped" / "Test Book.epub.txt").read_text(encoding="utf-8")
    assert sorted(p.relative_to(lib).as_posix() for p in lib.rglob("*")) == [
        "Other Author Spelling", "Other Author Spelling/Test Book", "Other Author Spelling/Test Book/Test Book.m4b"]


def test_ai_copy_is_replaced(env):
    root, lib, tmp = env
    ours = lib / "Ann Author" / "Test Book"
    ours.mkdir(parents=True)
    (ours / "Test Book.m4b").write_bytes(b"old render")
    (ours / "metadata.json").write_text(json.dumps({"narrators": [AI]}), encoding="utf-8")
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "done" / "Test Book.epub").exists() and (ours / "Test Book.m4b").read_bytes() != b"old render"


def test_title_match_ignores_subtitle_and_case_but_not_other_titles(tmp_path):   # Review Focus 2
    for folder in ["Low/Being Guru Rinpoche - A Commentary", "James Low/being guru rinpoche", "Dowman/Garuda",
                   "Dowman/The Flight of the Garuda (Dowman)", "Empty/Being Guru Rinpoche"]:
        (tmp_path / folder).mkdir(parents=True)
        if not folder.startswith("Empty"):
            (tmp_path / folder / "a.m4b").write_bytes(b"x")
    (tmp_path / "James Low/being guru rinpoche/metadata.json").write_text(json.dumps({"narrators": [AI]}))
    found = {p.relative_to(tmp_path).as_posix(): ai for p, ai in existing_copies(tmp_path, "Being Guru Rinpoche")}
    assert found == {"Low/Being Guru Rinpoche - A Commentary": False, "James Low/being guru rinpoche": True}
    found = {p.relative_to(tmp_path).as_posix() for p, _ in existing_copies(tmp_path, "The Flight of the Garuda")}
    assert found == {"Dowman/The Flight of the Garuda (Dowman)"}


def test_resume_after_kill(env):   # Review Focus 3
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    cache = sorted((root / "work").glob("*/cache/*.wav"))
    stamps = [p.stat().st_mtime_ns for p in cache]
    (root / "done" / "Test Book.epub").rename(root / "inbox" / "Test Book.epub")   # killed mid-book, file still in inbox
    (root / "queue.lock").write_text("999999")
    assert run(root, lib, tmp) == 0
    assert sorted((root / "work").glob("*/cache/*.wav")) == cache and [p.stat().st_mtime_ns for p in cache] == stamps
    assert (root / "done" / "Test Book.epub").exists()


def test_queue_command(env, monkeypatch):
    from e2a.cli import main
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    monkeypatch.setattr(q, "_born", lambda p: 1_550_000_000.0)   # arrived and settled long ago
    os.utime(root / "inbox" / "Test Book.epub", (1_550_000_000, 1_550_000_000))
    assert main(["queue", "--root", str(root), "--library", str(lib), "--models", str(tmp / "m"), "--night", "1-3"]) == 0
    assert (root / "done" / "Test Book.epub").exists()


def test_prepare_still_needs_a_book():
    from e2a.cli import main
    with pytest.raises(SystemExit):
        main(["prepare"])


@pytest.mark.skipif(os.name != "nt", reason="process start times via the Windows API")
def test_lock_from_before_a_reboot_is_stale_even_if_its_pid_is_reused(env):   # Review Focus 3
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    lock = root / "queue.lock"
    lock.write_text(str(os.getpid()))              # a live PID, but this process started after the lock was written
    os.utime(lock, (1_550_000_000, 1_550_000_000))
    assert run(root, lib, tmp) == 0
    assert (root / "done" / "Test Book.epub").exists()


def test_queue_runs_without_a_console(env, monkeypatch):   # the scheduled task uses pythonw: no stdout/stderr
    import sys
    from e2a.cli import main
    root, lib, tmp = env
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert main(["queue", "--root", str(root), "--library", str(lib), "--models", str(tmp / "m")]) == 0


def test_unreadable_book_of_any_kind_fails_and_queue_continues(env):   # final review C1
    import zipfile
    root, lib, tmp = env
    bad = root / "inbox" / "No Spine.epub"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:'
                   'xmlns:container" version="1.0"><rootfiles><rootfile full-path="p.opf"/></rootfiles></container>')
        z.writestr("p.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata/>'
                   '<manifest/></package>')
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "failed" / "No Spine.epub").exists() and (root / "failed" / "No Spine.epub.txt").exists()
    assert (root / "done" / "Test Book.epub").exists() and "failed  No Spine.epub" in log(root)


def test_title_match_handles_real_library_folder_names(tmp_path):   # final review I3
    for folder in ["Andrew Huberman/Protocols_ An Operating Manual for the Human Body [B0D6828XPN]",
                   "A/2006 - Being Guru Rinpoche", "B/Vol 1 - The Flight of the Garuda {Read by Someone}"]:
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "a.m4b").write_bytes(b"x")
    assert len(existing_copies(tmp_path, "Protocols")) == 1
    assert len(existing_copies(tmp_path, "Being Guru Rinpoche")) == 1
    assert len(existing_copies(tmp_path, "The Flight of the Garuda")) == 1


def test_multi_disc_human_recording_is_seen_and_never_overwritten(env):   # final review I4
    root, lib, tmp = env
    disc = lib / "Ann Author" / "Test Book" / "Disc 1"
    disc.mkdir(parents=True)
    (disc / "01.mp3").write_bytes(b"real")
    (lib / "Ann Author" / "Test Book" / "Companion.pdf").write_bytes(b"pdf")
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "skipped" / "Test Book.epub").exists()
    assert sorted(p.name for p in (lib / "Ann Author" / "Test Book").rglob("*")) == ["01.mp3", "Companion.pdf", "Disc 1"]


def test_settle_counts_from_arrival_not_the_copied_mtime(env):   # final review I8
    root, lib, tmp = env
    p = drop(root, tmp, "Test Book.epub")
    os.utime(p, (1_550_000_000, 1_550_000_000))   # a copy keeps the 2019 mtime but only just landed
    assert run(root, lib, tmp, settle=120) == 0
    assert p.exists()


def test_a_run_that_did_something_sends_one_summary(env):
    root, lib, tmp = env
    (root / "inbox" / "Broken.epub").write_bytes(b"not a zip")
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    assert len(sent) == 1
    subject, text = sent[0]
    assert subject == "e2a: 1 installed, 1 failed"
    assert "Test Book.epub" in text and str(lib / "Ann Author" / "Test Book") in text and "broken EPUB" in text


def test_an_idle_run_sends_nothing(env):
    root, lib, tmp = env
    run(root, lib, tmp)
    assert sent == []


def test_a_setup_problem_is_emailed_once_not_every_run(env, monkeypatch):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    def broken(library, models, work):
        raise q.SetupError("ffmpeg not found")
    monkeypatch.setattr(q, "check_setup", broken)
    run(root, lib, tmp)
    run(root, lib, tmp)
    assert [s for s, _ in sent] == ["e2a: setup problem"] and "ffmpeg not found" in sent[0][1]
    monkeypatch.setattr(q, "check_setup", lambda library, models, work: None)
    run(root, lib, tmp)
    run(root, lib, tmp)
    monkeypatch.setattr(q, "check_setup", broken)
    (root / "done" / "Test Book.epub").rename(root / "inbox" / "Test Book.epub")
    run(root, lib, tmp)
    assert [s for s, _ in sent] == ["e2a: setup problem", "e2a: 1 installed", "e2a: setup problem"]


def test_a_failed_email_is_logged_and_never_stops_the_queue(env, monkeypatch):
    root, lib, tmp = env
    def down(subject, text):
        raise OSError("no network")
    monkeypatch.setattr(q, "send_email", down)
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "done" / "Test Book.epub").exists() and "email failed" in log(root)


def test_send_email_posts_to_resend(monkeypatch):
    import io
    import urllib.request
    seen = []
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: seen.append(req) or io.BytesIO(b"{}"))
    q.send_email("e2a: 1 installed", "body", to="you@example.com")
    (req,) = seen
    assert req.full_url == "https://api.resend.com/emails" and req.get_header("Authorization") == "Bearer re_test"
    assert json.loads(req.data) == {"from": "e2a <onboarding@resend.dev>", "to": ["you@example.com"],
                                    "subject": "e2a: 1 installed", "text": "body"}
    monkeypatch.delenv("RESEND_API_KEY")
    with pytest.raises(OSError, match="RESEND_API_KEY"):
        q.send_email("s", "t", to="you@example.com")


def test_status_page_shows_waiting_done_and_failed(env):
    root, lib, tmp = env
    (root / "inbox" / "Broken & Co.epub").write_bytes(b"not a zip")
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    drop(root, tmp, "Later.epub", title="Later")
    run(root, lib, tmp, settle=120)   # too new: waits, but the page still refreshes
    page = (root / "status.html").read_text(encoding="utf-8")
    waiting, done, failed = (page.index(h) for h in ("Waiting", "Done", "Failed"))
    assert waiting < page.index("Later.epub") < done < page.index("Test Book.epub") < failed
    assert "Broken &amp; Co.epub" in page and "broken EPUB" in page and "Broken & Co" not in page
    assert '<meta http-equiv="refresh"' in page and "Chapter 2/2" in page


def test_status_page_shows_the_book_in_progress(tmp_path):
    from e2a.status import write_status
    root = tmp_path
    for d in ("inbox", "done", "skipped", "failed"):
        (root / d).mkdir()
    (root / "inbox" / "Garuda.epub").write_bytes(b"x")
    (root / "queue.lock").write_text(str(os.getpid()))
    (root / "queue.log").write_text("2026-10-20T22:01:00  picked up  Garuda.epub\n"
                                    "2026-10-20T22:05:00  chapter  Garuda.epub  Chapter 6/24: Preface (ETA 1:58)\n",
                                    encoding="utf-8")
    write_status(root, "night")
    page = (root / "status.html").read_text(encoding="utf-8")
    assert "Now" in page and "Garuda.epub" in page and "Chapter 6/24: Preface (ETA 1:58)" in page and "night" in page


def test_a_book_that_keeps_killing_the_queue_fails_and_the_next_one_runs(env):
    root, lib, tmp = env
    drop(root, tmp, "Killer.epub", title="Killer")
    drop(root, tmp, "Next.epub", title="Next")
    os.utime(root / "inbox" / "Next.epub")
    (root / "queue.log").write_text("".join(f"2026-10-21T0{i}:00:00  picked up  Killer.epub\n" for i in range(q.MAX_TRIES)),
                                    encoding="utf-8")
    assert run(root, lib, tmp) == 0
    assert (root / "failed" / "Killer.epub").exists() and "died 3 times" in (root / "failed" / "Killer.epub.txt").read_text()
    assert (root / "done" / "Next.epub").exists()
    assert "Killer.epub" in (root / "status.html").read_text(encoding="utf-8")
    assert sent and "1 failed" in sent[0][0] and "Killer.epub" in sent[0][1]


def test_pause_holds_the_queue_and_resume_lets_it_run(env, monkeypatch):
    root, lib, tmp = env
    frozen = []
    monkeypatch.setattr(q.power, "freeze_tree", lambda pid, on: frozen.append((pid, on)))
    drop(root, tmp, "Test Book.epub")
    q.set_paused(root, True)
    assert run(root, lib, tmp) == 0 and (root / "inbox" / "Test Book.epub").exists()
    q.write_status(root, "day")
    assert 'action="/resume"' in (root / "status.html").read_text(encoding="utf-8")
    q.set_paused(root, False)
    (root / "queue.lock").write_text(str(os.getpid()))   # a run in progress gets suspended and woken
    q.set_paused(root, True)
    q.set_paused(root, False)
    assert frozen == [(os.getpid(), True), (os.getpid(), False)]
    (root / "queue.lock").unlink()
    assert run(root, lib, tmp) == 0 and (root / "done" / "Test Book.epub").exists()
    assert 'action="/pause"' in (root / "status.html").read_text(encoding="utf-8")


@pytest.fixture
def lookup(monkeypatch):
    """The real voice lookup, with YouTube mocked: one candidate, its clip a few bytes of real WAV."""
    import numpy as np
    import soundfile as sf
    monkeypatch.setattr(voice, "ensure", REAL_ENSURE)
    monkeypatch.setattr(voice, "search", lambda a: [{"id": "x", "url": "https://youtu.be/x", "title": f"{a}: a talk",
                                                     "channel": "Talks", "duration": 600}])
    monkeypatch.setattr(voice, "cut_clip", lambda url, out: sf.write(out, np.zeros(2400, np.float32), 24000))


@pytest.fixture
def clone(monkeypatch, tmp_path):
    import numpy as np
    import e2a.cli as cli
    spoken = []

    class Clone:
        max_chars = 240

        def __init__(self, model_dir, wav, speed=1.0, threads=8):
            self.sid, self.speed, self.threads = "xtts:test", speed, threads

        def set_threads(self, n):
            self.threads = n

        def synth(self, text):
            spoken.append(text)
            return np.zeros(240, np.float32)

    monkeypatch.setattr(cli, "CloneNarrator", Clone)
    monkeypatch.setattr(cli, "ensure_xtts", lambda m: tmp_path)
    return spoken


def wd_of(root, name, title="Test Book"):
    from e2a.cli import work_dir
    return work_dir(root / "work", root / "inbox" / name, title)


def at(h, m=0):
    from datetime import datetime, timedelta
    return lambda: datetime.now().replace(hour=h, minute=m) + timedelta(days=1)   # after the test files landed


def narrators(lib, title="Test Book"):
    return json.loads((lib / "Ann Author" / title / "metadata.json").read_text(encoding="utf-8"))["narrators"]


def test_new_book_waits_for_voice_and_emails_once(env, lookup):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    assert (root / "inbox" / "Test Book.epub").exists() and "waiting" in log(root)
    assert len(sent) == 1 and "1 waiting" in sent[0][0]
    assert run(root, lib, tmp) == 0
    assert len(sent) == 1 and "picked up" not in log(root)


def test_lookup_failure_waits_and_queue_continues(env, lookup, monkeypatch):   # Review Focus 1
    root, lib, tmp = env

    def blocked(author):
        raise OSError("HTTP Error 403: Forbidden")
    monkeypatch.setattr(voice, "search", blocked)
    drop(root, tmp, "a.epub", title="Book A")
    drop(root, tmp, "b.epub", title="Book B")
    b = wd_of(root, "b.epub", "Book B")
    b.mkdir(parents=True)
    voice.save(b, {"file": "b.epub", "author": "Ann Author", "state": "george", "source": "search", "candidates": [],
                   "index": 0, "hash": None, "error": None})
    assert run(root, lib, tmp) == 0
    assert (root / "inbox" / "a.epub").exists() and (root / "done" / "b.epub").exists()
    assert "403" in voice.load(wd_of(root, "a.epub", "Book A"))["error"]


def test_approved_clone_renders_in_day_mode_too(env, lookup, clone):   # owner: always be transcribing something
    root, lib, tmp = env
    drop(root, tmp, "c.epub", title="Clone Book")
    assert run(root, lib, tmp, clock=at(14)) == 0
    voice.choose(wd_of(root, "c.epub", "Clone Book"), "approve")
    assert run(root, lib, tmp, clock=at(14)) == 0
    assert (root / "done" / "c.epub").exists() and clone
    assert narrators(lib, "Clone Book") == ["AI (XTTS clone of Ann Author)"]


def test_status_page_approved_clone_is_not_told_to_wait_for_night(env, lookup):
    from e2a.status import write_status
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp, clock=at(14))
    voice.choose(wd_of(root, "Test Book.epub"), "approve")
    write_status(root, "day")
    assert "22:00" not in (root / "status.html").read_text(encoding="utf-8")


def test_redropped_george_copy_is_revoiced(env, lookup, clone):
    root, lib, tmp = env
    ours = lib / "Ann Author" / "Test Book"
    ours.mkdir(parents=True)
    (ours / "Test Book.m4b").write_bytes(b"old george render")
    (ours / "metadata.json").write_text(json.dumps({"narrators": [AI]}), encoding="utf-8")
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp, clock=at(23)) == 0
    assert (root / "inbox" / "Test Book.epub").exists()
    voice.choose(wd_of(root, "Test Book.epub"), "approve")
    assert run(root, lib, tmp, clock=at(23)) == 0
    assert (root / "done" / "Test Book.epub").exists() and narrators(lib) == ["AI (XTTS clone of Ann Author)"]


def test_is_ai_recognises_clone_narrator(tmp_path):
    (tmp_path / "metadata.json").write_text(json.dumps({"narrators": ["AI (XTTS clone of Keith Dowman)"]}),
                                            encoding="utf-8")
    assert q._is_ai(tmp_path)


def _post(root, path, data=b""):
    import threading
    import urllib.error
    import urllib.request
    srv = q.make_server(root, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=data, method="POST")
        opener = urllib.request.build_opener(type("NoRedirect", (urllib.request.HTTPRedirectHandler,),
                                                  {"redirect_request": lambda *a, **k: None}))
        try:
            return opener.open(req).status
        except urllib.error.HTTPError as e:
            return e.code
    finally:
        srv.shutdown()
        srv.server_close()


def test_status_page_offers_voice_buttons(env, lookup):
    from e2a.status import write_status
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    name = wd_of(root, "Test Book.epub").name
    write_status(root, "day")
    page = (root / "status.html").read_text(encoding="utf-8")
    assert f'<audio controls src="work/{name}/voice.wav?v=xtts:' in page and "Ann Author: a talk" in page
    for action in ("approve", "next", "george"):
        assert f'action="/voice/{name}/{action}"' in page


def test_status_page_drops_book_gone_from_inbox(env, lookup):   # Review Focus 4
    from e2a.status import write_status
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    (root / "inbox" / "Test Book.epub").unlink()
    write_status(root, "day")
    assert "voice.wav" not in (root / "status.html").read_text(encoding="utf-8")


def test_voice_post_approves(env, lookup):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    wd = wd_of(root, "Test Book.epub")
    assert _post(root, f"/voice/{wd.name}/approve") == 303
    assert voice.load(wd)["state"] == "approved"


def test_voice_post_rejects_forged_paths(env, lookup):   # Review Focus 5
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    wd = wd_of(root, "Test Book.epub")
    before = (wd / "voice.json").read_bytes()
    for path in ("/voice/..%2Finbox/approve", "/voice/../work/approve", "/voice/nope/approve",
                 f"/voice/{wd.name}/delete", f"/voice/{wd.name}"):
        assert _post(root, path) == 404, path
    assert (wd / "voice.json").read_bytes() == before


def test_player_url_changes_with_the_clip(env, lookup):   # final review 3: no stale browser cache
    import re
    from e2a.status import write_status
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    page = lambda: (write_status(root, "day"), (root / "status.html").read_text(encoding="utf-8"))[1]
    first = re.search(r'<audio controls src="([^"]+)"', page()).group(1)
    (wd_of(root, "Test Book.epub") / "voice.wav").write_bytes(b"another clip")
    run(root, lib, tmp)
    assert re.search(r'<audio controls src="([^"]+)"', page()).group(1) != first


def test_voice_post_link_uses_pasted_video(env, lookup):
    from e2a.status import write_status
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    wd = wd_of(root, "Test Book.epub")
    write_status(root, "day")
    assert f'action="/voice/{wd.name}/link"' in (root / "status.html").read_text(encoding="utf-8")
    url = "https://www.youtube.com/watch?v=mine"
    assert _post(root, f"/voice/{wd.name}/link", b"url=" + urllib.parse.quote(url, safe="").encode()) == 303
    d = voice.load(wd)
    assert (d["state"], d["candidates"][d["index"]]["url"]) == ("pending", url)


def test_status_server_will_not_share_its_port(env):   # another program on 8765 hijacked the page
    from http.server import HTTPServer, SimpleHTTPRequestHandler
    root, _, _ = env
    other = HTTPServer(("127.0.0.1", 0), SimpleHTTPRequestHandler)   # allow_reuse_address, like any python server
    try:
        with pytest.raises(OSError):
            q.make_server(root, other.server_address[1])
    finally:
        other.server_close()


def test_samples_are_looked_up_while_another_book_renders(env, lookup):   # owner: Spira books waited behind a render
    root, lib, tmp = env
    drop(root, tmp, "a.epub", title="Book A")
    drop(root, tmp, "b.epub", title="Book B")
    (root / "queue.lock").write_text(str(os.getpid()))   # a render holds the queue for hours
    waiting = q.lookup_voices(root, lib, settle=0)
    assert sorted(w[1] for w in waiting) == ["a.epub", "b.epub"]
    assert voice.load(wd_of(root, "a.epub", "Book A"))["state"] == "pending"
    assert q.lookup_voices(root, lib, settle=0) == []   # once per book


def test_lookups_take_turns(env, lookup):   # the status server and a queue run never look up the same book at once
    root, lib, tmp = env
    drop(root, tmp, "a.epub", title="Book A")
    (root / "lookup.lock").write_text(str(os.getpid()))
    assert q.lookup_voices(root, lib, settle=0) == []
    assert run(root, lib, tmp) == 0
    assert voice.load(wd_of(root, "a.epub", "Book A")) is None and (root / "inbox" / "a.epub").exists()


def test_status_page_shows_clip_quality(env, lookup):
    from e2a.status import write_status
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    wd = wd_of(root, "Test Book.epub")
    voice.save(wd, {**voice.load(wd), "quality": 19.4})
    write_status(root, "day")
    assert "19 dB" in (root / "status.html").read_text(encoding="utf-8")


def test_installed_line_reports_read_along(env):   # final review I3: unattended runs must say which books got one
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    assert run(root, lib, tmp) == 0
    line = next(l for l in log(root).splitlines() if "  installed  " in l)
    assert "read-along: skipped (disabled in tests)" in line
