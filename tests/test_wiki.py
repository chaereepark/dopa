"""The vault as an LLM wiki: project pages by name or alias, notes that tag or link a project, links in wrap-ups."""
from dopa import projchat, review, wiki


def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_front_reads_inline_block_and_links():
    fm = wiki.front('---\naliases: [Importer, "imp v2"]\ntags:\n  - "#work"\n  - "[[Docs Site]]"\ntitle: X\n---\nbody')
    assert fm == {"aliases": ["Importer", "imp v2"], "tags": ["work", "Docs Site"], "title": ["X"]}
    assert wiki.front("no front matter") == {}


def test_pages_by_name_alias_and_unique_stem(tmp_path):
    _w(tmp_path / "wiki/projects/Importer-v2.md", "# importer\n")
    _w(tmp_path / "wiki/apigw.md", "---\naliases: [api-gateway]\n---\n")
    _w(tmp_path / "a/notes.md", "x"); _w(tmp_path / "b/notes.md", "---\ntitle: Notes Proj\n---\n")
    got = wiki.pages(tmp_path, ["Importer-v2", "api-gateway", "Notes Proj", "nothing"])
    assert got == {"Importer-v2": "Importer-v2", "api-gateway": "apigw", "Notes Proj": "b/notes"}
    assert wiki.link("Importer-v2", got) == "[[Importer-v2]]" and wiki.link("api-gateway", got) == "[[apigw|api-gateway]]"
    assert wiki.link("nothing", got) == "nothing"


def test_find_notes_uses_tags_and_backlinks(tmp_path):
    _w(tmp_path / "wiki/Importer-v2.md", "page")
    _w(tmp_path / "log/meeting.md", "talked about [[Importer-v2|the importer]]")
    _w(tmp_path / "log/tagged.md", "---\nproject: Importer-v2\n---\n")
    _w(tmp_path / "log/other.md", "unrelated")
    got = projchat.find_notes(tmp_path, "Importer-v2")
    assert got[0] == "wiki/Importer-v2.md" and set(got) == {"wiki/Importer-v2.md", "log/meeting.md", "log/tagged.md"}


def test_wrapup_lines_link_project_pages():
    s = {"done_todos": [{"title": "a", "area": "Importer-v2"}, {"title": "b", "area": "Misc"}], "done_items": [],
         "plan": [], "left": [], "meetings": []}
    L = review.shutdown_lines(s, [], {"Importer-v2": "Importer-v2"})
    assert "\t- ✅ a (project: [[Importer-v2]])" in L and "\t- ✅ b (project: Misc)" in L


def test_wrapup_writes_page_links(cfg, vault, monkeypatch):
    from dopa import app as app_mod, todo
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    a = app_mod.App()
    t = next(t for t in todo.tasks(vault / "TODO.md") if not t["done"] and t.get("area"))
    _w(vault / "Projects" / f"{t['area']}.md", "# page\n")
    a.todo_done({"id": t["id"]})
    r = a.shutdown_write({"day_type": "steady", "moves": []})
    note = next((vault / "Journal" / "Daily").glob("*.md")).read_text(encoding="utf-8")
    assert f"[[{t['area']}]]" in "\n".join(r["lines"]) and f'dopa_project_pages: ["[[{t["area"]}]]"]' in note
