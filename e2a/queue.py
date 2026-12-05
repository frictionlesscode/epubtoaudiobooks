"""e2a queue: turn every EPUB/PDF dropped in the inbox into an installed audiobook, one book at a time."""
import contextlib
import ctypes
import errno
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime
from pathlib import Path

from e2a import cli, power, settings, voice
from e2a import library as scanner
from e2a.assemble import book_dir
from e2a.book import BookError, load_book
from e2a.pronounce import fold
from e2a.status import ORDER, _born, _events, current, help_page, history_page, scanner_page, settings_page, \
    waiting, write_status
from e2a.tts import ensure_model

FOLDERS = ("inbox", "done", "skipped", "failed", "work")
BOOKS = {".epub", ".pdf"}
AUDIO = scanner.AUDIO
MIN_FREE = 5 * 2**30
AI_PREFIX = ("AI (Kokoro", "AI (XTTS")   # every narrator label this tool writes
EMAIL_TO = settings.DEFAULTS["email"]   # Resend without a verified domain only delivers to the account's own address
EMAIL_FROM = "e2a <onboarding@resend.dev>"
OUTCOMES = ("installed", "skipped", "failed", "crashed", "waiting", "aligned", "align failed")
TASK = "e2a queue"   # the scheduled task scripts/install-queue-task.ps1 registers
PAUSED = "paused"   # this file in the queue folder holds the queue (the status page's Pause button)
MAX_TRIES = 3   # runs that died on a book (killed, native crash) before it is moved to failed


class SetupError(Exception):
    """The machine, not the book: no library, no ffmpeg, no voice model, no disk space. Try again later."""


def _title_key(s: str) -> str:
    """Folder name or title, compared without case, punctuation, a subtitle ("Title: Sub", "Title - Sub",
    "Title_ Sub"), a year or volume prefix ("2006 - Title"), or trailing tags ("(Translator)", "[ASIN]", "{Narrator}")."""
    s = re.sub(r"^\s*(\d{4}|(vol|volume|book)\.?\s*\d+)\s+-\s+", "", s, flags=re.I)
    s = re.split(r":| - |_", s, maxsplit=1)[0]
    s = re.sub(r"(\s*(\([^)]*\)|\[[^\]]*\]|\{[^}]*\}))+\s*$", "", s)
    return " ".join(re.sub(r"[^\w\s]", " ", fold(s)).split())


def _is_ai(folder: Path) -> bool:
    try:
        narrators = json.loads((folder / "metadata.json").read_text(encoding="utf-8")).get("narrators") or []
    except (OSError, ValueError, AttributeError):
        return False   # no metadata.json, or one we can't read: a real narrator until shown otherwise
    return bool(narrators) and all(str(n).startswith(AI_PREFIX) for n in narrators)


def _walk(lib: Path):
    """os.walk that fails loudly: a library that is offline or unreadable must never read as "no copy here"."""
    if not Path(lib).is_dir():
        raise SetupError(f"library folder offline: {lib}")

    def fail(e):
        lib_ = Path(lib).resolve()
        if isinstance(e, PermissionError) and lib_.parent == lib_ and Path(e.filename or lib_).parent == lib_:
            return   # Windows' own folders at a drive root (System Volume Information, Recovery): never a book
        raise SetupError(f"library folder unreadable: {e}")
    return os.walk(lib, onerror=fail)


def existing_copies(libraries: Path | list[Path], title: str) -> list[tuple[Path, bool]]:
    """Folders in the library folders (any author, any depth) holding audio for this title, each with whether we
    made it. SetupError if any library folder can't be read."""
    key, out = _title_key(title), []
    for d, subdirs, _ in (w for lib in ([libraries] if isinstance(libraries, (str, os.PathLike)) else libraries)
                          for w in _walk(lib)):
        if _title_key(Path(d).name) == key and _has_audio(Path(d)):
            out.append((Path(d), _is_ai(Path(d))))
            subdirs.clear()   # "Disc 1" folders belong to this recording
    return out


