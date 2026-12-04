from conftest import NOW
from dopa import merge


def jira(key, **kw):
    return {"id": f"jira-{key}", "source": "jira", "title": key, "url": None, "due": None, "when": None,
            "meta": {"key": key}, **kw}


def test_new_then_gone_autocloses_and_reopens():
    items = {}
    ev = merge.apply(items, "jira", [jira("A"), jira("B")], NOW)
    assert sorted(ev["new"]) == ["jira-A", "jira-B"]
    ev = merge.apply(items, "jira", [jira("A")], NOW)
    assert ev["done"] == ["jira-B"] and items["jira-B"]["completed_by"] == "auto"
    ev = merge.apply(items, "jira", [jira("A"), jira("B")], NOW)
    assert ev["reopened"] == ["jira-B"] and items["jira-B"]["status"] == "open"


def test_other_sources_untouched():
    items = {}
    merge.apply(items, "jira", [jira("A")], NOW)
    merge.apply(items, "github", [], NOW)
    assert items["jira-A"]["status"] == "open"


def test_mail_dismiss_and_reopen_on_newer_message():
    m = {"id": "mail-1", "source": "gmail", "title": "t", "when": "2026-12-01T10:00:00+09:00", "meta": {}}
    items = {}
    merge.apply(items, "gmail", [m], NOW)
    assert merge.dismiss(items, "mail-1", NOW)
    merge.apply(items, "gmail", [m], NOW)
    assert items["mail-1"]["status"] == "dismissed"
    ev = merge.apply(items, "gmail", [{**m, "when": "2026-12-02T10:00:00+09:00"}], NOW)
    assert ev["reopened"] == ["mail-1"] and items["mail-1"]["status"] == "open"
    merge.apply(items, "gmail", [], NOW)
    assert "mail-1" not in items  # answered / read: deleted, never "done"


def test_calendar_end_and_cancel():
    past = {"id": "cal-1", "source": "calendar", "title": "p", "start": "2026-12-04T10:00:00+09:00",
            "end": "2026-12-04T11:00:00+09:00", "meta": {}}
    later = {**past, "id": "cal-2", "start": "2026-12-04T16:00:00+09:00", "end": "2026-12-04T17:00:00+09:00"}
    items = {}
    merge.apply(items, "calendar", [past, later], NOW)
    assert items["cal-1"]["status"] == "done" and items["cal-2"]["status"] == "open"
    merge.apply(items, "calendar", [past], NOW)
    assert "cal-2" not in items and items["cal-1"]["status"] == "done"


def test_github_unknown_merge_keeps_last_known():
    pr = {"id": "gh-1", "source": "github", "title": "t", "meta": {"merge": "CLEAN"}}
    items = {}
    merge.apply(items, "github", [pr], NOW)
    merge.apply(items, "github", [{**pr, "meta": {"merge": "UNKNOWN"}}], NOW)
    assert items["gh-1"]["meta"]["merge"] == "CLEAN"
