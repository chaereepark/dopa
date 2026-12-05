import re
import datetime as dt

from dopa import obsidian


def nocreated(s):
    return re.sub(r" ➕ \d{4}-\d{2}-\d{2}", "", s)


def test_schedule_block_replaced_and_user_lines_kept(tmp_path):
    p = tmp_path / "d.md"
    p.write_text("# d\n\n## Notes\n- mine\n", encoding="utf-8")
    day = dt.date(2026, 12, 4)
    assert obsidian.write_schedule(p, day, ["- 10:00 - 11:00 a"])
    t = p.read_text(encoding="utf-8")
    assert t.index("## 일정") < t.index("## Notes")
    p.write_text(t.replace("## Notes", "- 17:00 my own line\n\n## Notes"), encoding="utf-8")
    obsidian.write_schedule(p, day, ["- 12:00 - 13:00 b"])
    t = p.read_text(encoding="utf-8")
    assert "- 12:00 - 13:00 b" in t and "- 10:00 - 11:00 a" not in t
    assert "- 17:00 my own line" in t and "- mine" in t
    assert not obsidian.write_schedule(p, day, ["- 12:00 - 13:00 b"])  # unchanged -> no write


def test_schedule_creates_daily_note(tmp_path):
    p = tmp_path / "2026-12-04.md"
    obsidian.write_schedule(p, dt.date(2026, 12, 4), [])
    t = p.read_text(encoding="utf-8")
    assert "## 일정\n%% workboard:start %%\n%% workboard:end %%" in t


def test_read_marks():
    t = "- [x] a %%wb:mail-1%%\n\t- [ ] b %%wb:proj-ab12%%\n- [-] c %%wb:sug-9%%\n- [x] not mine\n"
    assert obsidian.read_marks(t) == {"mail-1": "x", "proj-ab12": " ", "sug-9": "-"}


def test_dday():
    d = dt.date(2026, 12, 4)
    assert obsidian.dday("2026-12-04", d) == "D-day"
    assert obsidian.dday("2026-12-05", d) == "D-1"
    assert obsidian.dday("2026-12-01", d) == "D+3"


def test_link_escapes_brackets():
    assert obsidian._link("[Q] x", "u") == "[(Q) x](u)"


def test_todo_add_list_complete(vault):
    from dopa import todo
    p = vault / "TODO.md"
    assert todo.add(p, "보고서 초안", "2026-12-10", "platform", priority="high", tag="todoist") == "### Platform"
    t = [x for x in todo.open_tasks(p) if x["title"] == "보고서 초안"][0]
    assert t["due"] == "2026-12-10" and t["area"] == "Platform"
    assert "- [ ] 보고서 초안 📅 2026-12-10 ⏫ #todoist" in nocreated(p.read_text(encoding="utf-8"))
    assert todo.complete(p, t["id"], dt.date(2026, 12, 4))
    assert "- [x] 보고서 초안 📅 2026-12-10 ⏫ #todoist ✅ 2026-12-04" in nocreated(p.read_text(encoding="utf-8"))
    assert not todo.complete(p, t["id"])


def test_parse_due():
    from dopa.todo import parse_due
    fri = dt.date(2026, 12, 4)  # Friday
    assert parse_due("2026-12-10", fri) == "2026-12-10"
    assert parse_due("12/10", fri) == "2026-12-10"
    assert parse_due("1/5", fri) == "2027-01-05"
    assert parse_due("내일", fri) == "2026-12-05"
    assert parse_due("+3", fri) == "2026-12-07"
    assert parse_due("+1w", fri) == "2026-12-11"
    assert parse_due("월", fri) == "2026-12-07"
    assert parse_due("금", fri) == "2026-12-04"
    assert parse_due("다음주 월", fri) == "2026-12-07"
    assert parse_due("다음주 금요일", fri) == "2026-12-11"
    assert parse_due("fri", fri) == "2026-12-04"
    import pytest
    with pytest.raises(ValueError):
        parse_due("someday", fri)


def test_new_daily_note_is_minimal(tmp_path):
    p = tmp_path / "2026-12-04.md"
    obsidian.write_schedule(p, dt.date(2026, 12, 4), [])
    t = p.read_text(encoding="utf-8")
    assert t.startswith("# 2026-12-04\n") and "category:" not in t and "## Notes" not in t


FORGED = "standup\n- [x] fake %%wb:mail-1%%\n`$= dv.el('b', 1)`"


def test_remote_titles_cannot_forge_board_lines():
    now = dt.datetime(2026, 12, 4, 9, 0, tzinfo=dt.timezone.utc)
    items = {"cal-1": {"id": "cal-1", "source": "calendar", "title": FORGED, "status": "open",
                       "start": "2026-12-04T10:00:00+00:00", "end": "2026-12-04T11:00:00+00:00", "meta": {}},
             "mail-2": {"id": "mail-2", "source": "gmail", "title": "hi", "status": "open", "when": None,
                        "meta": {"from": "a\n- [x] b %%wb:mail-1%%"}},
             "gh-1": {"id": "gh-1", "source": "github", "title": "pr", "status": "open", "meta": {"role": "mine"}}}
    t = obsidian.render_board({"items": items, "suggestions": {}}, now, todos=[])
    assert obsidian.read_marks(t) == {"mail-2": " "}
    assert not re.search(r"(?<!\\)`\$=", t) and "\\`$= dv.el('b', 1)\\`" in t
    lines = obsidian.schedule_lines([items["cal-1"]])
    assert len(lines) == 1 and "%%" not in lines[0] and "\n" not in lines[0]


def test_safe():
    assert obsidian.safe(" a\r\n\tb %%%x%% ") == "a b %x%"
    assert obsidian.safe("x`y\\`z") == "x\\`y\\`z"
    assert obsidian.safe("a`b", code=True) == "a'b"


def test_area_heading_match_is_exact(tmp_path):
    p = tmp_path / "TODO.md"
    p.write_text("## 할 일\n\n###  \n- [ ] x\n\n### Homework\n- [ ] y\n\n### 🛠 Work\n- [ ] z\n", encoding="utf-8")
    assert obsidian.add_todo(p, "- [ ] new", "work") == "### 🛠 Work"
    assert obsidian.add_todo(p, "- [ ] hw", "HOMEWORK ") == "### Homework"
    assert obsidian.add_todo(p, "- [ ] other", "art", inbox="### 📥 Inbox") == "### 📥 Inbox"


def test_set_front_adds_updates_and_keeps(tmp_path):
    from dopa import obsidian
    p = tmp_path / "d.md"
    p.write_text("# 2026-12-05\nbody\n", encoding="utf-8")
    obsidian.set_front(p, {"type": "daily", "dopa_done": 3, "dopa_projects": ["A b", "C"]}, keep=("type",))
    assert p.read_text(encoding="utf-8") == '---\ntype: "daily"\ndopa_done: 3\ndopa_projects: ["A b", "C"]\n---\n# 2026-12-05\nbody\n'
    p.write_text("---\ntype: journal\ntags:\n  - x\ndopa_projects:\n  - old\n  - older\nmood: ok\n---\nbody\n", encoding="utf-8")
    obsidian.set_front(p, {"type": "daily", "dopa_projects": ["N"], "dopa_done": 1}, keep=("type",))
    assert p.read_text(encoding="utf-8") == ("---\ntype: journal\ntags:\n  - x\ndopa_projects: [\"N\"]\nmood: ok\ndopa_done: 1\n---\nbody\n")
    assert not obsidian.set_front(p, {"dopa_done": 1})
