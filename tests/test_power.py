import sys
from datetime import datetime

import pytest

from e2a.power import NIGHT, THREADS, mode


def at(h, m=0):
    return datetime(2026, 10, 20, h, m)


def test_mode_wraps_midnight():
    assert [mode(at(h, m)) for h, m in [(23, 0), (4, 59), (22, 0), (5, 0), (21, 59), (12, 0)]] == \
        ["night", "night", "night", "day", "day", "day"]
    assert [mode(at(h), night=(1, 3)) for h in (0, 1, 2, 3)] == ["day", "night", "night", "day"]
    assert NIGHT == (22, 5) and THREADS == {"night": 8, "day": 2}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows priority classes")
def test_set_priority_really_changes_the_process_class():
    import ctypes
    from e2a.power import BELOW_NORMAL_PRIORITY_CLASS, NORMAL_PRIORITY_CLASS, set_priority
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.GetPriorityClass.argtypes = [ctypes.c_void_p]
    try:
        set_priority("day")
        assert k.GetPriorityClass(k.GetCurrentProcess()) == BELOW_NORMAL_PRIORITY_CLASS
    finally:
        set_priority("night")
    assert k.GetPriorityClass(k.GetCurrentProcess()) == NORMAL_PRIORITY_CLASS


def test_full_speed_lasts_until_the_next_switch(tmp_path, monkeypatch):
    from e2a import power
    monkeypatch.setattr(power, "OVERRIDE", tmp_path / "speed.json")
    power.set_speed("full", at(9))
    assert [mode(at(h)) for h in (9, 21)] == ["night", "night"]
    assert power.speed(at(9)) == ("full", datetime(2026, 10, 20, 22, 0))
    assert mode(at(23)) == "night" and power.speed(at(23)) == ("auto", None)
    assert mode(datetime(2026, 10, 21, 9)) == "day"   # never comes back the next morning


def test_gentle_holds_the_night_and_auto_clears(tmp_path, monkeypatch):
    from e2a import power
    monkeypatch.setattr(power, "OVERRIDE", tmp_path / "speed.json")
    power.set_speed("gentle", at(23))
    assert mode(at(23)) == "day" and mode(datetime(2026, 10, 21, 4)) == "day"
    assert mode(datetime(2026, 10, 21, 6)) == "day" and power.speed(datetime(2026, 10, 21, 6))[0] == "auto"
    power.set_speed("gentle", at(23))
    power.set_speed("auto", at(23))
    assert mode(at(23)) == "night" and not (tmp_path / "speed.json").exists()


def test_next_switch():
    from e2a.power import next_switch
    assert next_switch(at(9, 30)) == at(22) and next_switch(at(22)) == datetime(2026, 10, 21, 5)
    assert next_switch(at(23), night=(1, 3)) == datetime(2026, 10, 21, 1)


def test_freeze_tree_suspends_children_too(monkeypatch):
    from e2a import power
    seen = []
    monkeypatch.setattr(power, "freeze", lambda pid, on: seen.append((pid, on)))
    monkeypatch.setattr(power, "tree", lambda pid: [pid, 11, 12])
    power.freeze_tree(10, True)
    power.freeze_tree(10, False)
    assert seen == [(10, True), (11, True), (12, True), (12, False), (11, False), (10, False)]


def test_tree_lists_a_real_child():
    import subprocess
    from e2a.power import tree
    import os
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert tree(os.getpid())[0] == os.getpid() and p.pid in tree(os.getpid())
    finally:
        p.kill()
        p.wait()
