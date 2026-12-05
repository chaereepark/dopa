import datetime as dt

import pytest

from dopa import config, i18n, notify


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own config/state dir and never shows a desktop notification.
    The config says Korean, so the Korean expectations below hold; English tests write their own."""
    monkeypatch.setenv("DOPA_CONFIG", str(tmp_path / "cfg" / "config.json"))
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "config.json").write_text('{"lang": "ko"}', encoding="utf-8")
    i18n.use("ko")
    monkeypatch.setenv("DOPA_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(config, "ACTIVE_MODE", "work")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))  # ~/.claude, ~/.codex: never the real ones
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))  # Windows reads this one
    for k in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "home").mkdir()
    sent = []
    monkeypatch.setattr(notify, "send", lambda t, b: sent.append((t, b)))
    return sent


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    (v / "Journal" / "Daily").mkdir(parents=True)
    (v / "TODO.md").write_text(
        "---\ntitle: Work TODO\n---\n\n# Work TODO\n\n## 할 일\n\n> note\n\n### Research\n- [ ] a 📅 2026-06-22\n"
        "  - [ ] a1\n\n### Platform\n- [ ] b\n\n---\n\n## ✅ 최근 완료\n- [x] old\n", encoding="utf-8")
    return v


@pytest.fixture
def cfg(vault):
    c = config.load()
    c.update(vault=str(vault), my_emails=["me@x.com"], slack_user_id="UME", jira_cloud="x.atlassian.net",
             claude_config_dir=str(vault.parent / "claude-home"))
    return c


NOW = dt.datetime(2026, 12, 4, 14, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
