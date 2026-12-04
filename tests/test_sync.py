import re
import json

import pytest

from dopa import store, sync
from dopa.sources import github, jira


def nocreated(s):
    return re.sub(r" ➕ \d{4}-\d{2}-\d{2}", "", s)


def fake(monkeypatch, name, result):
    def f(cfg, ctx=None):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(sync.SOURCES[name], "fetch", f)


@pytest.fixture
def only_two(cfg):
    cfg["sources"] = {k: k in ("jira", "github") for k in cfg["sources"]}
    return cfg


def item(i, src="jira"):
    return {"id": i, "source": src, "title": i, "url": None, "due": None, "when": None, "meta": {"key": i, "role": "mine",
                                                                                                  "updated": "x"}}


def test_failed_source_never_autocloses(monkeypatch, only_two):
    cfg = only_two
    fake(monkeypatch, "jira", [item("jira-A")])
    fake(monkeypatch, "github", [item("gh-1", "github")])
    sync.run(only_two, log=lambda *_: None)
    fake(monkeypatch, "jira", RuntimeError("connector down"))
    fake(monkeypatch, "github", [])
    s = sync.run(only_two, log=lambda *_: None)
    st = store.load(cfg=cfg)
    assert st["items"]["jira-A"]["status"] == "open"
    assert st["items"]["gh-1"]["status"] == "done"
    assert not s["sources"]["jira"]["ok"] and "connector down" in s["sources"]["jira"]["error"]


def test_dry_run_writes_nothing(monkeypatch, only_two, vault):
    cfg = only_two
    fake(monkeypatch, "jira", [item("jira-A")])
    fake(monkeypatch, "github", [])
    sync.run(only_two, dry=True, log=lambda *_: None)
    assert not store.path(cfg).exists()
    assert not (vault / "업무 보드.md").exists()


def test_board_checkbox_roundtrip(monkeypatch, cfg, vault):
    cfg["sources"] = {k: k in ("gmail",) for k in cfg["sources"]}
    mail = {"id": "mail-1", "source": "gmail", "title": "hello", "url": "u", "due": None,
            "when": "2026-12-04T09:00:00+09:00", "meta": {"from": "a@b", "reply": True}}
    fake(monkeypatch, "gmail", [mail])
    sync.run(cfg, log=lambda *_: None)
    board = vault / "업무 보드.md"
    text = board.read_text(encoding="utf-8")
    assert "- [ ] ✉️ [hello](u)" in text and "%%wb:mail-1%%" in text
    board.write_text(text.replace("- [ ] ✉️", "- [x] ✉️"), encoding="utf-8")
    sync.run(cfg, log=lambda *_: None)
    assert store.load(cfg=cfg)["items"]["mail-1"]["status"] == "dismissed"
    assert "%%wb:mail-1%%" not in board.read_text(encoding="utf-8")


def test_adopt_suggestion_goes_to_todo(monkeypatch, cfg, vault):
    cfg["sources"] = {k: False for k in cfg["sources"]}
    st = store.load(cfg=cfg)
    from dopa import suggest
    s1 = suggest.add(st, "슬라이드 공유", due="2026-12-05", area="Platform", url="https://x")
    s2 = suggest.add(st, "새 일", area=None)
    s3 = suggest.add(st, "무시할 일")
    store.save(st, cfg=cfg)
    sync.run(cfg, log=lambda *_: None)
    board = vault / "업무 보드.md"
    t = board.read_text(encoding="utf-8")
    t = t.replace(f"- [ ] 슬라이드 공유", "- [x] 슬라이드 공유").replace("- [ ] 새 일", "- [x] 새 일")
    t = t.replace("- [ ] 무시할 일", "- [-] 무시할 일")
    board.write_text(t, encoding="utf-8")
    sync.run(cfg, log=lambda *_: None)
    st = store.load(cfg=cfg)
    assert st["suggestions"][s1["id"]]["status"] == "adopted"
    assert st["suggestions"][s3["id"]]["status"] == "ignored"
    todo = nocreated((vault / "TODO.md").read_text(encoding="utf-8")).splitlines()
    i = todo.index("### Platform")
    assert todo[i + 2] == "- [ ] 슬라이드 공유 📅 2026-12-05 https://x"
    j = todo.index("### 📥 자동 수집")
    assert todo[j + 1] == "- [ ] 새 일"
    assert len(todo) - 1 - todo[::-1].index("---") > j and todo[-1] == "- [x] old"
    # adopting twice never duplicates
    sync.run(cfg, log=lambda *_: None)
    assert (vault / "TODO.md").read_text(encoding="utf-8").count("슬라이드 공유") == 1


def test_lock_blocks_second_sync(cfg):
    from dopa import util
    with store.lock():
        with pytest.raises(util.Busy):
            sync.run(cfg, log=lambda *_: None)


def test_job_end_makes_suggestion(monkeypatch, cfg, isolated):
    cfg["sources"] = {k: k == "running" for k in cfg["sources"]}
    job = {"id": "run-job-gpu-1", "source": "running", "title": "sim r2", "url": None, "due": None, "when": None,
           "meta": {"kind": "job", "host": "gpu"}}
    fake(monkeypatch, "running", [job])
    sync.run(cfg, log=lambda *_: None)
    fake(monkeypatch, "running", [])
    s = sync.run(cfg, log=lambda *_: None)
    assert s["events"]["suggested"] == 1
    assert any("결과 확인: sim r2" in x["text"] for x in store.load(cfg=cfg)["suggestions"].values())
    assert any("결과 확인" in b for _, b in isolated)


def test_state_lives_in_vault(monkeypatch, cfg, vault):
    cfg["sources"] = {k: k == "jira" for k in cfg["sources"]}
    fake(monkeypatch, "jira", [item("jira-A")])
    sync.run(cfg, log=lambda *_: None)
    p = vault / ".workboard" / "state.json"
    assert p.exists() and "jira-A" in json.loads(p.read_text(encoding="utf-8"))["items"]


def test_board_todo_checkbox_completes_task(monkeypatch, cfg, vault):
    from dopa import todo
    cfg["sources"] = {k: False for k in cfg["sources"]}
    todo.add(vault / "TODO.md", "직접 할 일", "2026-12-05")
    sync.run(cfg, log=lambda *_: None)
    board = vault / "업무 보드.md"
    t = board.read_text(encoding="utf-8")
    assert "- [ ] 직접 할 일 · **D-" in t or "- [ ] 직접 할 일 · **D+" in t or "- [ ] 직접 할 일" in t
    board.write_text(t.replace("- [ ] 직접 할 일", "- [x] 직접 할 일"), encoding="utf-8")
    sync.run(cfg, log=lambda *_: None)
    assert "- [x] 직접 할 일 📅 2026-12-05 ✅" in nocreated((vault / "TODO.md").read_text(encoding="utf-8"))