def _has_audio(folder: Path) -> bool:
    return any(p.suffix.lower() in AUDIO for p in folder.rglob("*") if p.is_file())


def check_setup(library: Path | list[Path], models: Path, work: Path) -> None:
    """library: the folder new books go into, or every library folder with that one first."""
    libraries = [Path(l) for l in ([library] if isinstance(library, (str, os.PathLike)) else library)]
    library = libraries[0]
    for l in libraries:
        if not l.is_dir():
            raise SetupError(f"library folder missing: {l}")
    try:
        with tempfile.TemporaryFile(dir=library):
            pass
    except OSError as e:
        raise SetupError(f"library not writable: {library} ({e})") from e
    try:
        subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError) as e:
        raise SetupError(f"ffmpeg not found or broken: {e}") from e
    try:
        ensure_model(models)
    except Exception as e:   # download or unpack failed
        raise SetupError(f"voice model missing and could not be downloaded: {e}") from e
    for d in (work, library):
        if shutil.disk_usage(d).free < MIN_FREE:
            raise SetupError(f"under {MIN_FREE // 2**30} GB free on {d}")


def _alive(pid: int, since: float) -> bool:
    """Is the process that wrote a lock at `since` still running? A PID reused after a reboot started later."""
    if sys.platform == "win32":
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(ctypes.c_ulonglong)] * 4
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code, times = ctypes.c_ulong(), [ctypes.c_ulonglong() for _ in range(4)]
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.GetProcessTimes(h, *[ctypes.byref(t) for t in times])
        k.CloseHandle(h)
        started = times[0].value / 1e7 - 11644473600   # FILETIME (100 ns since 1601) to Unix time
        return code.value == 259 and started <= since + 2   # STILL_ACTIVE, and older than its lock
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _take_lock(lock: Path) -> bool:
    """One queue at a time. A lock whose process is gone (a kill, a reboot) is stale and taken over."""
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                pid, since = int(lock.read_text().strip() or 0), lock.stat().st_mtime
            except (OSError, ValueError):
                pid, since = 0, 0.0
            if pid and _alive(pid, since):
                return False
            lock.unlink(missing_ok=True)
            continue
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    return False


def _running_pid(root: Path) -> int:
    """The live queue run's process id, or 0."""
    lock = Path(root) / "queue.lock"
    try:
        pid, since = int(lock.read_text().strip() or 0), lock.stat().st_mtime
    except (OSError, ValueError):
        return 0
    return pid if pid and _alive(pid, since) else 0


def set_paused(root: Path, on: bool) -> None:
    """The status page's Pause/Resume. Paused: no new run starts, and a running one is suspended where it is,
    helpers (stalign's node, ffmpeg) included."""
    root = Path(root)
    if (root / PAUSED).exists() == on:
        return   # a second Pause would need a second Resume: Windows counts suspensions
    if on:
        (root / PAUSED).write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    else:
        (root / PAUSED).unlink(missing_ok=True)
    if pid := _running_pid(root):
        power.freeze_tree(pid, on)


def _append(root: Path, event: str, name: str = "", detail: str = "") -> None:
    with open(Path(root) / "queue.log", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now().isoformat(timespec='seconds')}  {event}  {name}  {detail}".rstrip() + "\n")


def run_now() -> bool:
    """Start the scheduled queue task now instead of at the next 15-minute mark (ignored if a run is going)."""
    return subprocess.run(["schtasks", "/Run", "/TN", TASK], capture_output=True).returncode == 0


def skip_current(root: Path, name: str) -> bool:
    """Stop the running book (the whole process tree) and move it to skipped. Its work folder stays, so a Retry
    carries on from the narration already done. Only if `name` is still the one running: the page can be stale."""
    import psutil
    root = Path(root)
    cur, pid = current(root), _running_pid(root)
    if not cur or not pid or cur[0] != name:
        return False
    procs = []
    for p in power.tree(pid):
        try:
            procs.append(psutil.Process(p))
            procs[-1].kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=15)
    (root / "queue.lock").unlink(missing_ok=True)
    power.keep_awake(False)
    src = root / "inbox" / cur[0]
    if src.is_file():
        _move(src, root / "skipped", "you skipped it on the status page; Retry puts it back in the inbox and carries "
                                     "on from the narration already done\n")
    _append(root, "skipped", cur[0], "you skipped it")
    return True


