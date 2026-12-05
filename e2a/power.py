"""Night and day: full speed overnight, gentle while the owner is using the PC."""
import ctypes
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

NIGHT = (22, 5)                      # 22:00-05:00 local
OVERRIDE: Path | None = None         # speed.json in the queue folder: the status page's Full speed / Gentle switch
SPEEDS = {"full": "night", "gentle": "day"}
THREADS = {"night": 8, "day": 2}
NORMAL_PRIORITY_CLASS, BELOW_NORMAL_PRIORITY_CLASS = 0x20, 0x4000
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def _auto(now: datetime, night) -> str:
    start, end = night
    inside = start <= now.hour < end if start < end else (now.hour >= start or now.hour < end)
    return "night" if inside else "day"


def speed(now: datetime) -> tuple[str, datetime | None]:
    """("full" | "gentle", until) while an override is on, else ("auto", None)."""
    try:
        o = json.loads(OVERRIDE.read_text(encoding="utf-8"))
        until = datetime.fromisoformat(o["until"])
        if o["speed"] in SPEEDS and now < until:
            return o["speed"], until
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        pass
    return "auto", None


def mode(now: datetime, night=NIGHT) -> str:
    s, _ = speed(now)
    return SPEEDS[s] if s in SPEEDS else _auto(now, night)


def next_switch(now: datetime, night=NIGHT) -> datetime:
    """The next hour the schedule flips between day and night."""
    hour = now.replace(minute=0, second=0, microsecond=0)
    return next(t for i in range(1, 25) if (t := hour + timedelta(hours=i)).hour in night)


def set_speed(choice: str, now: datetime, night=NIGHT) -> None:
    """Full speed or Gentle until the next scheduled switch, so a forgotten override ends by itself; auto clears it."""
    if choice in SPEEDS:
        OVERRIDE.write_text(json.dumps({"speed": choice, "until": next_switch(now, night).isoformat()}), encoding="utf-8")
    else:
        OVERRIDE.unlink(missing_ok=True)


def set_priority(m: str) -> None:
    """Below-normal priority by day, so anything interactive wins the CPU."""
    if sys.platform == "win32":
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p   # a 64-bit pseudo-handle; the default int truncates it
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        cls = NORMAL_PRIORITY_CLASS if m == "night" else BELOW_NORMAL_PRIORITY_CLASS
        k.SetPriorityClass(k.GetCurrentProcess(), cls)


def keep_awake(on: bool) -> None:
    """Hold off sleep while a book is in progress; release it when done."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
        ctypes.windll.kernel32.SetThreadExecutionState((ES_CONTINUOUS | ES_SYSTEM_REQUIRED) if on else ES_CONTINUOUS)


def freeze(pid: int, on: bool) -> None:
    """Suspend (and page out) or resume a process: Pause frees the CPU at once and lets Windows reclaim the RAM."""
    if sys.platform != "win32":
        import os
        import signal
        os.kill(pid, signal.SIGSTOP if on else signal.SIGCONT)
        return
    k, nt = ctypes.windll.kernel32, ctypes.windll.ntdll
    k.OpenProcess.restype = ctypes.c_void_p
    nt.NtSuspendProcess.argtypes = nt.NtResumeProcess.argtypes = [ctypes.c_void_p]
    k.K32EmptyWorkingSet.argtypes = k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(0x0800 | 0x0100 | 0x0400, False, pid)   # SUSPEND_RESUME | SET_QUOTA | QUERY_INFORMATION
    if not h:
        raise OSError(f"can't open process {pid}")
    try:
        if on:
            nt.NtSuspendProcess(h)
            k.K32EmptyWorkingSet(h)
        else:
            nt.NtResumeProcess(h)
    finally:
        k.CloseHandle(h)


def tree(pid: int) -> list[int]:
    """pid and every process it started, parents first (stalign's npx -> cmd -> node, ffmpeg)."""
    import psutil
    try:
        return [pid] + [c.pid for c in psutil.Process(pid).children(recursive=True)]
    except psutil.Error:
        return [pid]


def freeze_tree(pid: int, on: bool) -> None:
    """Pause the queue and its helpers: parents first, so nothing new is started; resume in reverse."""
    for p in (tree(pid) if on else reversed(tree(pid))):
        try:
            freeze(p, on)
        except OSError:
            pass   # a helper that just exited
