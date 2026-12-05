"""settings.json in the queue folder: what the Settings page edits. Missing or broken file = the defaults."""
import json
import os
import re
from pathlib import Path

DEFAULTS = {
    "libraries": ["D:/AudioBookShelf/audiobooks"],   # the first one gets new books; all are checked and scanned
    "watch": [],                                     # drop folders: books found there are moved into the inbox
    "night": [22, 5],                                # full-speed hours
    "threads": {"night": 8, "day": 2},
    "email": os.environ.get("E2A_EMAIL_TO", ""),   # empty: no summary emails
}
FILE = "settings.json"


def load(root: Path) -> dict:
    try:
        saved = json.loads((Path(root) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {k: saved.get(k, v) if isinstance(saved, dict) else v for k, v in DEFAULTS.items()}


def save(root: Path, s: dict) -> None:
    p = Path(root) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.with_suffix(".tmp").write_text(json.dumps({**load(root), **s}, indent=2), encoding="utf-8")
    os.replace(p.with_suffix(".tmp"), p)


def _inside(p: Path, folder: Path) -> bool:
    return p == folder or folder in p.parents


def parse(form: dict, root: Path) -> tuple[dict, list[str]]:
    """The Settings form (parse_qs output) as settings, plus every problem with it. Nothing is saved on a problem."""
    get = lambda k: (form.get(k) or [""])[0].strip()
    lines = lambda k: [l.strip() for l in get(k).splitlines() if l.strip()]
    errors, cpus = [], os.cpu_count() or 8

    libraries, watch = lines("libraries"), lines("watch")
    if not libraries:
        errors.append("Add at least one library folder.")
    for f in libraries + watch:
        if not Path(f).is_dir():
            errors.append(f"Folder missing: {f}")
    queue = Path(root).resolve()
    for f in watch:
        p = Path(f).resolve()
        if any(_inside(p, Path(l).resolve()) for l in libraries) or _inside(p, queue) or _inside(queue, p):
            errors.append(f"A drop folder can't be inside a library or the queue folder: {f}")

    def number(k, lo, hi, what):
        v = get(k)
        if v.isdigit() and lo <= int(v) <= hi:
            return int(v)
        errors.append(f"{what} must be {lo} to {hi}, not {v or 'empty'}.")
        return lo

    night = [number("night_start", 0, 23, "Night start hour"), number("night_end", 0, 23, "Night end hour")]
    if night[0] == night[1]:
        errors.append("Night can't start and end at the same hour.")
    threads = {"night": number("threads_night", 1, cpus, "Night threads"),
               "day": number("threads_day", 1, cpus, "Day threads")}
    email = get("email")
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):   # empty turns the emails off
        errors.append(f"Not an email address: {email}")
    return {"libraries": libraries, "watch": watch, "night": night, "threads": threads, "email": email}, errors