def retry(root: Path, folder: str, name: str) -> bool:
    """A skipped or failed book back into the inbox. Only a file listed in that folder, by its exact name."""
    root = Path(root)
    if folder not in ("skipped", "failed") or not (root / folder).is_dir():
        return False
    src = next((p for p in (root / folder).iterdir() if p.name == name and p.suffix.lower() in BOOKS), None)
    if src is None or (root / "inbox" / name).exists():
        return False
    (root / "inbox").mkdir(exist_ok=True)
    shutil.move(src, root / "inbox" / name)
    (root / folder / f"{name}.txt").unlink(missing_ok=True)
    _append(root, "retry", name, f"from {folder}")
    return True


def move_up(root: Path, name: str) -> bool:
    names = [p.name for p in waiting(root)]
    if name not in names:
        return False
    i = names.index(name)
    if i:
        names[i - 1], names[i] = names[i], names[i - 1]
    (Path(root) / ORDER).write_text("\n".join(names) + "\n", encoding="utf-8")
    return True


def collect(root: Path, watch: list, now: float, settle: float) -> list[str]:
    """Books saved in the drop folders, moved into the inbox. A name already in the inbox waits where it is.
    The queue and the status server both call this; collect.lock keeps them taking turns."""
    lock = Path(root) / "collect.lock"
    if not _take_lock(lock):
        return []
    try:
        return _collect(Path(root), watch, now, settle)
    finally:
        lock.unlink(missing_ok=True)


def _collect(root: Path, watch: list, now: float, settle: float) -> list[str]:
    inbox, moved = root / "inbox", []
    for part in inbox.glob("*.part") if inbox.exists() else []:   # a crash between the copy and the rename
        book = inbox / part.stem
        if not book.exists() and not any((Path(f) / part.stem).exists() for f in watch):
            os.replace(part, book)   # the source is gone, so the copy finished: shutil.move deletes it last
            moved.append(book.name)
    for folder in map(Path, watch):
        try:
            found = sorted(folder.iterdir()) if folder.is_dir() else []
        except OSError:
            continue   # an unplugged drive or a lost share: its books wait there
        for p in found:
            if p.is_file() and p.suffix.lower() in BOOKS and not (inbox / p.name).exists() and _settled(p, now, settle):
                part = inbox / (p.name + ".part")   # across drives a move is a copy: never a half-written book
                try:
                    part.unlink(missing_ok=True)   # left by a crash mid-copy
                    shutil.move(p, part)
                    os.replace(part, inbox / p.name)
                    moved.append(p.name)
                except OSError:
                    pass   # still open somewhere; the next run tries again
    return moved


def _voice_post(root: Path, path: str, form: dict | None = None) -> bool:
    """/voice/<work folder>/<approve|next|george|link>. The folder must be one that exists, named exactly."""
    parts = path.split("/")
    if len(parts) != 4 or parts[:2] != ["", "voice"] or parts[3] not in ("approve", "next", "george", "link"):
        return False
    work = root / "work"
    names = {p.name for p in work.iterdir() if p.is_dir()} if work.exists() else set()
    if parts[2] not in names:   # never a path built from the request: only a listed folder name
        return False
    wd = work / parts[2]
    try:
        if parts[3] == "link":
            voice.use_link(wd, (form or {}).get("url", [""])[0])
        elif parts[3] == "next":
            voice.next_candidate(wd)
        else:
            voice.choose(wd, parts[3])
    except (ValueError, TypeError, KeyError):
        return False
    return True


