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
    assert r["xp"]["type"] == "tough" and r["xp"]["gained"] == 30 and r["lines"][0] == "- 오늘: 버틴 날 (+30 XP)"
    note = next((vault / "Journal" / "Daily").glob("*.md")).read_text(encoding="utf-8")
    assert 'dopa_day_type: "tough"' in note and "dopa_xp: 30" in note and "dopa_level: 1" in note
    assert len(store.load(cfg=cfg)["xp"]) == 1
    assert json.dumps(a.shutdown_write({"day_type": "bogus", "moves": []})["xp"]["type"]) == '"rest"'
