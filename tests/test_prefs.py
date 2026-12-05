"""Shared settings: published from one device, taken by another, newer wins, config.json edits count."""
import json
import os

from dopa import app as app_mod, gitmerge, prefs, store


def test_reconcile_publish_adopt_and_conflict():
    st, ui, seen = {}, {"theme": "dark"}, {}
    raw = {"work_hours": ["09:00", "18:00"]}
    ch = prefs.reconcile(st, ui, 1_700_000_000, raw, 1_700_000_000, seen)
    assert ch["state"] and st["prefs"]["theme"]["v"] == "dark" and st["prefs"]["work_hours"]["v"] == ["09:00", "18:00"]
    # another device: nothing set yet, takes both
    ui2, raw2, seen2 = {}, {}, {}
    ch2 = prefs.reconcile(st, ui2, None, raw2, 1_600_000_000, seen2)
    assert ui2["theme"] == "dark" and raw2["work_hours"] == ["09:00", "18:00"] and ch2["cfg"] and not ch2["state"]
    # a second pass changes nothing
    assert not any(prefs.reconcile(st, ui2, None, raw2, 1_600_000_000, seen2).values())
    # device 2 edits its config later: published; device 1 takes it
    raw2["plan_size"] = 3
    assert prefs.reconcile(st, ui2, None, raw2, 1_800_000_000, seen2)["state"]
    assert prefs.reconcile(st, ui, 1_700_000_000, raw, 1_700_000_000, seen)["cfg"] and raw["plan_size"] == 3
    # both edit: the later file wins
    raw["plan_size"], raw2["plan_size"] = 7, 9
    prefs.reconcile(st, ui2, None, raw2, 1_900_000_000, seen2)
    prefs.reconcile(st, ui, None, raw, 1_850_000_000, seen)
    assert raw["plan_size"] == 9 and st["prefs"]["plan_size"]["v"] == 9


def test_publish_and_merge_newer():
    st = {}
    assert prefs.publish(st, {"accent": "mint", "page": "todo"}) and "page" not in st["prefs"]
    assert not prefs.publish(st, {"accent": "mint"})
    a = {"prefs": {"theme": {"v": "dark", "at": "2026-12-05T10:00:00+09:00"}}}
    b = {"prefs": {"theme": {"v": "light", "at": "2026-12-05T11:00:00+09:00"}}}
    assert gitmerge.merge_state({}, a, b)["prefs"]["theme"]["v"] == "light"


def test_app_ui_publishes_and_view_adopts(cfg, vault, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    a = app_mod.App()
    a.ui({"theme": "dark", "page": "cal"})
    assert store.load(cfg=cfg)["prefs"]["theme"]["v"] == "dark"
    st = store.load(cfg=cfg)  # another device switched it later
    st["prefs"]["theme"] = {"v": "light", "at": "2099-01-01T00:00:00+09:00"}
    store.save(st, cfg=cfg)
    assert a.view()["ui"]["theme"] == "light"
