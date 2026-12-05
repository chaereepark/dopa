"""Projects (### headings), sections (#### headings) and their metadata in state.json."""
import datetime as dt

import pytest

from dopa import app, gitmerge, merge3, mobile, store, sync, todo

NOTE = """# TODO

## 할 일

### 📥 자동 수집
- [ ] inbox one

### Research
- [ ] loose 📅 2026-12-10
#### Reading
- [ ] paper A 🔁 every week 📅 2026-12-07
  - [ ] skim abstract
    note under the subtask
- [x] paper B ✅ 2026-12-01
#### Writing
- [ ] draft

### Platform
- [ ] b

---

## ✅ 최근 완료
- [x] old
"""


@pytest.fixture
def note(tmp_path):
    p = tmp_path / "TODO.md"
    p.write_text(NOTE, encoding="utf-8")
    return p


def by_title(p, title):
    return next(t for t in todo.tasks(p) if t["title"] == title)


def test_tasks_carry_section(note):
    assert by_title(note, "loose")["section"] is None
    assert (by_title(note, "paper A")["area"], by_title(note, "paper A")["section"]) == ("Research", "Reading")
    assert by_title(note, "skim abstract")["section"] == "Reading"
    assert by_title(note, "draft")["section"] == "Writing"
    assert by_title(note, "b")["section"] is None and by_title(note, "old")["section"] is None
    assert sync.todo_areas(note) == ["Research", "Platform"]  # the area list the other pages use is unchanged


def test_projects_list_counts_sections(note):
    ps = todo.projects(note)
    assert [p["name"] for p in ps] == ["Research", "Platform"]
    r = ps[0]
    assert (r["open"], r["done"]) == (4, 1)
    assert r["sections"] == [{"name": "Reading", "open": 2, "done": 1}, {"name": "Writing", "open": 1, "done": 0}]


def test_project_add_rename_and_errors(note):
    todo.project_add(note, "  New   one ")
    assert [p["name"] for p in todo.projects(note)][-1] == "New one"
    text = note.read_text(encoding="utf-8")
    assert "\n\n### New one\n" in text and text.index("### New one") < text.index("## ✅ 최근 완료")
    with pytest.raises(ValueError):
        todo.project_add(note, "research")  # same name, other case
    with pytest.raises(ValueError):
        todo.project_add(note, "# bad")
    todo.project_rename(note, "Research", "Study")
    assert by_title(note, "paper A")["area"] == "Study" and "### Research" not in note.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        todo.project_rename(note, "Study", "Platform")
    with pytest.raises(ValueError):
        todo.project_rename(note, "Nope", "X")


def test_project_delete_empty_or_move_to_inbox(note):
    todo.project_add(note, "Empty")
    assert todo.project_delete(note, "Empty") == 0
    assert "### Empty" not in note.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        todo.project_delete(note, "Research")  # has tasks: needs the confirm
    ids = {t["id"] for t in todo.tasks(note) if t["area"] == "Research"}
    assert todo.project_delete(note, "Research", move=True, inbox="### 📥 자동 수집") == 5
    after = {t["id"]: t for t in todo.tasks(note)}
    assert ids <= set(after) and all(after[i]["area"] == "📥 자동 수집" for i in ids)
    assert after[by_title(note, "skim abstract")["id"]]["parent"] == by_title(note, "paper A")["id"]
    text = note.read_text(encoding="utf-8")
    assert "#### Reading" not in text and "### Research" not in text and "    note under the subtask" in text


def test_sections_add_rename_delete(note):
    todo.section_add(note, "Platform", "Backlog")
    assert todo.projects(note)[1]["sections"] == [{"name": "Backlog", "open": 0, "done": 0}]
    with pytest.raises(ValueError):
        todo.section_add(note, "Platform", "Backlog")
    todo.section_rename(note, "Research", "Writing", "Drafts")
    assert by_title(note, "draft")["section"] == "Drafts"
    assert todo.section_delete(note, "Research", "Reading") == 3
    pa = by_title(note, "paper A")
    assert (pa["area"], pa["section"]) == ("Research", None)
    assert by_title(note, "skim abstract")["parent"] == pa["id"]
    assert [s["name"] for s in todo.projects(note)[0]["sections"]] == ["Drafts"]
    with pytest.raises(ValueError):
        todo.section_delete(note, "Research", "Reading")


def test_add_into_project_section(note):
    where = todo.add(note, "new in writing", area="Research", section="Writing", today=dt.date(2026, 12, 5))
    assert where == "### Research / Writing"
    t = by_title(note, "new in writing")
    assert (t["area"], t["section"]) == ("Research", "Writing")
    assert todo.add(note, "plain", area="Platform", today=dt.date(2026, 12, 5)) == "### Platform"
    with pytest.raises(ValueError):
        todo.add(note, "x", area="Research", section="Nope")


def test_move_keeps_children_recurrence_and_id(note):
    pa = by_title(note, "paper A")
    kids = [t["id"] for t in todo.tasks(note) if t["parent"] == pa["id"]]
    assert todo.move(note, pa["id"], "Platform", None) == "### Platform"
    moved = by_title(note, "paper A")
    assert moved["id"] == pa["id"] and moved["recur"] == "every week" and moved["area"] == "Platform"
    assert [t["id"] for t in todo.tasks(note) if t["parent"] == moved["id"]] == kids
    assert "    note under the subtask" in note.read_text(encoding="utf-8")
    # a subtask on its own becomes a top-level task in the target section
    sk = by_title(note, "skim abstract")
    todo.move(note, sk["id"], "Research", "Writing")
    sk2 = by_title(note, "skim abstract")
    assert (sk2["area"], sk2["section"], sk2["parent"], sk2["indent"]) == ("Research", "Writing", None, 0)
    # to the inbox
    todo.move(note, by_title(note, "b")["id"], None, None, inbox="### 📥 자동 수집")
    assert by_title(note, "b")["area"] == "📥 자동 수집"
    before = note.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        todo.move(note, by_title(note, "draft")["id"], "Research", "Nope")
    assert note.read_text(encoding="utf-8") == before  # a bad target writes nothing
    assert todo.move(note, "todo-nope", "Research") is None


