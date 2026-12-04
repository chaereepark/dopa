import datetime as dt
import json

from conftest import NOW
from dopa import app, config, gitmerge, merge, obsidian, planner, review, store, timelog, todo

TODAY = NOW.date()  # Friday 2026-12-04
AREAS = ["Research", "Search-Index", "Platform", "기타"]


def test_quick_add_parses_every_field():
    q = todo.parse_quick("내일 3시 보고서 초안 #Platform !high ~45m", AREAS, TODAY)
    assert (q["text"], q["due"], q["time"], q["area"], q["priority"], q["est"]) == \
        ("보고서 초안", "2026-12-05", "15:00", "Platform", "high", 45)
    q = todo.parse_quick("다음주 월 오전 10시 리뷰 매주 월", AREAS, TODAY)
    assert (q["text"], q["due"], q["time"], q["recur"]) == ("리뷰", "2026-12-07", "10:00", "every week on Monday")
    q = todo.parse_quick("월요일에 볼 것 정리 #없는태그", AREAS, TODAY)
    assert q["due"] == "2026-12-07" and q["text"] == "볼 것 정리 #없는태그"


def test_recurring_task_makes_next_copy(vault):
    p = vault / "TODO.md"
    todo.add(p, "주간 보고", "2026-12-07", "Platform", recur="every week", todoist=False, today=TODAY)
    t = next(t for t in todo.open_tasks(p) if t["title"] == "주간 보고")
    assert t["recur"] == "every week"
    assert todo.complete(p, t["id"], TODAY)
    ts = [t for t in todo.tasks(p) if t["title"] == "주간 보고"]
    assert [(t["status"], t["due"]) for t in ts] == [("todo", "2026-12-14"), ("done", "2026-12-07")]
    assert todo.next_date("every month", dt.date(2026, 1, 31)) == "2026-02-28"
    assert todo.next_date("every weekday", TODAY) == "2026-12-07"


def test_update_status_defer_someday(vault):
    p = vault / "TODO.md"
    tid = next(t["id"] for t in todo.open_tasks(p) if t["title"] == "b")
    tid = todo.update(p, tid, status="doing")
    assert next(t for t in todo.tasks(p) if t["id"] == tid)["status"] == "doing"
    tid = todo.update(p, tid, start="2026-12-10", due="2026-12-11", priority="mid", someday=True)
    t = next(t for t in todo.tasks(p) if t["id"] == tid)
    assert (t["start"], t["due"], t["priority"], t["someday"], t["done"]) == ("2026-12-10", "2026-12-11", "mid", True, False)
    assert todo.hidden(t, TODAY) and not todo.hidden(t, dt.date(2026, 12, 10))
    assert todo.complete(p, tid, TODAY)  # [/] is ticked like [ ]


def test_urgency_and_timebox():
    st = store.EMPTY | {"items": {"g": {"id": "g", "source": "github", "status": "open", "title": "fix", "url": None,
                                        "meta": {"role": "review", "direct": True, "number": 1}, "when": NOW.isoformat()},
                                  "s": {"id": "s", "source": "slack", "status": "open", "title": "hi",
                                        "meta": {}, "when": NOW.isoformat(), "snoozed_until": "2026-12-08"}}}
    todos = [{"id": "t1", "title": "due today", "due": "2026-12-04", "done": False, "status": "todo", "priority": None},
             {"id": "t2", "title": "someday", "due": None, "done": False, "status": "todo", "someday": True}]
    c = planner.candidates(st, todos, NOW)
    assert [x["ref"] for x in c] == ["t1", "g"]  # snoozed and someday stay out
    ev = [{"start": "2026-12-04T14:00:00+09:00", "end": "2026-12-04T15:00:00+09:00"}]
    out = planner.timebox([{"title": "a", "est": 60}, {"title": "b", "est": 30, "time": "17:00"}, {"title": "c", "est": 240}],
                          ev, now=NOW, day=TODAY)
    assert [(e["title"], e.get("start"), e.get("end")) for e in out] == \
        [("a", "15:00", "16:00"), ("b", "17:00", "17:30"), ("c", None, None)]


def test_plan_goes_into_daily_note_and_merges(cfg, vault):
    a = app.App("work")
    a.cfg = lambda: cfg
    p = vault / "TODO.md"
    todo.add(p, "슬라이드", "2026-12-04", todoist=False)
    tid = next(t["id"] for t in todo.open_tasks(p) if t["title"] == "슬라이드")
    r = a.plan_save({"entries": [{"ref": tid, "kind": "todo", "title": "슬라이드", "est": 30}], "timebox": False})
    assert r["ok"]
    st = store.load(cfg=cfg)
    assert planner.get_plan(st, dt.date.today())[0]["ref"] == tid
    # the later plan wins when two PCs planned the same day
    x = {"plan": {"d": {"at": "1", "entries": [1]}}}
    y = {"plan": {"d": {"at": "2", "entries": [2]}}}
    assert gitmerge.merge_state({}, x, y)["plan"]["d"]["entries"] == [2]


