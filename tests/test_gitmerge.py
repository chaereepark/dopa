import json
import os
import shutil
import subprocess
import sys

import pytest

from dopa import config, gitmerge

needs_git = pytest.mark.skipif(not shutil.which("git"), reason="git not installed")


def it(iid, **kw):
    return {"id": iid, "source": "gmail", "status": "open", "last_seen": "2026-12-04T10:00:00+09:00",
            "when": "2026-12-04T09:00:00+09:00", "completed_at": None, "completed_by": None, **kw}


def test_state_merge_keeps_decision_and_union():
    base = {"items": {"m1": it("m1"), "gone": it("gone")}}
    a = {"items": {"m1": it("m1", status="dismissed", completed_at="2026-12-04T10:05:00+09:00",
                            dismissed_when="2026-12-04T09:00:00+09:00"), "a-only": it("a-only")},
         "sync": {"last_run": "2026-12-04T10:00:00+09:00"}, "suggestions": {"s": {"status": "new"}}}
    b = {"items": {"m1": it("m1", last_seen="2026-12-04T10:10:00+09:00"), "gone": it("gone"), "b-only": it("b-only")},
         "sync": {"last_run": "2026-12-04T10:10:00+09:00"},
         "suggestions": {"s": {"status": "adopted", "decided_at": "x"}}}
    out = gitmerge.merge_state(base, a, b)
    assert out["items"]["m1"]["status"] == "dismissed"          # A's checkbox survives B's later fetch
    assert out["items"]["m1"]["last_seen"].endswith("10:10:00+09:00")
    assert set(out["items"]) == {"m1", "a-only", "b-only"}       # "gone" deleted on A, untouched on B
    assert out["suggestions"]["s"]["status"] == "adopted"
    assert out["sync"]["last_run"].endswith("10:10:00+09:00")


def test_state_merge_reopens_on_newer_message():
    a = {"items": {"m1": it("m1", status="dismissed", dismissed_when="2026-12-04T09:00:00+09:00")}}
    b = {"items": {"m1": it("m1", last_seen="2026-12-04T11:00:00+09:00", when="2026-12-04T10:30:00+09:00")}}
    assert gitmerge.merge_state({}, a, b)["items"]["m1"]["status"] == "open"


def test_board_newer_wins_and_carries_ticks():
    base = "---\nupdated: 2026-12-04 10:00\n---\n- [ ] a %%wb:m1%%\n- [ ] b %%wb:m2%%\n"
    win = base.replace("- [ ] a", "- [x] a")                     # ticked on Windows, older render
    lin = base.replace("10:00", "10:30").replace("- [ ] b %%wb:m2%%", "- [ ] b %%wb:m2%%\n- [ ] c %%wb:m3%%")
    out = gitmerge.merge_board(base, lin, win)
    assert "updated: 2026-12-04 10:30" in out and "- [x] a %%wb:m1%%" in out and "%%wb:m3%%" in out


@needs_git
def test_text_merge_unions_appends_and_schedule_block():
    base = "## 할 일\n### A\n- [ ] x\n\n## 일정\n%% workboard:start %%\n- 10:00 - 11:00 m\n%% workboard:end %%\n"
    a = base.replace("- [ ] x\n", "- [ ] x\n- [ ] from linux\n")
    b = base.replace("- [ ] x\n", "- [ ] x\n- [ ] from windows\n").replace("10:00 - 11:00 m", "10:00 - 11:30 m")
    out, clean = gitmerge.merge_text(base, a, b)
    assert clean and "from linux" in out and "from windows" in out and "<<<" not in out


@needs_git
def test_text_merge_real_conflict_stays():
    out, clean = gitmerge.merge_text("- [ ] x\n", "- [ ] x edited\n", "- [ ] x changed\n")
    assert not clean and "<<<<<<< ours" in out


