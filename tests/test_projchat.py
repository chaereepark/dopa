"""AI와 계획하기: note matching, context, validation, the chat endpoint. No network."""
import datetime as dt
import json

import pytest

from dopa import app as app_mod, breakdown, projchat, todo

TODAY = dt.date(2026, 12, 7)  # a Monday


@pytest.fixture
def notes(vault):
    (vault / "Projects" / "Research").mkdir(parents=True)
    (vault / "Projects" / "Research" / "STATUS.md").write_text("---\nx: 1\n---\n# Status\nNext: rerun the sweep", encoding="utf-8")
    (vault / "Projects" / "Research" / "log.md").write_text("old log", encoding="utf-8")
    (vault / "Ideas").mkdir()
    (vault / "Ideas" / "research-ideas.md").write_text("weak match", encoding="utf-8")
    (vault / "Journal" / "Daily" / "2026-12-05.md").write_text("- research: sweep crashed\n- lunch", encoding="utf-8")
    return vault


def test_find_notes_prefers_folder_and_status(notes):
    got = projchat.find_notes(notes, "Research")
    assert got[0] == "Projects/Research/STATUS.md" and "Projects/Research/log.md" in got
    assert "Ideas/research-ideas.md" not in got  # strong matches win over a name inside a path
    assert projchat.find_notes(notes, "Nothing like it") == []


def test_context_has_tasks_week_notes_and_daily_lines(cfg, notes):
    tasks = todo.tasks(notes / "TODO.md")
    ctx, sent = projchat.context(cfg, "Research", tasks, [], {}, projchat.find_notes(notes, "Research"), 16000, TODAY)
    assert "Today: 2026-12-07 (Monday)" in ctx and "- a due 2026-06-22" in ctx
    assert "Next: rerun the sweep" in ctx and "x: 1" not in ctx  # front matter dropped
    assert "2026-12-05: - research: sweep crashed" in ctx and "lunch" not in ctx
    assert "2026-12-08 Tue: no meetings" in ctx
    assert sent[0]["path"] == "Projects/Research/STATUS.md"


def test_read_note_stays_in_vault(notes):
    assert projchat.read_note(notes, "../../etc/passwd", 100) == ""


def test_validate_plan():
    out = projchat.validate({"reply": " hi ", "plan_note": "", "next": [{"title": "Rerun", "why": "STATUS says", "source": "a.md"}],
                             "plan": [{"title": "Open the notebook", "minutes": 2, "date": "2026-12-01", "time": "9am", "section": "Nope"},
                                      {"title": "Run sweep", "minutes": 500, "date": "2026-12-09", "time": "14:00", "section": "Exp"},
                                      {"title": " ", "minutes": 5, "date": "", "time": "", "section": ""}]}, ["Exp"], TODAY)
    assert out["text"] == "hi" and out["next"][0]["source"] == "a.md"
    assert out["plan"] == [{"title": "Open the notebook", "minutes": 5, "date": "2026-12-07", "time": None, "section": None},
                           {"title": "Run sweep", "minutes": 240, "date": "2026-12-09", "time": "14:00", "section": "Exp"}]


def test_chat_endpoint_round_trip(cfg, notes, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(projchat, "provider", lambda cfg: "gemini")
    seen = []

    def ask(c, system, user, schema):
        seen.append(user)
        return json.dumps({"reply": "다음은 스윕 재실행", "plan_note": "", "next": [{"title": "Rerun sweep", "why": "", "source": "Projects/Research/STATUS.md"}],
                           "plan": [{"title": "노트북 열기", "minutes": 5, "date": "2099-01-05", "time": "", "section": ""}]})
    monkeypatch.setitem(breakdown.ASK, "gemini", ask)
    a = app_mod.App()
    v = a.pchat({"project": "Research"})
    assert v["notes"][0] == "Projects/Research/STATUS.md" and v["messages"] == []
    r = a.pchat({"project": "Research", "op": "send", "text": "start"})
    assert r["ok"] and r["by"] == "gemini" and [m["role"] for m in r["messages"]] == ["user", "ai"]
    assert r["sent"][0]["path"] == "Projects/Research/STATUS.md"
    a.pchat({"project": "Research", "op": "send", "text": "금요일까지"})
    assert "You: 다음은 스윕 재실행" in seen[1] and "Person (now): 금요일까지" in seen[1]
    a.pchat({"project": "Research", "op": "notes", "notes": ["Ideas/research-ideas.md", "../x.md"]})
    assert a.pchat({"project": "Research"})["notes"] == ["Ideas/research-ideas.md"]
    a.pchat({"project": "Research", "op": "reset"})
    assert a.pchat({"project": "Research"})["messages"] == []
    plan = r["messages"][-1]["plan"]
    assert a.todo_addmany({"tasks": [{"title": p["title"], "area": "Research", "due": p["date"], "est": p["minutes"]} for p in plan]})["n"] == 1
    t = next(t for t in todo.tasks(notes / "TODO.md") if t["title"] == "노트북 열기")
    assert t["area"] == "Research" and t["due"] == "2099-01-05" and t["est"] == 5
    with pytest.raises(ValueError):
        a.pchat({"project": "Nope"})