def test_snooze_survives_merge():
    base = {"i": {"id": "i", "status": "open", "last_seen": "1"}}
    a = {"i": {"id": "i", "status": "open", "last_seen": "1", "snoozed_until": "2026-12-08", "snoozed_at": "5"}}
    b = {"i": {"id": "i", "status": "open", "last_seen": "9"}}  # the other PC fetched later
    assert gitmerge.merge_items(base, a, b)["i"]["snoozed_until"] == "2026-12-08"
    items = {"i": {"id": "i", "status": "open"}}
    assert merge.snooze(items, "i", None) and items["i"]["snoozed_until"] is None


def test_stats_merge_by_host_and_trends(vault):
    a = {"stats": {"2026-12-04": {"pc1": {"at": "2", "overdue": 3}}}}
    b = {"stats": {"2026-12-04": {"pc2": {"at": "1", "overdue": 1}, "pc1": {"at": "1", "overdue": 9}}}}
    m = gitmerge.merge_state({}, a, b)["stats"]["2026-12-04"]
    assert m["pc1"]["overdue"] == 3 and m["pc2"]["overdue"] == 1
    st = store.EMPTY | {"items": {}, "stats": {}}
    p = vault / "TODO.md"
    todo.add(p, "끝낸 일", None, todoist=False)
    todo.complete(p, next(t["id"] for t in todo.open_tasks(p) if t["title"] == "끝낸 일"), TODAY)
    review.snapshot(st, todo.tasks(p), NOW, reply_hours=[2.0, 4.0])
    w = review.trends(st, todo.tasks(p), TODAY)["weeks"][-1]
    assert w["done_todos"] == 1 and w["reply_median_h"] == 3.0 and w["overdue"] == 1


def test_okr_progress(tmp_path):
    (tmp_path / "OKR.md").write_text("# OKR\n- o1: 배포\n- o1-kr1: 테스트 통과\n", encoding="utf-8")
    tasks = [{"okr": ["o1-kr1"], "status": "done", "done": True, "title": "a"},
             {"okr": ["o1-kr1"], "status": "todo", "done": False, "title": "b"},
             {"okr": ["o1-kr2"], "status": "cancelled", "done": True, "title": "c"}]
    out = {o["key"]: o for o in review.okr_progress(tasks, review.okr_labels(tmp_path / "OKR.md"))}
    assert (out["o1"]["done"], out["o1"]["total"], out["o1"]["label"]) == (1, 2, "배포")
    assert out["o1-kr1"]["open"] == ["b"] and out["o1-kr2"]["total"] == 0


