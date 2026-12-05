import re
import subprocess
import zipfile
from pathlib import Path

import pytest

from e2a import align as al
from e2a.align import AlignError, align, epub_duration, parse_clock

FIXTURE = Path(r"D:\Books\stalign-fixture")

OPF = ('<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata>'
       '<meta property="media:duration" refines="#c1">0:14:20.500</meta>'
       '<meta property="media:duration">{total}</meta></metadata></package>')


def write_narrated(path, total="00:23:56.44", pars=(3, 2)):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("OPS/package.opf", OPF.format(total=total))
        for i, n in enumerate(pars, 1):
            z.writestr(f"OPS/MediaOverlays/c{i}.smil", "<smil>" + "<par><text/><audio/></par>" * n + "</smil>")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """A fake stalign that writes a narrated EPUB; ffprobe reports 1436.44 s."""
    calls = []

    def fake_run(args, **k):
        calls.append((args, k))
        out = Path(args[args.index("--output") + 1])
        write_narrated(out)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(al, "run", fake_run)
    monkeypatch.setattr(al, "_duration", lambda p: 1436.44)
    monkeypatch.setattr(al.shutil, "which", lambda n: "C:/node/npx.cmd")
    src = tmp_path / "src"
    src.mkdir()
    (src / "Book.tmp.m4b").write_bytes(b"audio")
    (src / "book.epub").write_bytes(b"PK plain")
    return calls, src / "Book.tmp.m4b", src / "book.epub", tmp_path / "out.epub", tmp_path / "w"


def test_parse_clock():
    assert parse_clock("00:23:56.44") == pytest.approx(1436.44)
    assert parse_clock("0:23:23.500") == pytest.approx(1403.5)
    assert parse_clock("23:56.44") == pytest.approx(1436.44)
    assert parse_clock("1436.44s") == pytest.approx(1436.44)


def test_epub_duration_ignores_refined(tmp_path):
    write_narrated(tmp_path / "n.epub", total="0:23:23.500")
    assert epub_duration(tmp_path / "n.epub") == pytest.approx(1403.5)


def test_align_success(setup):
    calls, audio, epub, out, work = setup
    assert align(audio, epub, out, work) == "2 chapters, 5 sentences"
    assert out.exists()
    args = calls[0][0]
    for flag in ("--ctc", "quartznet15x5", "cpu", "sentence", "@storyteller-platform/align@0.2.16"):
        assert flag in args


def test_align_rejects_timeline_drift(setup, monkeypatch):
    calls, audio, epub, out, work = setup
    monkeypatch.setattr(al, "_duration", lambda p: 1437.5)
    with pytest.raises(AlignError, match="timeline off"):
        align(audio, epub, out, work)
    assert not out.exists()


def test_align_non_english(setup):
    calls, audio, epub, out, work = setup
    with pytest.raises(AlignError, match="not English"):
        align(audio, epub, out, work, "fr")
    assert calls == []
    align(audio, epub, out, work, "en-GB")
    align(audio, epub, out, work, None)
    assert len(calls) == 2


def test_align_no_npx(setup, monkeypatch):
    calls, audio, epub, out, work = setup
    monkeypatch.setattr(al.shutil, "which", lambda n: None)
    with pytest.raises(AlignError, match="npx not found"):
        align(audio, epub, out, work)


def test_align_exit_code(setup, monkeypatch):
    calls, audio, epub, out, work = setup
    monkeypatch.setattr(al, "run", lambda args, **k: subprocess.CompletedProcess(args, 3))
    with pytest.raises(AlignError, match="stalign exit 3"):
        align(audio, epub, out, work)


def test_align_no_output(setup, monkeypatch):
    calls, audio, epub, out, work = setup
    monkeypatch.setattr(al, "run", lambda args, **k: subprocess.CompletedProcess(args, 0))
    with pytest.raises(AlignError, match="no output"):
        align(audio, epub, out, work)


def test_align_timeout(setup, monkeypatch):
    calls, audio, epub, out, work = setup

    def hang(args, **k):
        raise subprocess.TimeoutExpired(args, k["timeout"])
    monkeypatch.setattr(al, "run", hang)
    with pytest.raises(AlignError, match="timed out"):
        align(audio, epub, out, work)


def test_align_args_are_plain(tmp_path, setup):   # Review Focus 2: npx.cmd goes through cmd.exe
    calls, _, _, out, work = setup
    odd = tmp_path / "Tom & Jerry's — Book"
    odd.mkdir()
    (odd / "Tom & Jerry's.m4b").write_bytes(b"audio")
    (odd / "Tom & Jerry's.epub").write_bytes(b"PK")
    align(odd / "Tom & Jerry's.m4b", odd / "Tom & Jerry's.epub", out, work)
    args, k = calls[0]
    paths = [a for a in args if str(work) in a]
    assert len(paths) == 4
    for a in paths:
        assert a.startswith(str(work / "align"))
        assert re.fullmatch(r"[A-Za-z0-9_:\\/.-]*", a[len(str(work)):])


def test_align_wipes_old_cache(setup):   # Review Focus 5
    calls, audio, epub, out, work = setup
    stale = work / "align" / "cache" / "stale.bin"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    align(audio, epub, out, work)
    assert not stale.exists()