def test_load_state_heals_markers():
    text = '{\n<<<<<<< ours\n "items": {"a": {"id": "a", "last_seen": "1"}}\n=======\n' \
           ' "items": {"b": {"id": "b", "last_seen": "2"}}\n>>>>>>> theirs\n}\n'
    assert set(gitmerge.load_state_text(text)["items"]) == {"a", "b"}


@needs_git
def test_two_clones_pull_without_conflict(tmp_path, cfg, monkeypatch):
    """End to end: both PCs rewrite the board, state and TODO, then pull --rebase resolves through the driver."""
    def git(cwd, *a):
        r = subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=False)
        assert r.returncode == 0, f"git {a}: {r.stdout}{r.stderr}"
        return r.stdout
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    # the driver runs in a git child process: it must import this checkout and read this test's config
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(sys.path))
    config.save(cfg)
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    pcs = [tmp_path / "pc1", tmp_path / "pc2"]
    seed = pcs[0]
    git(tmp_path, "clone", "-q", str(origin), str(seed))
    board = "업무 보드.md"
    (seed / board).write_text("---\nupdated: 2026-12-04 10:00\n---\n- [ ] a %%wb:m1%%\n", encoding="utf-8")
    (seed / ".workboard").mkdir()
    (seed / ".workboard" / "state.json").write_text(json.dumps({"items": {}}), encoding="utf-8")
    (seed / "TODO.md").write_text("## 할 일\n### A\n- [ ] x\n", encoding="utf-8")
    git(seed, "add", "-A"); git(seed, "commit", "-qm", "seed"); git(seed, "push", "-q", "origin", "HEAD:main")
    git(tmp_path, "clone", "-q", str(origin), str(pcs[1]))
    gitmerge.ensure({**cfg, "vault": str(seed)})
    git(seed, "add", "-A"); git(seed, "commit", "-qm", "attrs"); git(seed, "push", "-q", "origin", "HEAD:main")
    git(pcs[1], "pull", "-q", "--rebase")
    gitmerge.ensure({**cfg, "vault": str(pcs[1])})  # second PC: attributes come with the pull, config is local

    p1, p2 = pcs
    (p1 / board).write_text("---\nupdated: 2026-12-04 11:00\n---\n- [ ] a %%wb:m1%%\n- [ ] n %%wb:m2%%\n", encoding="utf-8")
    (p1 / ".workboard" / "state.json").write_text(json.dumps({"items": {"m2": it("m2")}}), encoding="utf-8")
    (p1 / "TODO.md").write_text("## 할 일\n### A\n- [ ] x\n- [ ] linux todo\n", encoding="utf-8")
    git(p1, "commit", "-qam", "pc1"); git(p1, "push", "-q", "origin", "HEAD:main")
    (p2 / board).write_text("---\nupdated: 2026-12-04 10:00\n---\n- [x] a %%wb:m1%%\n", encoding="utf-8")
    (p2 / ".workboard" / "state.json").write_text(json.dumps({"items": {"m9": it("m9")}}), encoding="utf-8")
    (p2 / "TODO.md").write_text("## 할 일\n### A\n- [ ] x\n- [ ] windows todo\n", encoding="utf-8")
    git(p2, "commit", "-qam", "pc2")
    git(p2, "pull", "-q", "--rebase")  # raises if any conflict is left

    b = (p2 / board).read_text(encoding="utf-8")
    assert "updated: 2026-12-04 11:00" in b and "- [x] a %%wb:m1%%" in b and "%%wb:m2%%" in b
    assert set(json.loads((p2 / ".workboard" / "state.json").read_text(encoding="utf-8"))["items"]) == {"m2", "m9"}
    t = (p2 / "TODO.md").read_text(encoding="utf-8")
    assert "linux todo" in t and "windows todo" in t


def test_merge_file_failure_keeps_ours():
    from dopa.gitmerge import merge_text
    base = "a\n\x00b\n"
    text, clean = merge_text(base, base + "ours\n", base + "theirs\n")
    assert not clean and text == base + "ours\n"
