import datetime as dt
import json

import pytest

from dopa import config, i18n, obsidian, sync, todo

FRI = dt.date(2026, 12, 4)
AREAS = ["Work", "Projects", "Admin", "Other"]


def write_cfg(d: dict):
    p = config.config_path()
    p.write_text(json.dumps(d), encoding="utf-8")
    return p


def test_lang_rule():
    assert config.lang({}) is None                                    # new install: the app asks
    assert config.lang({"vault": "/v"}) == "ko"                       # install from before the setting
    assert config.lang({"vault": "/v", "lang": "en"}) == "en"
    assert config.lang({"lang": "en"}) == "en"
    write_cfg({})
    c = config.load()
    assert c["lang"] is None and c["board_note"] == "Board.md" and i18n.current() == "en"
    write_cfg({"vault": "/v"})
    c = config.load()
    assert (c["lang"], c["board_note"], c["title"], c["todo_inbox_heading"]) == ("ko", "업무 보드.md", "업무 보드", "### 📥 자동 수집")
    write_cfg({"vault": "/v", "board_note": "Mine.md"})
    assert config.load(lang_="en")["board_note"] == "Mine.md"         # config values win over language defaults


def test_save_leaves_inferred_lang_out():
    p = write_cfg({"vault": "/v"})
    raw = config.load_raw()
    raw["mode"] = "home"
    config.save(config._merge(config.DEFAULTS, raw))  # noqa: SLF001
    assert json.loads(p.read_text(encoding="utf-8")) == {"vault": "/v", "mode": "home"}


def test_set_lang_keeps_vault_note_names():
    p = write_cfg({"vault": "/v"})
    config.set_lang("en")
    raw = json.loads(p.read_text(encoding="utf-8"))
    assert raw["lang"] == "en" and raw["board_note"] == "업무 보드.md" and raw["schedule_heading"] == "## 일정"
    c = config.load()
    assert c["lang"] == "en" and c["board_note"] == "업무 보드.md"
    p = write_cfg({})
    config.set_lang("ko")
    assert json.loads(p.read_text(encoding="utf-8")) == {"lang": "ko"}
    with pytest.raises(ValueError):
        config.set_lang("fr")


@pytest.mark.parametrize("text,due", [
    ("today", "2026-12-04"), ("tomorrow", "2026-12-05"), ("tmrw", "2026-12-05"), ("mon", "2026-12-07"),
    ("monday", "2026-12-07"), ("Friday", "2026-12-04"), ("next mon", "2026-12-07"), ("next fri", "2026-12-11"),
    ("next week", "2026-12-07"), ("+3d", "2026-12-07"), ("+2w", "2026-12-18"), ("in 2 weeks", "2026-12-18"),
    ("in 3 days", "2026-12-07"), ("this wed", "2026-12-09"), ("일요일", "2026-12-06")])
def test_parse_due_english(text, due):
    assert todo.parse_due(text, FRI) == due


def test_parse_due_rejects_words():
    for w in ("month", "일", "someday"):
        with pytest.raises(ValueError):
            todo.parse_due(w, FRI)


@pytest.mark.parametrize("text,rule", [
    ("every day", "every day"), ("every week", "every week"), ("every month", "every month"),
    ("every mon", "every week on Monday"), ("every mon, wed", "every week on Monday, Wednesday"),
    ("every week on fri", "every week on Friday"), ("every 2 weeks", "every 2 weeks"), ("every 3 day", "every 3 days"),
    ("every other week", "every 2 weeks"), ("daily", "every day"), ("weekly", "every week"),
    ("every weekday", "every weekday"), ("매주 월", "every week on Monday")])
def test_normalize_recur_english(text, rule):
    assert todo.normalize_recur(text) == rule


def test_quick_add_english():
    q = todo.parse_quick("tomorrow at 3pm write report #work !high ~45m", AREAS, FRI)
    assert (q["text"], q["due"], q["time"], q["area"], q["priority"], q["est"]) == \
        ("write report", "2026-12-05", "15:00", "Work", "high", 45)
    q = todo.parse_quick("team sync next mon 10am every mon", AREAS, FRI)
    assert (q["text"], q["due"], q["time"], q["recur"]) == ("team sync", "2026-12-07", "10:00", "every week on Monday")
    q = todo.parse_quick("pay rent every month by fri", AREAS, FRI)
    assert (q["text"], q["due"], q["recur"]) == ("pay rent", "2026-12-04", "every month")
    q = todo.parse_quick("renew passport in 2 weeks", AREAS, FRI)
    assert (q["text"], q["due"]) == ("renew passport", "2026-12-18")
    q = todo.parse_quick("learn piano someday", AREAS, FRI)
    assert (q["text"], q["someday"], q["due"]) == ("learn piano", True, None)
    q = todo.parse_quick("monthly report on friday", AREAS, FRI)  # 'monthly' as a word stays text
    assert (q["text"], q["due"]) == ("monthly report", "2026-12-04")


def test_english_vault_output(tmp_path):
    i18n.use("en")
    p = tmp_path / "TODO.md"
    assert todo.add(p, "write report", "2026-12-07", someday=True, todoist=False, today=FRI) == "### 📥 Inbox"
    text = p.read_text(encoding="utf-8")
    assert text.startswith("# TODO\n\n## Tasks\n") and "- [ ] write report 📅 2026-12-07 ➕ 2026-12-04 #someday" in text
    assert sync.todo_areas(p) == AREAS  # only the inbox heading: generic defaults
    st = {"items": {}, "suggestions": {}, "sync": {}}
    now = dt.datetime(2026, 12, 4, 9, 0, tzinfo=dt.timezone.utc)
    b = obsidian.render_board(st, now, todo.open_tasks(p), top=[])
    assert "# Work board · 12/4 (Fri)" in b and "## 📅 Today" in b and "## 🗓️ Next 7 days" in b and "## 💬 Replies (0)" in b
    assert "- **12/5 (Sat)** tomorrow · empty" in b
    assert not any("가" <= ch <= "힣" for ch in b)  # no Korean left
    d = tmp_path / "day.md"
    obsidian.write_schedule(d, FRI, ["- 10:00 - 11:00 standup"])
    assert "## Schedule\n%% workboard:start %%" in d.read_text(encoding="utf-8")


def test_korean_todo_heading_kept_in_english(vault):
    """A Korean TODO.md keeps getting tasks under its own heading after switching to English."""
    i18n.use("en")
    p = vault / "TODO.md"
    assert todo.add(p, "x", area="platform", todoist=False) == "### Platform"
    assert sync.todo_areas(p) == ["Research", "Platform"] and "## Tasks" not in p.read_text(encoding="utf-8")


def test_app_first_run_and_later_change():
    from dopa import app
    write_cfg({})
    a = app.App("work")
    assert a.view()["lang"] is None                                   # the window shows the picker
    assert a.settings_save({"lang": "ko", "first": True})["restart"] is False
    assert a.view()["lang"] == "ko" and a.view()["title"] == "업무 보드"  # applied at once
    r = a.settings_save({"lang": "en"})
    assert r["restart"] is True and a.view()["lang"] == "ko"          # later change: on the next start
    assert a.settings_view({})["lang_saved"] == "en" and app.App("work").lang == "en"