def make_server(root: Path, port: int):
    """status.html on http://127.0.0.1:<port>/ (this PC only), with Pause/Resume and the voice buttons."""
    import functools
    from urllib.parse import parse_qs, urlsplit
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    root = Path(root)

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):   # pythonw has no stderr; the default logger would kill every request
            pass

        def _local(self) -> bool:
            """This PC's own page only: a Host for a rebound DNS name, or a POST from any other site, is refused."""
            here = {f"127.0.0.1:{self.server.server_address[1]}", f"localhost:{self.server.server_address[1]}"}
            origin = self.headers.get("Origin")
            if self.headers.get("Host") in here and (origin is None or urlsplit(origin).netloc in here):
                return True
            self.send_error(403)
            return False

        def _html(self, text: str, status: int = 200) -> None:
            body = text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_HEAD(self):
            if self._local():
                super().do_HEAD()

        def list_directory(self, path):   # never a listing of the queue folder
            self.send_error(404)

        def do_GET(self):
            if not self._local():
                return
            url = urlsplit(self.path)
            s = settings.load(root)
            pages = {"/history": lambda: history_page(root), "/help": help_page,
                     "/settings": lambda: settings_page(s, saved="saved" in parse_qs(url.query)),
                     "/scanner": lambda: scanner_page(root, scanner.scan(s["libraries"], root))}
            if url.path in pages:
                return self._html(pages[url.path]())
            if self.path == "/":
                self.path = "/status.html"
            super().do_GET()

        def do_POST(self):
            if not self._local():
                return
            url, s = urlsplit(self.path), settings.load(root)
            length = int(self.headers.get("Content-Length") or 0)
            if url.path == "/upload":
                code, msg = scanner.upload(root, s["libraries"], (parse_qs(url.query).get("id") or [""])[0],
                                           self.rfile, length)
                if code == 204:
                    self.send_response(204)
                    self.end_headers()
                else:
                    self.send_error(code, msg)
                return
            form = parse_qs(self.rfile.read(min(length, 65536)).decode("utf-8", "replace"))
            field = lambda k: (form.get(k) or [""])[0]
            back, ok = "/", True
            if url.path in ("/pause", "/resume"):
                set_paused(root, url.path == "/pause")
            elif url.path == "/run":
                ok = run_now()
            elif url.path == "/skip":
                ok = skip_current(root, field("name"))
            elif url.path == "/retry":
                ok = retry(root, field("from"), field("name"))
            elif url.path == "/up":
                ok = move_up(root, field("name"))
            elif url.path == "/speed" and field("speed") in ("auto", "full", "gentle"):
                power.set_speed(field("speed"), datetime.now(), tuple(s["night"]))
            elif url.path == "/settings":
                new, errors = settings.parse(form, root)
                if errors:
                    return self._html(settings_page(new, errors))
                settings.save(root, new)
                back = "/settings?saved=1"
            elif url.path in ("/align", "/align-all"):
                scanner.queue_align(root, s["libraries"], None if url.path == "/align-all" else [field("id")])
                back = "/scanner"
            else:
                ok = _voice_post(root, url.path, form)
            if not ok:
                self.send_error(404)
                return
            write_status(root, power.mode(datetime.now(), tuple(s["night"])))
            self.send_response(303)
            self.send_header("Location", back)
            self.end_headers()

    class Server(ThreadingHTTPServer):
        """Windows SO_REUSEADDR lets a second server bind the same port and take its requests: claim it alone."""
        allow_reuse_address = sys.platform != "win32"

        def server_bind(self):
            if sys.platform == "win32":
                import socket
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    power.OVERRIDE = root / "speed.json"
    write_status(root, power.mode(datetime.now(), tuple(settings.load(root)["night"])))
    return Server(("127.0.0.1", port), functools.partial(Handler, directory=str(root)))


def serve(root: Path, port: int, libraries: list | None = None) -> None:
    """libraries: from the command line; None means the Settings page's, re-read every lookup round."""
    import threading
    threading.Thread(target=_lookup_loop, args=(Path(root), libraries), daemon=True).start()
    make_server(root, port).serve_forever()


LOOKUP_LOCK = "lookup.lock"


