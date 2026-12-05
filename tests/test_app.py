"""The status app: queue controls, speed switch, settings, history, help and the library scanner."""
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from datetime import datetime

import pytest

import e2a.queue as q
from e2a import library, power, settings
from e2a.status import history_page, waiting
from test_queue import drop, env, log, run   # noqa: F401  (env is a fixture)


def request(root, path, data=None, headers=None, method=None):
    srv = q.make_server(root, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", data=data,
                                     headers=headers or {}, method=method or ("POST" if data is not None else "GET"))
        opener = urllib.request.build_opener(type("NoRedirect", (urllib.request.HTTPRedirectHandler,),
                                                  {"redirect_request": lambda *a, **k: None}))
        try:
            r = opener.open(req)
            return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setattr(power, "OVERRIDE", None)
    monkeypatch.setattr(power, "THREADS", dict(power.THREADS))


# --- queue controls ---------------------------------------------------------------------------------------------

def test_move_up_changes_the_order_the_queue_takes(env):
    root, lib, tmp = env
    for n in ("A.epub", "B.epub", "C.epub"):
        drop(root, tmp, n, title=n[0])
    assert q.move_up(root, "C.epub") and [p.name for p in waiting(root)] == ["A.epub", "C.epub", "B.epub"]
    assert not q.move_up(root, "nope.epub")
    run(root, lib, tmp)
    picked = [l.split("  ")[2] for l in log(root).splitlines() if "  picked up  " in l]
    assert picked == ["A.epub", "C.epub", "B.epub"]


def test_retry_puts_a_failed_book_back_in_the_inbox(env):
    root, lib, tmp = env
    (root / "failed").mkdir()
    (root / "failed" / "X.epub").write_bytes(b"x")
    (root / "failed" / "X.epub.txt").write_text("why", encoding="utf-8")
    assert not q.retry(root, "failed", "../failed/X.epub") and not q.retry(root, "done", "X.epub")
    assert not q.retry(root, "failed", "nope.epub")
    assert q.retry(root, "failed", "X.epub")
    assert (root / "inbox" / "X.epub").exists() and not (root / "failed" / "X.epub.txt").exists()
    assert "  retry  X.epub" in log(root)


