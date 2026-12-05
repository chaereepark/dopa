"""Day types and XP: suggestion rules, streak over weekends, levels, merge, the wrap-up writing them."""
import datetime as dt
import json

from dopa import app as app_mod, gitmerge, store, xp

FRI, MON = dt.date(2026, 12, 4), dt.date(2026, 12, 7)


def test_suggest():
    assert xp.suggest(5, 0, 0, 0, 0) == "fire" and xp.suggest(1, 4, 5, 0, 0) == "fire"
    assert xp.suggest(1, 0, 0, 300, 0) == "tough" and xp.suggest(2, 0, 0, 0, 3) == "tough"
    assert xp.suggest(3, 0, 0, 0, 0) == "steady" and xp.suggest(1, 0, 0, 0, 0) == "step"
    assert xp.suggest(0, 0, 0, 600, 5) == "rest"
    assert xp.suggest(0, 0, 0, 0, 0, focus_min=25) == "step" and xp.suggest(0, 0, 0, 0, 0, focus_min=24) == "rest"


def test_streak_skips_weekends_and_points_cap():
    log = {"2026-12-03": {}, "2026-12-04": {}}
    assert xp.streak(log, MON) == 2  # Fri, Thu; the weekend in between does not break it
    assert xp.streak({"2026-12-02": {}}, MON) == 0
    assert xp.points("rest", 0, 0, 0) == 10
    assert xp.points("fire", 20, 20, 50) == 40 + 30 + 20


def test_level():
    assert xp.level(0) == {"level": 1, "into": 0, "need": 150, "total": 0}
    assert xp.level(150)["level"] == 2 and xp.level(150 + 200)["level"] == 3


def test_record_replaces_same_day_and_merge_keeps_newer():
    st = {}
    xp.record(st, FRI, "step", 1, 0)
    e = xp.record(st, FRI, "fire", 6, 0)
    assert list(st["xp"]) == ["2026-12-04"] and e["points"] == 40 + 30
    a, b = {"xp": {"2026-12-04": {**e, "at": "2026-12-04T20:00:00+09:00"}}}, {"xp": {"2026-12-04": {**e, "type": "rest", "at": "2026-12-04T21:00:00+09:00"}}}
    assert gitmerge.merge_state({}, a, b)["xp"]["2026-12-04"]["type"] == "rest"
    assert gitmerge.merge_state(a, {"xp": {}}, a)["xp"] == {}  # an undo on one side is kept


def test_wrapup_writes_xp_front_matter_and_undo(cfg, vault, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    a = app_mod.App()
    v = a.shutdown_view({})
    assert v["xp"]["suggest"] == "rest" and v["xp"]["level"] == 1 and set(v["xp"]["types"]) == set(xp.TYPES)
    r = a.shutdown_write({"day_type": "tough", "moves": []})
    assert r["xp"]["type"] == "tough" and r["xp"]["gained"] == 30 and r["xp"]["parts"] == {"base": 30, "work": 0, "streak": 0} and r["lines"][0] == "- 오늘: 버틴 날 (+30 XP)"
    note = next((vault / "Journal" / "Daily").glob("*.md")).read_text(encoding="utf-8")
    assert 'dopa_day_type: "tough"' in note and "dopa_xp: 30" in note and "dopa_level: 1" in note
    assert len(store.load(cfg=cfg)["xp"]) == 1
    assert json.dumps(a.shutdown_write({"day_type": "bogus", "moves": []})["xp"]["type"]) == '"rest"'


def test_stage_goal_and_status_with_promises():
    assert [xp.stage(n) for n in (1, 2, 3, 5, 7, 8, 12, 30)] == [0, 0, 1, 2, 2, 3, 4, 4]
    assert xp.goal(20, False) == 0 and xp.goal(35, False) == 2 and xp.goal(500, False) is None and xp.goal(5, True) is None
    s = xp.status({}, FRI, {"2026-12-01": {"kept": True}, "2026-12-02": {"kept": False}})
    assert s["total"] == xp.PROMISE and s["stage"] == 0 and s["next_stage"] == 3 and s["goal"] is None


def test_promise_set_on_wrapup_kept_on_done_and_merged(cfg, vault, monkeypatch):
    from dopa import todo, util
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(util, "now", lambda: dt.datetime(2026, 12, 4, 20, 0).astimezone())  # Friday
    a = app_mod.App()
    t = next(t for t in todo.tasks(vault / "TODO.md") if not t["done"])
    r = a.shutdown_write({"day_type": "steady", "moves": [], "promise": {"id": t["id"], "title": t["title"]}})
    assert r["lines"][1] == f"- 내일 첫 할 일: {t['title']}"
    st = store.load(cfg=cfg)
    assert st["promises"]["2026-12-07"]["id"] == t["id"]  # Friday's promise is for Monday
    note = next((vault / "Journal" / "Daily").glob("*.md")).read_text(encoding="utf-8")
    assert "dopa_next_first:" in note
    assert a.shutdown_write({"day_type": "steady", "moves": [], "promise": {"id": "nope", "title": "x"}})["lines"][1] != f"- 내일 첫 할 일: {t['title']}"
    assert "2026-12-07" not in store.load(cfg=cfg).get("promises", {})  # an unknown task clears it
    a.shutdown_write({"day_type": "steady", "moves": [], "promise": {"id": t["id"], "title": t["title"]}})
    monkeypatch.setattr(util, "now", lambda: dt.datetime(2026, 12, 7, 9, 0).astimezone())
    assert a.view()["promise"]["id"] == t["id"]
    before = a.view()["xp"]["total"]
    assert a.todo_done({"id": t["id"]})["kept"] == xp.PROMISE
    assert a.view()["xp"]["total"] == before + xp.PROMISE
    p = store.load(cfg=cfg)["promises"]
    assert gitmerge.merge_state({"promises": p}, {"promises": {}}, {"promises": p})["promises"] == {}


def test_breakdown_splits_points():
    log = {"2026-12-03": {}, "2026-12-04": {}}
    e = xp.points("steady", 2, 1, xp.streak(log, MON))
    assert xp.breakdown(log, MON, "steady", e) == {"base": 25, "work": 12, "streak": 4}


def test_rewrite_without_reflection_keeps_it(cfg, vault, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    a = app_mod.App()
    a.shutdown_write({"day_type": "steady", "moves": [], "reflection": "잘 버텼다"})
    r = a.shutdown_write({"day_type": "fire", "moves": []})
    note = next((vault / "Journal" / "Daily").glob("*.md")).read_text(encoding="utf-8")
    assert "\t- 잘 버텼다" in note and note.count("잘 버텼다") == 1 and "\t- 잘 버텼다" in r["lines"]


def test_bulk_ops_one_call(cfg, vault, monkeypatch):
    from dopa import todo
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    a = app_mod.App()
    ids = [t["id"] for t in todo.tasks(vault / "TODO.md") if not t["done"]][:2]
    some0 = sum(t["someday"] for t in todo.tasks(vault / "TODO.md"))
    assert a.todo_bulk({"op": "someday", "ids": ids}) == {"ok": True, "n": 2}
    assert sum(t["someday"] for t in todo.tasks(vault / "TODO.md")) == some0 + 2
    assert a.todo_bulk({"op": "rm -rf", "ids": ids})["ok"] is False
    left = [t["id"] for t in todo.tasks(vault / "TODO.md") if not t["done"]][:2]
    assert a.todo_bulk({"op": "done", "ids": left})["n"] == 2
    assert not {t["id"] for t in todo.tasks(vault / "TODO.md") if not t["done"]} & set(left)