def lookup_voices(root: Path, library: Path | list[Path], settle: float = 120.0,
                  clock=datetime.now) -> list[tuple[str, str, str]]:
    """A voice lookup for every new book in the inbox, so samples are ready to approve while another book renders.
    The queue runs this before it renders and the status server every few minutes; lookup.lock keeps them taking
    turns. Returns ("waiting", file, why) for each book that now waits on the owner."""
    root, lock, out = Path(root), Path(root) / LOOKUP_LOCK, []
    if not _take_lock(lock):
        return out
    try:
        known = {v.get("file") for p in (root / "work").glob("*/voice.json") if (v := voice.load(p.parent))}
        inbox = root / "inbox"
        for src in sorted((p for p in inbox.iterdir() if p.is_file() and p.suffix.lower() in BOOKS
                           and p.name not in known), key=_born) if inbox.exists() else []:
            if not _settled(src, clock().timestamp(), settle):
                continue
            try:
                bk = load_book(src)
            except Exception:
                continue   # the queue fails it, with the reason
            try:
                if any(not ai for _, ai in existing_copies(library, bk.meta.title)):
                    continue   # a real narrator's copy: the queue skips it, no voice needed
            except SetupError:
                continue   # a library is offline: no lookup until we can tell
            wd = cli.work_dir(root / "work", src, bk.meta.title)
            v, changed = voice.ensure(wd, bk.meta.authors[0] if bk.meta.authors else None, src.name)
            if changed and v["state"] in ("pending", "none"):
                out.append(("waiting", src.name, v["error"] if v["state"] == "none"
                            else "voice needs approval on the status page"))
    finally:
        lock.unlink(missing_ok=True)
    return out


def _lookup_loop(root: Path, libraries: list | None, every: float = 300.0) -> None:
    import time
    while True:
        try:
            s = settings.load(root)
            for name in collect(root, s["watch"], datetime.now().timestamp(), 120.0):
                _append(root, "collected", name, "from a drop folder")
            if new := lookup_voices(root, libraries or s["libraries"]):
                for e, name, why in new:
                    _append(root, e, name, why)
                write_status(root, power.mode(datetime.now(), tuple(s["night"])))
                send_email(*_summary(new), to=s["email"])
        except Exception:
            pass   # a lookup never takes the status page down; the next round tries again
        time.sleep(every)


def _tries(log: Path, name: str) -> int:
    """Pickups of this file since its last outcome: each one beyond the running one is a run that died mid-book."""
    n = 0
    for _, event, file, _ in _events(log):
        if file == name:
            n = 0 if event in OUTCOMES else n + (event == "picked up")
    return n


def _settled(p: Path, now: float, settle: float) -> bool:
    """Not still being copied: unchanged for `settle` seconds and openable for an exclusive read."""
    try:
        if now - max(p.stat().st_mtime, _born(p)) <= settle:   # a copy keeps the source's old mtime
            return False
        with open(p, "rb") as f:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return True
    except OSError:
        return False