def test_move_into_empty_project_before_its_sections(note):
    todo.section_add(note, "Platform", "Later")
    todo.move(note, by_title(note, "draft")["id"], "Platform", None)
    text = note.read_text(encoding="utf-8")
    assert text.index("- [ ] draft") < text.index("#### Later")
    assert by_title(note, "draft")["section"] is None


def _app(cfg):
    a = app.App("work")
    a.cfg = lambda: cfg
    return a


def test_api_project_ops_meta_and_undo(cfg, vault):
    a = _app(cfg)
    p = vault / "TODO.md"
    assert a.project_op({"op": "add", "name": "Home", "color": "sky", "emoji": "🏠"})["name"] == "Home"
    v = {x["name"]: x for x in a.view()["projects"]}
    assert v["Home"]["color"] == "sky" and v["Home"]["emoji"] == "🏠" and v["Home"]["open"] == 0
    a.project_op({"op": "rename", "name": "Home", "new": "House"})
    st = store.load(cfg=cfg)
    assert "Home" not in st["projects"] and st["projects"]["House"]["emoji"] == "🏠"
    a.project_op({"op": "meta", "name": "House", "archived": True, "color": "coral"})
    assert store.load(cfg=cfg)["projects"]["House"]["archived"] is True
    a.project_op({"op": "reorder", "names": ["Platform", "House", "Research"]})
    assert [x["name"] for x in a.view()["projects"]] == ["Platform", "House", "Research"]
    a.section_op({"op": "add", "project": "House", "name": "Kitchen"})
    r = a.todo_add({"text": "fix tap", "area": "House", "section": "Kitchen"})
    assert r["where"] == "### House / Kitchen"
    tid = next(t["id"] for t in todo.tasks(p) if t["title"] == "fix tap")
    snap = a.snap()
    assert a.todo_move({"id": tid, "project": "Research"})["where"] == "### Research"
    a.record(snap, "move")
    assert next(t for t in todo.tasks(p) if t["id"] == tid)["area"] == "Research"
    assert a.undo({})["ok"] and next(t for t in todo.tasks(p) if t["id"] == tid)["section"] == "Kitchen"
    with pytest.raises(ValueError):
        a.project_op({"op": "delete", "name": "House"})
    snap = a.snap()
    assert a.project_op({"op": "delete", "name": "House", "move": True})["moved"] == 1
    a.record(snap, "delete")
    assert "House" not in store.load(cfg=cfg)["projects"]
    assert a.undo({})["ok"] and store.load(cfg=cfg)["projects"]["House"]["color"] == "coral"
    assert "### House" in p.read_text(encoding="utf-8")
    with pytest.raises(ValueError):
        a.todo_move({"id": "todo-gone", "project": "Research"})
    with pytest.raises(ValueError):
        a.project_op({"op": "meta", "name": "Nope", "color": "sky"})


def test_view_lists_done_items_and_inbox(cfg, vault):
    a = _app(cfg)
    a.todo_add({"text": "x", "area": "Platform"})
    tid = next(t["id"] for t in todo.tasks(vault / "TODO.md") if t["title"] == "x")
    a.todo_done({"id": tid})
    v = a.view()
    plat = next(x for x in v["projects"] if x["name"] == "Platform")
    assert plat["done"] == 1 and plat["done_items"][0]["title"] == "x"
    assert v["inbox"] == "📥 자동 수집"
    assert all(t["section"] is None for t in v["todos"])


def test_state_merge_keeps_project_meta_from_both_sides():
    base = {"projects": {"A": {"color": "sky", "at": "1"}, "Gone": {"color": "lav", "at": "1"}}}
    mine = {"projects": {"A": {"color": "coral", "at": "3"}, "Gone": {"color": "lav", "at": "1"}}}
    theirs = {"projects": {"A": {"color": "mint", "at": "2"}, "B": {"emoji": "📚", "at": "2"}}}
    out = gitmerge.merge_state(base, mine, theirs)["projects"]
    assert out == {"A": {"color": "coral", "at": "3"}, "B": {"emoji": "📚", "at": "2"}}  # Gone deleted on their side
    assert store.merge3(base, mine, theirs)["projects"] == out
    text, clean = mobile.merge(".workboard/state.json", '{"projects": {}}', '{"projects": {"A": {"at": "1"}}}',
                               '{"projects": {"B": {"at": "1"}}}')
    assert clean and '"A"' in text and '"B"' in text


def test_todo_merge_with_sections():
    base = NOTE
    a = NOTE.replace("#### Writing\n- [ ] draft\n", "#### Writing\n- [ ] draft\n- [ ] draft 2\n")
    b = NOTE.replace("### Platform\n- [ ] b\n", "### Platform\n- [ ] b\n\n#### Later\n- [ ] c\n")
    out, clean = gitmerge.merge_text(base, a, b)
    assert clean and "- [ ] draft 2" in out and "#### Later\n- [ ] c" in out
    out2, n = merge3.merge(base, a, b)
    assert n == 0 and out2 == out