@pytest.mark.stalign
def test_align_real_moby(tmp_path):
    if not (FIXTURE / "audio.m4a").exists():
        pytest.skip("stalign fixture missing")
    out = tmp_path / "moby.epub"
    summary = align(FIXTURE / "audio.m4a", FIXTURE / "moby-dick.epub", out, tmp_path / "w")
    assert summary.startswith("2 chapters")
    assert int(re.search(r"(\d+) sentences", summary).group(1)) >= 150
    assert zipfile.ZipFile(out).testzip() is None


def test_align_relative_work_gives_absolute_args(setup, tmp_path, monkeypatch):   # final review I1: stalign runs in cwd=align/
    calls, audio, epub, out, _ = setup
    monkeypatch.chdir(tmp_path)
    align(audio, epub, out, Path("w"))
    args, k = calls[0]
    for flag in ("--audiobook", "--epub", "--emissions", "--output"):
        assert Path(args[args.index(flag) + 1]).is_absolute()


class FakeProc:
    pid = 4242

    def __init__(self, *a, **k):
        self.kw, self.waits = k, 0

    def wait(self, timeout=None):
        self.waits += 1
        if timeout is not None:
            raise subprocess.TimeoutExpired("npx", timeout)
        return 1


def test_run_kills_the_whole_tree_on_timeout(monkeypatch):   # final review I2: npx.cmd -> node -> node
    killed = []
    monkeypatch.setattr(al, "Popen", FakeProc)
    monkeypatch.setattr(al, "_kill_tree", killed.append)
    with pytest.raises(subprocess.TimeoutExpired):
        al.run(["npx"], timeout=1)
    assert killed == [4242]


def test_run_gives_no_stdin(monkeypatch):
    procs = []

    class Ok(FakeProc):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            procs.append(self)

        def wait(self, timeout=None):
            return 0
    monkeypatch.setattr(al, "Popen", Ok)
    assert al.run(["npx"], timeout=1).returncode == 0
    assert procs[0].kw["stdin"] == subprocess.DEVNULL


def test_align_cant_clear_old_dir(setup, monkeypatch):   # final review I2: never quietly reuse a locked old cache
    calls, audio, epub, out, work = setup
    (work / "align").mkdir(parents=True)

    def locked(p, **k):
        raise PermissionError("in use")
    monkeypatch.setattr(al.shutil, "rmtree", locked)
    with pytest.raises(AlignError, match="can't clear"):
        align(audio, epub, out, work)
    assert calls == []


def test_align_takes_a_multi_file_book_in_order(setup, monkeypatch):   # human recordings are often one mp3 per track
    calls, audio, epub, out, work = setup
    parts = []
    for n in ("01 Intro.mp3", "02 Part.mp3"):
        (audio.parent / n).write_bytes(b"mp3")
        parts.append(audio.parent / n)
    monkeypatch.setattr(al, "_duration", lambda p: 718.22)
    seen = []
    real = al.run
    monkeypatch.setattr(al, "run", lambda args, **k: seen.append(sorted(
        p.name for p in Path(args[args.index("--audiobook") + 1]).iterdir())) or real(args, **k))
    assert align(parts, epub, out, work) == "2 chapters, 5 sentences"   # 2 x 718.22 = the narrated 1436.44 s
    assert seen == [["book0000.mp3", "book0001.mp3"]]


@pytest.mark.stalign
def test_align_real_two_file_book(tmp_path):   # human recordings: one book, several files, one timeline
    if not (FIXTURE / "audio.m4a").exists():
        pytest.skip("stalign fixture missing")
    half = al._duration(FIXTURE / "audio.m4a") / 2
    parts = [tmp_path / "01.m4a", tmp_path / "02.m4a"]
    for p, cut in zip(parts, (["-t", f"{half}"], ["-ss", f"{half}"])):
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(FIXTURE / "audio.m4a"), *cut, "-c", "copy", str(p)], check=True)
    summary = align(parts, FIXTURE / "moby-dick.epub", tmp_path / "moby.epub", tmp_path / "w")
    assert summary.startswith("2 chapters")
    assert int(re.search(r"(\d+) sentences", summary).group(1)) >= 150


def clock(monkeypatch, ticks):
    it = iter(ticks)
    monkeypatch.setattr(al.time, "monotonic", lambda: next(it))


def test_run_times_out_on_the_clock(monkeypatch):
    killed = []
    monkeypatch.setattr(al, "Popen", FakeProc)
    monkeypatch.setattr(al, "_kill_tree", killed.append)
    clock(monkeypatch, [0, 5, 10, 15])
    with pytest.raises(subprocess.TimeoutExpired):
        al.run(["npx"], timeout=12)
    assert killed == [4242]


def test_time_spent_paused_does_not_count(monkeypatch):   # final review I4: Pause suspends node and Python too
    procs = []
    monkeypatch.setattr(al, "Popen", lambda *a, **k: procs.append(FakeProc()) or procs[-1])
    monkeypatch.setattr(al, "_kill_tree", lambda pid: None)
    clock(monkeypatch, [0, 5, 6 * 3600, 6 * 3600 + 5, 6 * 3600 + 10, 6 * 3600 + 30])
    with pytest.raises(subprocess.TimeoutExpired):
        al.run(["npx"], timeout=12)
    assert procs[0].waits == 4   # 3 slices (the 6 h gap is forgiven), then the wait after the kill