def send_email(subject: str, text: str, to: str = EMAIL_TO) -> None:
    """One email through Resend's HTTP API; the key comes from the RESEND_API_KEY user environment variable.
    No address (E2A_EMAIL_TO or Settings) means no email."""
    if not to:
        return
    import urllib.request
    key = os.environ.get("RESEND_API_KEY")
    if not key:
        raise OSError("RESEND_API_KEY is not set")
    body = json.dumps({"from": EMAIL_FROM, "to": [to], "subject": subject, "text": text}).encode("utf-8")
    req = urllib.request.Request("https://api.resend.com/emails", data=body, method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "e2a-queue"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def _summary(results: list[tuple[str, str, str]]) -> tuple[str, str]:
    counts = {e: sum(r[0] == e for r in results) for e in OUTCOMES}
    subject = "e2a: " + ", ".join(f"{n} {e}" for e, n in counts.items() if n)
    lines = [f"{e.upper()}  {name}\n    {detail}" for e, name, detail in results]
    return subject, "\n\n".join(lines) + "\n\nDetails: queue.log, and the notes in skipped\\ and failed\\.\n"


def _move(src: Path, folder: Path, note: str | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / src.name
    dest.unlink(missing_ok=True)
    shutil.move(src, dest)
    if note is not None:
        (folder / f"{src.name}.txt").write_text(note, encoding="utf-8")


class _Tap(io.TextIOBase):
    """Keeps everything written, and logs each "Chapter n/N" progress line as it happens."""
    def __init__(self, on_chapter):
        self.buf, self.on_chapter, self._line = io.StringIO(), on_chapter, ""

    def write(self, s):
        self.buf.write(s)
        self._line += s
        *done, self._line = self._line.split("\n")
        for line in done:
            if re.match(r"Chapter \d+/\d+", line):
                self.on_chapter(line)
        return len(s)


def run_queue(root: Path, library: Path | None, models: Path, clock=datetime.now, night=None,
              settle: float = 120.0) -> int:
    """library and night: from the command line; None means the Settings page's. Every library folder is checked
    for a real narrator; new books go into `library` (or the first one)."""
    s = settings.load(root)
    root, models = Path(root), Path(models)
    library = Path(library or s["libraries"][0])
    libs = [library] + [Path(l) for l in s["libraries"] if Path(l) != library]
    night = tuple(night or s["night"])
    power.OVERRIDE = root / "speed.json"
    power.THREADS.update(s["threads"])
    d = {n: root / n for n in FOLDERS}
    for p in d.values():
        p.mkdir(parents=True, exist_ok=True)

    results: list[tuple[str, str, str]] = []

    def log(event: str, name: str = "", detail: str = "") -> None:
        with open(root / "queue.log", "a", encoding="utf-8") as f:
            f.write(f"{clock().isoformat(timespec='seconds')}  {event}  {name}  {detail}".rstrip() + "\n")
        if event in OUTCOMES:
            results.append((event, name, detail))
        status()

    def status() -> None:
        try:
            write_status(root, power.mode(clock(), night))
        except OSError:
            pass   # the page is a convenience; never let it stop a book

    def email(subject: str, text: str) -> None:
        try:
            send_email(subject, text, to=s["email"])
        except Exception as e:   # a notification never stops the queue
            log("email failed", "", repr(e))

    lock = root / "queue.lock"
    for name in collect(root, s["watch"], clock().timestamp(), settle):
        log("collected", name, "from a drop folder")
    if (root / PAUSED).exists():
        return 0
    for w in lookup_voices(root, libs, settle, clock):   # first: a book rendering for hours mustn't hold them up
        log(*w)
    if not _take_lock(lock):
        if results:
            email(*_summary(results))
        return 0
    status()
    seen: set[str] = set()
    alert = root / "setup-alert.txt"   # the setup problem last emailed, so a broken PC mails once, not every 15 min
    try:
        while True:   # re-listed after every book, so files dropped mid-run are picked up
            for name in collect(root, s["watch"], clock().timestamp(), settle):   # books saved mid-run
                log("collected", name, "from a drop folder")
            if job := scanner.next_job(root):   # minutes each, so they never wait behind a days-long render
                scanner.run_job(root, job, log, night)
                continue
            books = [p for p in waiting(root) if p.name not in seen]
            src = next((p for p in books if _settled(p, clock().timestamp(), settle)), None)
            if src is None:
                return 0
            seen.add(src.name)
            try:
                check_setup(libs, models, d["work"])
            except SetupError as e:
                log("setup problem", src.name, str(e))
                if not alert.exists() or alert.read_text(encoding="utf-8") != str(e):
                    alert.write_text(str(e), encoding="utf-8")
                    email("e2a: setup problem", f"{e}\n\n{src.name} stays in the inbox; the next run tries again.\n")
                return 0
            alert.unlink(missing_ok=True)
            if (n := _tries(root / "queue.log", src.name)) >= MAX_TRIES:
                why = (f"the queue died {n} times on this book without an error (killed or crashed mid-render); "
                       f"the last chapter in queue.log is where it stopped")
                log("failed", src.name, why)
                _move(src, d["failed"], why + "\n")
                continue
            try:
                if not _one_book(src, d, library, models, clock, night, log, libs):
                    return 0
            except Exception as e:   # last resort: log it, and never retry this file forever
                log("crashed", src.name, repr(e))
                if src.exists():
                    _move(src, d["failed"], f"queue crashed on this book:\n{traceback.format_exc()}")
    finally:
        lock.unlink(missing_ok=True)
        status()
        if results:
            email(*_summary(results))


def _one_book(src: Path, d: dict, library: Path, models: Path, clock, night, log, libs=None) -> bool:
    """Convert one inbox file. False means a setup problem: stop, leave the file, retry on the next run."""
    try:
        bk = load_book(src)
    except Exception as e:   # BookError, or anything else a malformed file trips in the readers
        _fail(src, d, log, e, None)
        return True
    try:
        copies = existing_copies(libs or [library], bk.meta.title)
    except SetupError as e:   # stop and leave it in the inbox: never "no copy" because a drive is offline
        log("setup problem", src.name, str(e))
        return False
    human = [p for p, ai in copies if not ai]
    if human:
        log("skipped", src.name, f"real narrator at {human[0]}")
        _move(src, d["skipped"], "Audiobookshelf already has this book read by a real narrator:\n"
                                 + "".join(f"  {p}\n" for p in human)
                                 + "Nothing was rendered, and that recording was not touched.\n")
        return True
    target = book_dir(library, bk.meta)
    if target.exists() and _has_audio(target) and not _is_ai(target):   # the hard rule, whatever the name match says
        log("skipped", src.name, f"real narrator at {target}")
        _move(src, d["skipped"], f"Audiobookshelf already has audio this tool didn't make at:\n  {target}\n")
        return True
    elsewhere = [p for p, _ in copies if p != target]
    wd = cli.work_dir(d["work"], src, bk.meta.title)
    if voice.load(wd) is None and (d["work"].parent / LOOKUP_LOCK).exists():
        return True   # the status server is looking it up right now; the next run takes it from there
    v, changed = voice.ensure(wd, bk.meta.authors[0] if bk.meta.authors else None, src.name)
    if v["state"] in ("pending", "none"):   # stays in the inbox until the owner picks a voice on the status page
        if changed:
            log("waiting", src.name, v["error"] if v["state"] == "none" else "voice needs approval on the status page")
        return True
    log("picked up", src.name)
    tap = _Tap(lambda line: log("chapter", src.name, line))
    power.keep_awake(True)
    try:
        with contextlib.redirect_stdout(tap), contextlib.redirect_stderr(tap):
            if cli.prepare(src, wd, models, clock=clock, night=night) != 0:
                raise BookError("prepare failed")
            if elsewhere:
                with open(wd / "report.txt", "a", encoding="utf-8") as f:
                    f.write("".join(f"An older AI copy is also in the library (delete the duplicate in "
                                    f"Audiobookshelf): {p}\n" for p in elsewhere))
            log("prepared", src.name, str(wd))
            if cli.render(src, wd, models, library, True, clock=clock, night=night) != 0:
                raise BookError("render failed")
    except OSError as e:
        if e.errno == errno.ENOSPC:
            log("setup problem", src.name, f"disk full: {e}")
            return False
        _fail(src, d, log, e, tap)
        return True
    except Exception as e:   # one bad book never blocks the rest
        _fail(src, d, log, e, tap)
        return True
    finally:
        power.keep_awake(False)
    _move(src, d["done"])
    ra = next((l for l in tap.buf.getvalue().splitlines() if l.startswith("read-along:")), None)
    log("installed", src.name, f"{target} ({ra})" if ra else str(target))
    return True


def _fail(src: Path, d: dict, log, e: Exception, tap: _Tap | None) -> None:
    log("failed", src.name, str(e))
    tail = ((tap.buf.getvalue().splitlines() if tap else []) + traceback.format_exc().splitlines())[-40:]
    _move(src, d["failed"], f"{e}\n\n" + "\n".join(tail) + "\n")
