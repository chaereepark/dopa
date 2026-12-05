import json

from dopa import config, obsidian, private


def test_home_mode_profile(cfg, tmp_path, monkeypatch):
    config.save(cfg)
    home = tmp_path / "priv"
    settings = tmp_path / "claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(json.dumps({"permissions": {"deny": ["Read(//x/**)"]}, "model": "m"}), encoding="utf-8")
    monkeypatch.setattr(private, "work_settings_path", lambda work: settings)
    r = private.setup(home, ["me@home.com"], tmp_path / "cp")
    h = config.load(mode="home")
    assert h["vault"] == str(home.resolve()) and h["my_emails"] == ["me@home.com"]
    assert not h["sources"]["jira"] and h["sources"]["gmail"] and h["claude_config_dir"] == str((tmp_path / "cp").resolve())
    w = config.load(mode="work")
    assert w["vault"] == cfg["vault"] and w["sources"]["jira"]           # work profile untouched
    deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert deny[0] == "Read(//x/**)" and f"Read({private.rule_path(home)}/**)" in deny
    assert {z["key"]: z["status"] for z in r["zones"]}["claude-work"] == "ok" and h["git_sync"] is False
    private.setup(home, ["me@home.com"], tmp_path / "cp", kind="existing")
    assert json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"] == deny  # idempotent
    assert (home / "TODO.md").exists()


def test_setup_existing_needs_folder(cfg, tmp_path):
    config.save(cfg)
    import pytest
    with pytest.raises(ValueError):
        private.setup(tmp_path / "home" / "nope", None, None, kind="existing")
    with pytest.raises(ValueError):
        private.setup(tmp_path / "home" / "c", None, None, kind="clone")  # no repo picked


def test_private_folder_inside_vault_refused(cfg, vault):
    config.save(cfg)
    import pytest
    with pytest.raises(ValueError):
        private.setup(vault / "Personal", None, None)


def test_private_folder_guard(tmp_path, monkeypatch):
    import pytest
    home = tmp_path / "home" / "me"
    vault = home / "notes"
    vault.mkdir(parents=True)
    monkeypatch.setattr(private.Path, "home", classmethod(lambda cls: home))
    for bad in (vault, vault / "sub", home, home.parent, tmp_path, private.Path("/")):
        with pytest.raises(ValueError):
            private.check_folder(bad, str(vault))
    private.check_folder(home / "dopa-private", str(vault))           # sibling of the vault: fine
    private.check_folder(home / "dopa-private", None)


def test_home_board_has_no_work_sections():
    st = {"items": {}, "suggestions": {}, "sync": {}}
    src = {**config.HOME_PROFILE["sources"]}
    t = obsidian.render_board(st, todos=[], sources=src, title="개인 보드")
    assert "# 개인 보드" in t and "## 💬 답장" in t
    assert not any(h in t for h in ("## 🎫", "## 🔀", "## 📁", "## 🏃", "Jira", "PR #"))
