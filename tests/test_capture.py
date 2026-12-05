"""Brain dump -> tasks: AI answer cleaning, the local split, the app endpoints. No network."""
import datetime as dt
import json

import pytest

from dopa import app as app_mod, breakdown, capture, claude, todo

TODAY = dt.date(2026, 12, 4)  # a Friday
AREAS = ["Research", "Platform"]


def test_validate_keeps_known_projects_and_good_dates_only():
    out = capture.validate({"note": " guessed ", "tasks": [
        {"title": " 슬램  리포트 ", "project": "research", "due": "2026-12-11", "time": "15:00", "priority": "high", "minutes": 30},
        {"title": "엄마 생일선물", "project": "Family", "due": "next week", "time": "3pm", "priority": "", "minutes": True},
        {"title": "", "project": "", "due": "", "time": "", "priority": "", "minutes": 0},
        {"title": "old", "project": "", "due": "2020-01-01", "time": "", "priority": "", "minutes": 0}]}, AREAS, TODAY)
    assert out["note"] == "guessed"
    assert out["tasks"][0] == {"title": "슬램 리포트", "area": "Research", "due": "2026-12-11", "time": "15:00",
                               "priority": "high", "est": 30}
    assert out["tasks"][1] == {"title": "엄마 생일선물", "area": None, "due": None, "time": None, "priority": None, "est": None}
    assert [t["title"] for t in out["tasks"]] == ["슬램 리포트", "엄마 생일선물", "old"] and out["tasks"][2]["due"] is None


@pytest.mark.parametrize("bad", [None, {}, {"tasks": "x"}, {"tasks": [{"title": ""}]}])
def test_validate_rejects_empty(bad):
    with pytest.raises(capture.AIError):
        capture.validate(bad, AREAS, TODAY)


def test_split_local_lines_commas_bullets():
    ts = capture.split_local("- 내일 보고서 #Res, 우유 사기\n2. 금 회의 준비 !high\n\n• x", AREAS, TODAY)
    assert [t["title"] for t in ts] == ["보고서", "우유 사기", "회의 준비"]
    assert ts[0]["due"] == "2026-12-05" and ts[0]["area"] == "Research" and ts[2]["priority"] == "high"


def test_run_falls_back_to_local_split_on_ai_error(cfg, monkeypatch):
    def fail(*a):
        raise capture.AIError("bad_key")
    monkeypatch.setitem(breakdown.ASK, "gemini", fail)
    r = capture.run(cfg, "a1, b2", AREAS, "gemini", TODAY)
    assert r["by"] is None and r["error"] and [t["title"] for t in r["tasks"]] == ["a1", "b2"]


def test_run_uses_provider(cfg, monkeypatch):
    seen = []

    def ask(c, system, user, schema):
        seen.append(user)
        return json.dumps({"note": "", "tasks": [{"title": "x", "project": "Platform", "due": "", "time": "",
                                                  "priority": "", "minutes": 0}]})
    monkeypatch.setitem(breakdown.ASK, "gemini", ask)
    r = capture.run(cfg, "x 해야 함", AREAS, "gemini", TODAY)
    assert r["by"] == "gemini" and r["tasks"][0]["area"] == "Platform"
    assert "Today: 2026-12-04 (Friday)" in seen[0] and '"Research"' in seen[0]


def test_app_capture_then_addmany_is_one_undo(cfg, vault, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(breakdown, "provider", lambda cfg: None)
    a = app_mod.App()
    r = a.capture({"text": "보고서 쓰기 #Plat, 우유 사기"})
    assert r["ok"] and r["by"] is None and [t["title"] for t in r["tasks"]] == ["보고서 쓰기", "우유 사기"]
    before = (vault / "TODO.md").read_text(encoding="utf-8")
    assert a.todo_addmany({"tasks": r["tasks"] + [{"title": "z", "area": "Nope", "due": "2026-12-25", "time": "9am", "est": True}]})["n"] == 3
    ts = {t["title"]: t for t in todo.tasks(vault / "TODO.md")}
    assert ts["보고서 쓰기"]["area"] == "Platform" and ts["z"]["due"] == "2026-12-25" and ts["z"]["area"] != "Nope"
    assert (vault / "TODO.md").read_text(encoding="utf-8") != before
    with pytest.raises(ValueError):
        a.todo_addmany({"tasks": [{"title": " "}]})


def test_phone_claude_splits_locally(cfg, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(breakdown, "provider", lambda cfg: "claude")
    monkeypatch.setattr(claude, "run_text", lambda *a, **k: pytest.fail("phone must not call the CLI"))
    a = app_mod.App()
    a.pusher = object()
    assert a.capture({"text": "a1; b2"})["by"] is None
