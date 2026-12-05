"""The hand-editable chapter plan (plan.txt)."""
import sys
from dataclasses import dataclass, field, replace

from e2a.model import Chapter, Segment

WPM = 150
HELP = {"isbn": "MISSING: add the ISBN here, or leave blank",
        "cover": "MISSING: put a path to an image here, or leave blank"}


class PlanError(ValueError):
    pass


@dataclass
class PlanEntry:
    id: str
    read: bool
    title: str
    note: str = ""


@dataclass
class Plan:
    speed: float
    entries: list[PlanEntry] = field(default_factory=list)
    isbn: str | None = None
    cover: str | None = None


def plan_from_chapters(chs: list[Chapter], speed: float = 1.0) -> Plan:
    def note(c):
        if not c.read:
            return c.reason or ""
        words = sum(len(s.text.split()) for s in c.segments)
        return f"{words:,} words, ~{max(1, round(words / WPM))} min"
    return Plan(speed, [PlanEntry(c.id, c.read, c.title, note(c)) for c in chs])


def format_plan(plan: Plan, book_title: str) -> str:
    lines = [f"# Plan for: {book_title}",
             "# Change read/skip or edit titles. Lines starting with # are ignored.",
             f"speed = {plan.speed}"]
    for key in ("isbn", "cover"):
        value = getattr(plan, key)
        lines.append(f"{key} = {value}" if value else f"{key} =   # {HELP[key]}")
    for e in plan.entries:
        lines.append(f"{'read' if e.read else 'skip'} | {e.id} | {e.title}" + (f"  # {e.note}" if e.note else ""))
    return "\n".join(lines) + "\n"


def parse_plan(text: str) -> Plan:
    plan = Plan(1.0)
    for n, raw in enumerate(text.splitlines(), 1):
        line, _, note = raw.partition("  # ")
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "|" not in line and "=" in line:
            key, _, value = (s.strip() for s in line.partition("="))
            if key == "speed":
                try:
                    plan.speed = float(value)
                except ValueError:
                    raise PlanError(f"line {n}: speed must be a number, got {value!r}") from None
            elif key in ("isbn", "cover"):
                setattr(plan, key, value or None)
            else:
                raise PlanError(f"line {n}: unknown setting {key!r}")
            continue
        parts = [s.strip() for s in line.split("|", 2)]
        if len(parts) != 3 or parts[0] not in ("read", "skip") or not parts[1]:
            raise PlanError(f"line {n}: expected 'read | <id> | <title>' or 'skip | <id> | <title>', got {raw!r}")
        plan.entries.append(PlanEntry(parts[1], parts[0] == "read", parts[2], note.strip()))
    return plan


def merge_plan(fresh: Plan, existing: Plan) -> Plan:
    old = {e.id: e for e in existing.entries}
    entries = [replace(e, read=old[e.id].read, title=old[e.id].title) if e.id in old else e for e in fresh.entries]
    return Plan(existing.speed, entries, existing.isbn or fresh.isbn, existing.cover or fresh.cover)


def plan_problems(chs: list[Chapter], plan: Plan) -> list[str]:
    ids = {c.id for c in chs}
    planned = {e.id for e in plan.entries}
    return ([f"plan.txt has an entry for {e.id} ({e.title}), which is not a chapter in this book"
             for e in plan.entries if e.id not in ids]
            + [f"chapter {c.id} ({c.title}) is missing from plan.txt" for c in chs if c.id not in planned])


def apply_plan(chs: list[Chapter], plan: Plan) -> list[Chapter]:
    entries = {e.id: e for e in plan.entries}
    out = []
    for c in chs:
        e = entries.get(c.id)
        if e is None:
            print(f"warning: chapter {c.id} ({c.title}) is not in plan.txt; skipping it", file=sys.stderr)
            continue
        if e.read:
            out.append(replace(c, title=e.title, segments=[Segment(e.title, c.segments[0].pause)] + c.segments[1:]))
    return out