def test_timelog_attributes_prompts_to_projects(cfg, vault, tmp_path):
    (vault / "Projects" / "Research" / "Search-Index").mkdir(parents=True)
    (vault / "Projects" / "Research" / "Search-Index" / "STATUS.md").write_text("x")
    d = tmp_path / "claude-home" / "projects" / "-home-me"
    d.mkdir(parents=True)
    t0 = dt.datetime(2026, 12, 4, 10, 0, tzinfo=dt.timezone.utc)
    lines = [{"type": "user", "cwd": "/home/me", "timestamp": t0.isoformat(), "message": {"content": "search index 봐줘"}}]
    lines += [{"type": "assistant", "timestamp": (t0 + dt.timedelta(minutes=k)).isoformat()} for k in range(1, 6)]
    lines += [{"type": "assistant", "timestamp": (t0 + dt.timedelta(minutes=60)).isoformat()}]  # idle gap: not counted
    (d / "s1.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    cfg["projects_globs"] = ["Projects/**/STATUS.md"]
    out = timelog.scan(cfg, now=t0 + dt.timedelta(hours=2))
    assert out == {t0.astimezone().date().isoformat(): {"Search-Index": 5.0}}
    assert timelog.scan(cfg, now=t0 + dt.timedelta(hours=2)) == out  # cached: no double count


def test_write_block_keeps_other_blocks(tmp_path):
    p = tmp_path / "d.md"
    obsidian.write_schedule(p, TODAY, ["- 10:00 - 11:00 회의"])
    obsidian.write_block(p, TODAY, ["- 끝냄 1건"], "## 하루 마무리", key="shutdown", at_end=True)
    obsidian.write_block(p, TODAY, ["- 끝냄 2건"], "## 하루 마무리", key="shutdown", at_end=True)
    t = p.read_text(encoding="utf-8")
    assert "- 10:00 - 11:00 회의" in t and t.count("하루 마무리") == 1 and "끝냄 2건" in t and "끝냄 1건" not in t
    assert set(gitmerge._blocks(t)) == {"", "shutdown"}  # noqa: SLF001


def test_app_add_from_text_and_shutdown(cfg, vault):
    a = app.App("work")
    a.cfg = lambda: cfg
    r = a.todo_add({"text": "내일 보고서 #Platform !high"})
    assert r["where"] == "### Platform" and r["text"] == "보고서"
    t = next(t for t in todo.open_tasks(vault / "TODO.md") if t["title"] == "보고서")
    r = a.shutdown_write({"moves": [{"ref": t["id"], "kind": "todo", "title": "보고서", "to": "다음주 월"}]})
    assert r["ok"] and any("보고서" in line for line in r["lines"])
    assert (vault / "Journal" / "Daily" / f"{dt.date.today()}.md").read_text(encoding="utf-8").count("workboard:shutdown") == 2
    w = a.review_write({"week": "2026-11-30"})
    assert (vault / w["note"]).exists()


def _app(cfg):
    a = app.App("work")
    a.cfg = lambda: cfg
    return a


def test_rename_keeps_marks_and_subtasks(vault):
    p = vault / "TODO.md"
    ts = todo.tasks(p)
    parent = next(t for t in ts if t["title"] == "a")
    child = next(t for t in ts if t["title"] == "a1")
    assert child["parent"] == parent["id"] and parent["parent"] is None
    nid = todo.update(p, parent["id"], text="a 새 제목")
    t = next(t for t in todo.tasks(p) if t["id"] == nid)
    assert (t["title"], t["due"]) == ("a 새 제목", "2026-06-22")


def test_undo_restores_todo_and_item(cfg, vault):
    a = _app(cfg)
    h = app.handler(a)  # noqa: F841 - routes wired; call the same steps the handler does
    p = vault / "TODO.md"
    before_text = p.read_text(encoding="utf-8")
    snap = a.snap()
    a.todo_add({"text": "되돌릴 일"})
    a.record(snap, "추가")
    assert "되돌릴 일" in p.read_text(encoding="utf-8")
    assert a.undo({})["ok"] and p.read_text(encoding="utf-8") == before_text
    with store.lock():
        st = store.load(cfg=cfg)
        st["items"]["m1"] = {"id": "m1", "source": "gmail", "status": "open", "title": "메일", "url": "https://x", "meta": {}}
        store.save(st, cfg=cfg)
    snap = a.snap()
    a.item({"id": "m1", "action": "dismiss"})
    a.record(snap, "숨김")
    assert store.load(cfg=cfg)["items"]["m1"]["status"] == "dismissed"
    a.undo({})
    assert store.load(cfg=cfg)["items"]["m1"]["status"] == "open"
    r = a.to_todo({"id": "m1"})
    assert r["ok"] and "메일 " in p.read_text(encoding="utf-8") and "https://x" in p.read_text(encoding="utf-8")


def test_autostart_toggle(tmp_path, monkeypatch):
    from dopa import autostart
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    assert autostart.set(True) and autostart.enabled()
    assert "app" in (tmp_path / "xdg" / "autostart" / "dopa.desktop").read_text(encoding="utf-8")
    assert not autostart.set(False) and not autostart.enabled()


def test_old_name_dirs_and_env_still_work(tmp_path, monkeypatch):
    from dopa import config
    monkeypatch.delenv("DOPA_CONFIG")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config.config_path() == tmp_path / "dopa" / "config.json"
    (tmp_path / "workboard").mkdir()
    assert config.config_path() == tmp_path / "workboard" / "config.json"
    (tmp_path / "dopa").mkdir()
    assert config.config_path() == tmp_path / "dopa" / "config.json"
    monkeypatch.setenv("WORKBOARD_CONFIG", str(tmp_path / "x.json"))
    assert config.config_path() == tmp_path / "x.json"


def test_todo_tag_is_optional(vault):
    p = vault / "TODO.md"
    todo.add(p, "no tag")
    todo.add(p, "new name", tag="#todoist")
    todo.add(p, "old name", todoist="todoist")
    todo.add(p, "old bool", todoist=True)
    tags = {l.split(" ➕")[0][6:]: l.endswith("#todoist") for l in p.read_text(encoding="utf-8").splitlines() if "➕" in l}
    assert tags == {"no tag": False, "new name": True, "old name": True, "old bool": False}
    assert config.load()["todo_tag"] is None


def test_time_stop_words_from_config():
    projects = {"Spam-Filter": None}
    assert timelog.named("filter 봐줘", projects) == "Spam-Filter"
    stop = timelog.stop_words({"time_stop_words": ["Filter"]})
    assert timelog.named("filter 봐줘", projects, stop=stop) is None


def test_todo_tag_is_work_only(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"todo_tag": "todoist", "profiles": {"home": {"vault": "/x"}}}', encoding="utf-8")
    assert config.load(p, mode="work")["todo_tag"] == "todoist"
    assert config.load(p, mode="home")["todo_tag"] is None
