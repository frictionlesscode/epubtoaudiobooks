import pytest

from e2a.model import Chapter, Segment
from e2a.plan import (Plan, PlanEntry, PlanError, apply_plan, format_plan, merge_plan, parse_plan, plan_from_chapters,
                      plan_problems)


def test_round_trip():
    p = Plan(1.1, [PlanEntry("a.xhtml#x", True, "Preface", "232 words, ~2 min"), PlanEntry("b.xhtml", False, "Index", "index")],
             isbn=None, cover=r"D:\Books\x\cover.jpg")
    text = format_plan(p, "Book")
    assert "isbn =   # MISSING" in text
    assert "read | a.xhtml#x | Preface  # 232 words, ~2 min" in text
    assert parse_plan(text) == p


def test_merge_keeps_user_edits():
    fresh = Plan(1.0, [PlanEntry("a", True, "A"), PlanEntry("b", False, "B"), PlanEntry("c", True, "C")], isbn=None, cover="(from epub)")
    old = Plan(0.9, [PlanEntry("a", False, "A renamed"), PlanEntry("b", True, "B"), PlanEntry("gone", True, "G")],
               isbn="9780861718535", cover=None)
    m = merge_plan(fresh, old)
    assert m.speed == 0.9 and [(e.id, e.read, e.title) for e in m.entries] == [("a", False, "A renamed"), ("b", True, "B"), ("c", True, "C")]
    assert m.isbn == "9780861718535" and m.cover == "(from epub)"


def test_parse_plan_bad_line():
    with pytest.raises(PlanError, match="line 4"):
        parse_plan("# x\n# y\nspeed = 1.0\nread xhtml/a.xhtml Preface\n")
    with pytest.raises(PlanError, match="line 3"):
        parse_plan("# x\nspeed = 1.0\nmaybe | a | A\n")
    with pytest.raises(PlanError, match="line 1"):
        parse_plan("speed = fast\n")


def test_plan_from_chapters_notes():
    chs = [Chapter("a", "A", True, None, [Segment("A", 1.5), Segment("w " * 300, 0.75)], []),
           Chapter("i", "Index", False, "index", [Segment("Index", 1.5)], [])]
    p = plan_from_chapters(chs)
    assert [(e.read, e.note) for e in p.entries] == [(True, "301 words, ~2 min"), (False, "index")]


def test_apply_plan_uses_edited_title():
    ch = Chapter("a", "A", True, None, [Segment("A", 1.5), Segment("body", 0.75)], [])
    skipped = Chapter("b", "B", True, None, [Segment("B", 1.5)], [])
    out = apply_plan([ch, skipped], Plan(1.0, [PlanEntry("a", True, "Renamed"), PlanEntry("b", False, "B")]))
    assert [c.title for c in out] == ["Renamed"] and out[0].segments[0].text == "Renamed"


def test_title_with_pipe_round_trips():   # final review I4
    p = Plan(1.0, [PlanEntry("a", True, "Body | Mind")])
    assert parse_plan(format_plan(p, "B")) == p


def test_plan_problems_names_unknown_and_missing():   # final review I4
    chs = [Chapter("a", "A", True, None, [Segment("A", 1.5)], []), Chapter("b", "B", True, None, [Segment("B", 1.5)], [])]
    probs = plan_problems(chs, Plan(1.0, [PlanEntry("a", True, "A"), PlanEntry("typo", True, "X")]))
    assert any("typo" in p for p in probs) and any("b (B)" in p for p in probs)
    assert plan_problems(chs, plan_from_chapters(chs)) == []