def fake_run(root, name="Book.epub"):
    """A sleeping process standing in for a queue run on `name`."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (root / "inbox" / name).write_bytes(b"book")
    (root / "queue.lock").write_text(str(p.pid))
    with open(root / "queue.log", "a", encoding="utf-8") as f:
        f.write(f"2026-11-15T09:00:00  picked up  {name}\n")
    return p


def test_skip_kills_the_run_and_moves_the_book_to_skipped(env):
    root, lib, tmp = env
    p = fake_run(root)
    try:
        assert q.skip_current(root, "Book.epub")
        assert p.wait(timeout=10) is not None
    finally:
        p.kill()
    assert (root / "skipped" / "Book.epub").exists() and not (root / "inbox" / "Book.epub").exists()
    assert "you skipped" in (root / "skipped" / "Book.epub.txt").read_text(encoding="utf-8")
    assert "  skipped  Book.epub  you skipped it" in log(root) and not (root / "queue.lock").exists()


def test_skip_with_nothing_running_does_nothing(env):
    root, lib, tmp = env
    drop(root, tmp, "Book.epub")
    assert not q.skip_current(root, "Book.epub") and (root / "inbox" / "Book.epub").exists()


def test_run_now_starts_the_scheduled_task(monkeypatch):
    seen = []
    monkeypatch.setattr(q.subprocess, "run", lambda args, **k: seen.append(args) or subprocess.CompletedProcess(args, 0))
    assert q.run_now() and seen == [["schtasks", "/Run", "/TN", "e2a queue"]]


def test_pause_twice_still_resumes_with_one_click(env, monkeypatch):   # NtSuspendProcess counts suspensions
    root, lib, tmp = env
    seen = []
    monkeypatch.setattr(q.power, "freeze_tree", lambda pid, on: seen.append(on))
    (root / "queue.lock").write_text(str(os.getpid()))
    q.set_paused(root, True)
    q.set_paused(root, True)
    q.set_paused(root, False)
    assert seen == [True, False]


def test_speed_switch_on_the_page(env):
    root, lib, tmp = env
    assert request(root, "/speed", b"speed=full")[0] == 303
    s, until = power.speed(datetime.now())
    assert s == "full" and until > datetime.now()
    page = (root / "status.html").read_text(encoding="utf-8")
    assert "Full speed until" in page and 'value="auto"' in page
    assert request(root, "/speed", b"speed=bogus")[0] == 404
    assert request(root, "/speed", b"speed=auto")[0] == 303 and power.speed(datetime.now())[0] == "auto"


def test_queue_page_buttons(env):
    root, lib, tmp = env
    for n in ("A.epub", "B.epub"):
        drop(root, tmp, n, title=n[0])
    (root / "failed").mkdir()
    (root / "failed" / "X.epub").write_bytes(b"x")
    q.write_status(root, "day")
    page = (root / "status.html").read_text(encoding="utf-8")
    assert 'action="/run"' in page and 'action="/up"' in page and 'value="B.epub"' in page
    assert 'action="/retry"' in page and 'value="X.epub"' in page
    for href in ("/history", "/scanner", "/settings", "/help"):
        assert f'href="{href}"' in page


def test_posts_from_another_site_are_refused(env):   # any web page could otherwise drive 127.0.0.1:8765
    root, lib, tmp = env
    assert request(root, "/pause", b"", {"Origin": "https://evil.example"})[0] == 403
    assert request(root, "/pause", b"", {"Host": "evil.example"})[0] == 403
    assert request(root, "/history", headers={"Host": "rebind.example"})[0] == 403
    assert not (root / q.PAUSED).exists()


# --- settings -----------------------------------------------------------------------------------------------------

def test_drop_folder_books_are_moved_in_and_rendered(env):
    root, lib, tmp = env
    box = tmp / "dropbox"
    box.mkdir()
    drop(root, tmp, "Book.epub").rename(box / "Book.epub")
    settings.save(root, {"libraries": [str(lib)], "watch": [str(box)]})
    run(root, lib, tmp)
    assert (root / "done" / "Book.epub").exists() and not (box / "Book.epub").exists()
    assert "  collected  Book.epub" in log(root)


def test_every_library_folder_is_checked_for_a_real_narrator(env):
    root, lib, tmp = env
    other = tmp / "lib2" / "Ann Author" / "Test Book"
    other.mkdir(parents=True)
    (other / "book.mp3").write_bytes(b"human")
    settings.save(root, {"libraries": [str(lib), str(tmp / "lib2")]})
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    assert (root / "skipped" / "Test Book.epub").exists()


def test_queue_uses_the_settings_library_hours_and_threads(env, monkeypatch):
    root, lib, tmp = env
    settings.save(root, {"libraries": [str(lib)], "night": [20, 6], "threads": {"night": 6, "day": 1}})
    seen = []
    real = q.cli.render
    monkeypatch.setattr(q.cli, "render", lambda *a, **k: seen.append(k["night"]) or real(*a, **k))
    drop(root, tmp, "Test Book.epub")
    q.run_queue(root, None, tmp / "models", settle=0)
    assert seen == [(20, 6)] and power.THREADS == {"night": 6, "day": 1}
    assert (lib / "Ann Author" / "Test Book").is_dir()


def settings_form(lib, **kw):
    f = {"libraries": str(lib), "watch": "", "night_start": "21", "night_end": "6", "threads_night": "4",
         "threads_day": "1", "email": "me@example.com"}
    f.update(kw)
    return "&".join(f"{k}={urllib.parse.quote(v)}" for k, v in f.items()).encode()


def test_settings_page_saves_and_shows_problems(env):
    import urllib.parse   # noqa: F401  (settings_form)
    root, lib, tmp = env
    status, page = request(root, "/settings", settings_form(lib, night_start="99"))
    assert status == 200 and "Night start hour" in page and settings.load(root)["night"] == [22, 5]
    assert request(root, "/settings", settings_form(lib))[0] == 303
    assert settings.load(root)["night"] == [21, 6]
    status, page = request(root, "/settings")
    assert status == 200 and 'value="21"' in page and str(lib) in page


def test_help_and_history_pages(env):
    root, lib, tmp = env
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    status, page = request(root, "/history")
    assert status == 200 and "Test Book.epub" in page and "installed" in page
    status, page = request(root, "/help")
    assert status == 200 and "Full speed" in page and "Scanner" in page


def test_history_rows_newest_first_with_duration(tmp_path):
    (tmp_path / "queue.log").write_text(
        "2026-11-15T08:00:00  picked up  A.epub\n2026-11-15T09:05:00  installed  A.epub  D:/lib/A\n"
        "2026-11-15T10:00:00  skipped  B.epub  real narrator at D:/lib/B\n", encoding="utf-8")
    page = history_page(tmp_path)
    assert page.index("B.epub") < page.index("A.epub") and "1h 5m" in page


# --- scanner -------------------------------------------------------------------------------------------------------

def narrated_epub(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("OPS/c1.smil", "<smil/>")


def plain_epub(path):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("OPS/content.opf", "<package/>")


@pytest.fixture
def shelf(tmp_path):
    lib = tmp_path / "shelf"
    for d in ("Ann/Needs", "Ann/Ready", "Ann/Done", "Bob/Discs/Disc 1", "Bob/Discs/Disc 2"):
        (lib / d).mkdir(parents=True)
    (lib / "Ann/Needs/01.mp3").write_bytes(b"a")
    (lib / "Ann/Needs/02.mp3").write_bytes(b"a")
    (lib / "Ann/Ready/book.m4b").write_bytes(b"a")
    plain_epub(lib / "Ann/Ready/Ready.epub")
    (lib / "Ann/Done/book.m4b").write_bytes(b"a")
    narrated_epub(lib / "Ann/Done/Done.epub")
    (lib / "Bob/Discs/Disc 2/a.mp3").write_bytes(b"a")
    (lib / "Bob/Discs/Disc 1/a.mp3").write_bytes(b"a")
    return lib


def test_scan_groups_books_and_treats_disc_folders_as_one_book(tmp_path, shelf):
    books = {b["title"]: b for b in library.scan([shelf], tmp_path / "q")}
    assert {t: b["state"] for t, b in books.items()} == {"Needs": "needs", "Ready": "ready", "Done": "done",
                                                          "Discs": "needs"}
    assert books["Ready"]["author"] == "Ann" and books["Discs"]["author"] == "Bob"
    assert [p.parent.name for p in library.audio_files(shelf / "Bob/Discs")] == ["Disc 1", "Disc 2"]


def test_align_job_replaces_the_plain_epub_and_leaves_the_audio(env, shelf, monkeypatch):
    root, lib, tmp = env
    seen = []

    def fake_align(audio, epub, out, work, language=None):
        seen.append([p.name for p in audio])
        narrated_epub(out)
        return "1 chapters, 1 sentences"
    monkeypatch.setattr(library, "align", fake_align)
    ready = next(b for b in library.scan([shelf], root) if b["state"] == "ready")
    assert library.queue_align(root, [shelf], [ready["id"], "bogus"]) == 1
    assert next(b for b in library.scan([shelf], root) if b["title"] == "Ready")["queued"]
    run(root, shelf, tmp)
    assert seen == [["book.m4b"]] and (shelf / "Ann/Ready/book.m4b").read_bytes() == b"a"
    assert next(b for b in library.scan([shelf], root) if b["title"] == "Ready")["state"] == "done"
    assert "  aligned  Ann/Ready  1 chapters, 1 sentences" in log(root)


def test_a_failed_alignment_is_logged_and_the_queue_goes_on(env, shelf, monkeypatch):
    root, lib, tmp = env
    monkeypatch.setattr(library, "align", lambda *a, **k: (_ for _ in ()).throw(library.AlignError("timeline off")))
    library.queue_align(root, [shelf], [b["id"] for b in library.scan([shelf], root) if b["state"] == "ready"])
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    assert "  align failed  Ann/Ready  timeline off" in log(root) and (root / "done" / "Test Book.epub").exists()
    assert (shelf / "Ann/Ready/Ready.epub").exists()


def test_upload_puts_the_epub_in_the_folder_and_queues_it(env, shelf, monkeypatch):
    root, lib, tmp = env
    settings.save(root, {"libraries": [str(shelf)]})
    needs = next(b for b in library.scan([shelf], root) if b["title"] == "Needs")
    plain_epub(tmp / "up.epub")
    body = (tmp / "up.epub").read_bytes()
    assert request(root, "/upload?id=bogus", body)[0] == 404
    assert request(root, f"/upload?id={needs['id']}", b"not a zip")[0] == 400
    with zipfile.ZipFile(tmp / "notepub.zip", "w") as z:
        z.writestr("photo.jpg", "x")
    assert request(root, f"/upload?id={needs['id']}", (tmp / "notepub.zip").read_bytes())[0] == 400
    assert not list((shelf / "Ann/Needs").glob("*.epub*"))
    assert request(root, f"/upload?id={needs['id']}", body)[0] == 204
    assert (shelf / "Ann/Needs/Needs.epub").read_bytes() == body
    assert json.loads(next((root / "align").glob("*.json")).read_text(encoding="utf-8"))["label"] == "Ann/Needs"
    status, page = request(root, "/scanner")
    assert status == 200 and "Queued" in page and "Has read-along" in page


def test_scanner_align_buttons(env, shelf):
    root, lib, tmp = env
    settings.save(root, {"libraries": [str(shelf)]})
    status, page = request(root, "/scanner")
    assert status == 200 and 'action="/align-all"' in page and "Upload EPUB" in page
    assert request(root, "/align-all", b"")[0] == 303 and len(list((root / "align").glob("*.json"))) == 1


def test_scanner_names_the_cloned_voice_and_flags_george(env, shelf):
    root, lib, tmp = env
    (shelf / "Ann/Ready/metadata.json").write_text('{"narrators": ["AI (XTTS clone of Rupert Spira)"]}', encoding="utf-8")
    (shelf / "Ann/Done/metadata.json").write_text('{"narrators": ["AI (Kokoro bm_george)"]}', encoding="utf-8")
    settings.save(root, {"libraries": [str(shelf)]})
    page = request(root, "/scanner")[1]
    assert "voice: Rupert Spira (AI clone)" in page and page.count("AI George: needs a cloned voice") == 1


# --- final review fixes ------------------------------------------------------------------------------------------

def test_skip_refuses_when_another_book_is_running(env):   # final review I1: the page can be 30 s stale
    root, lib, tmp = env
    p = fake_run(root, "B.epub")
    try:
        assert not q.skip_current(root, "A.epub")
        assert p.poll() is None and (root / "inbox" / "B.epub").exists()
    finally:
        p.kill()
        p.wait()


def test_skip_confirm_survives_quotes_in_the_name(env):   # final review I2
    root, lib, tmp = env
    name = "Ender's Game ');alert(1);('.epub"
    p = fake_run(root, name)
    try:
        q.write_status(root, "day")
    finally:
        p.kill()
        p.wait()
    page = (root / "status.html").read_text(encoding="utf-8")
    assert "confirm(&quot;Skip Ender&#x27;s Game &#x27;);alert(1);(&#x27;.epub?" in page
    assert "&#39;" not in page.split('action="/skip"')[0][-300:]
    assert f'name="name" value="{name.replace(chr(39), "&#x27;")}"' in page


def test_an_offline_library_folder_stops_the_queue(env):   # final review C1: never "no copy found"
    root, lib, tmp = env
    settings.save(root, {"libraries": [str(lib), str(tmp / "offline")]})
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    assert (root / "inbox" / "Test Book.epub").exists() and not (lib / "Ann Author").exists()
    assert "  setup problem  Test Book.epub  library folder offline" in log(root)


def test_check_setup_needs_every_library(tmp_path):
    with pytest.raises(q.SetupError, match="library folder missing"):
        q.check_setup([tmp_path, tmp_path / "gone"], tmp_path, tmp_path)


def test_a_human_book_in_any_audio_format_is_seen(env):   # final review: ABS plays .aac, .wma, .mp4 ...
    root, lib, tmp = env
    for ext in (".aac", ".wma", ".mp4", ".wav"):
        d = lib / "Ann Author" / f"Book {ext[1:]}"
        d.mkdir(parents=True)
        (d / f"01{ext}").write_bytes(b"human")
        assert q.existing_copies(lib, f"Book {ext[1:]}") == [(d, False)]


def test_drop_folders_are_checked_during_a_long_run(env, monkeypatch):   # final review I3
    root, lib, tmp = env
    box = tmp / "dropbox"
    box.mkdir()
    later = drop(root, tmp, "Later.epub", title="Later").rename(tmp / "Later.epub")
    settings.save(root, {"libraries": [str(lib)], "watch": [str(box)]})
    real = q.cli.render
    def render(*a, **k):
        if later.exists():
            later.rename(box / "Later.epub")   # saved while the first book renders
        return real(*a, **k)
    monkeypatch.setattr(q.cli, "render", render)
    drop(root, tmp, "Test Book.epub")
    run(root, lib, tmp)
    assert (root / "done" / "Later.epub").exists()


def test_align_job_cleans_up_and_checks_disk_space(env, shelf, monkeypatch):   # final review C2
    root, lib, tmp = env

    def fake_align(audio, epub, out, work, language=None):
        (work / "align" / "audio").mkdir(parents=True)
        (work / "align" / "audio" / "book.m4b").write_bytes(b"copy")
        narrated_epub(out)
        return "1 chapters, 1 sentences"
    monkeypatch.setattr(library, "align", fake_align)
    library.queue_align(root, [shelf], None)
    run(root, shelf, tmp)
    assert "  aligned  Ann/Ready" in log(root) and not list((root / "work").glob("align-*"))

    plain_epub(shelf / "Ann/Done/Done.epub")   # plain again: ready
    library.queue_align(root, [shelf], None)
    monkeypatch.setattr(library.shutil, "disk_usage", lambda p: type("U", (), {"free": 2**20})())
    run(root, shelf, tmp)
    assert "  align failed  Ann/Done  not enough free disk" in log(root)


def test_align_jobs_follow_the_speed_switch(env, shelf, monkeypatch):   # final review I5
    root, lib, tmp = env
    seen = []
    monkeypatch.setattr(library.power, "set_priority", seen.append)
    monkeypatch.setattr(library, "align", lambda audio, epub, out, work, language=None: narrated_epub(out) or "ok")
    power.OVERRIDE = root / "speed.json"
    power.set_speed("gentle", datetime.now(), (0, 0))
    library.queue_align(root, [shelf], None)
    run(root, shelf, tmp)
    assert seen and seen[0] == "day"


def test_head_and_directory_listings_are_refused(env):   # final review M7
    root, lib, tmp = env
    assert request(root, "/queue.log", headers={"Host": "rebind.example"}, method="HEAD")[0] == 403
    assert request(root, "/work/")[0] == 404


def test_equal_night_hours_are_rejected(tmp_path):   # final review M3: 0-0 meant full speed all day
    from test_settings import form
    _, errors = settings.parse(form(tmp_path, night_start="3", night_end="3"), tmp_path / "q")
    assert any("same hour" in e for e in errors)


# --- priority fixes after the final review ----------------------------------------------------------------------

def test_an_unreadable_drop_folder_does_not_stop_the_queue(env, monkeypatch):
    root, lib, tmp = env
    bad, good = tmp / "unplugged", tmp / "dropbox"
    bad.mkdir()
    good.mkdir()
    drop(root, tmp, "Book.epub").rename(good / "Book.epub")
    real = q.Path.iterdir

    def iterdir(self):
        if self == bad:
            raise PermissionError(13, "denied", str(self))
        return real(self)
    monkeypatch.setattr(q.Path, "iterdir", iterdir)
    settings.save(root, {"libraries": [str(lib)], "watch": [str(bad), str(good)]})
    run(root, lib, tmp)
    assert (root / "done" / "Book.epub").exists()


def test_a_book_from_a_drop_folder_is_never_in_the_inbox_half_copied(env, monkeypatch):
    root, lib, tmp = env
    box = tmp / "dropbox"
    box.mkdir()
    drop(root, tmp, "Book.epub").rename(box / "Book.epub")
    (root / "inbox" / "Book.epub.part").write_bytes(b"left by a crash mid-copy")
    targets, real = [], q.shutil.move

    def move(src, dst):
        targets.append(os.path.basename(dst))
        return real(src, dst)
    monkeypatch.setattr(q.shutil, "move", move)
    assert q.collect(root, [box], datetime.now().timestamp() + 999, 0) == ["Book.epub"]
    assert targets and all(os.path.splitext(t)[1] not in q.BOOKS for t in targets)
    assert sorted(p.name for p in (root / "inbox").iterdir()) == ["Book.epub"]


def test_align_job_keeps_the_original_epub(env, shelf, monkeypatch):
    root, lib, tmp = env
    monkeypatch.setattr(library, "align", lambda audio, epub, out, work, language=None: narrated_epub(out) or "ok")
    plain = (shelf / "Ann/Ready/Ready.epub").read_bytes()
    library.queue_align(root, [shelf], None)
    run(root, shelf, tmp)
    assert (shelf / "Ann/Ready/Ready.epub.orig").read_bytes() == plain
    assert next(b for b in library.scan([shelf], root) if b["title"] == "Ready")["state"] == "done"


def test_a_library_at_a_drive_root_skips_system_folders(tmp_path, monkeypatch):
    def walking(*bad):
        def walk(top, onerror):
            for b in bad:
                onerror(PermissionError(13, "denied", os.path.join(top, b)))
            return iter([])
        return walk
    drive = os.path.abspath(os.sep)
    monkeypatch.setattr(q.os, "walk", walking("System Volume Information", "Recovery", "Config.Msi"))
    assert q.existing_copies(drive, "Anything") == []
    for lib, bad in ((tmp_path, "System Volume Information"), (drive, os.path.join("Books", "The $100 Startup"))):
        monkeypatch.setattr(q.os, "walk", walking(bad))
        with pytest.raises(q.SetupError, match="unreadable"):
            q.existing_copies(lib, "Anything")


def test_only_one_process_collects_at_a_time(env):   # final review: two collectors could delete a book
    root, lib, tmp = env
    box = tmp / "dropbox"
    box.mkdir()
    drop(root, tmp, "Book.epub").rename(box / "Book.epub")
    (root / "collect.lock").write_text(str(os.getpid()))
    assert q.collect(root, [box], datetime.now().timestamp() + 999, 0) == [] and (box / "Book.epub").exists()
    (root / "collect.lock").unlink()
    assert q.collect(root, [box], datetime.now().timestamp() + 999, 0) == ["Book.epub"]
    assert not (root / "collect.lock").exists()


def test_a_book_stranded_as_part_by_a_crash_is_finished(env):
    root, lib, tmp = env
    box = tmp / "dropbox"
    box.mkdir()
    (root / "inbox" / "Lost.epub.part").write_bytes(b"whole copy; the source was already deleted")
    assert q.collect(root, [box], datetime.now().timestamp(), 0) == ["Lost.epub"]
    assert (root / "inbox" / "Lost.epub").read_bytes().startswith(b"whole copy")


def test_the_orig_backup_is_never_half_written(env, shelf, monkeypatch):
    root, lib, tmp = env
    monkeypatch.setattr(library, "align", lambda audio, epub, out, work, language=None: narrated_epub(out) or "ok")
    targets, real = [], library.shutil.copyfile
    monkeypatch.setattr(library.shutil, "copyfile", lambda a, b: targets.append(str(b)) or real(a, b))
    library.queue_align(root, [shelf], None)
    run(root, shelf, tmp)
    assert targets and not any(t.endswith(".orig") for t in targets)
    assert (shelf / "Ann/Ready/Ready.epub.orig").exists()
