import json
import subprocess
import tomllib
from pathlib import Path

import pytest

from dopa import config, ghlogin, homegit, private, zones


@pytest.fixture
def hv(tmp_path):
    v = tmp_path / "home" / "notes"
    for d in ("Shared/Recipes", "Shared/Secret-plans", "Secret", "Projects/A", "일기"):
        (v / d).mkdir(parents=True)
    (v / "TODO.md").write_text("x", encoding="utf-8")
    (v / "Projects" / "a.md").write_text("x", encoding="utf-8")
    return v


def _cfgs(tmp_path, hv):
    work = {"vault": str(tmp_path / "home" / "work"), "claude_config_dir": None, "codex_home": None}
    Path(work["vault"]).mkdir(parents=True, exist_ok=True)
    home = {"vault": str(hv), "claude_config_dir": str(tmp_path / "home" / ".claude-personal"),
            "codex_home": str(tmp_path / "home" / ".codex-personal")}
    return work, home


def test_zone_inherits_parent():
    f = {"Shared": "shared", "Shared/Secret-plans": "secret"}
    assert zones.zone_of("Shared/Recipes/x", f) == "shared"
    assert zones.zone_of("Shared/Secret-plans/y", f) == "secret"
    assert zones.zone_of("Projects", f) == "personal"


def test_suggest_by_name(hv):
    s = zones.suggest(hv)
    assert s["Secret"] == "secret" and s["일기"] == "secret" and s["Shared"] == "shared"
    assert "Projects" not in s
    zones.save(hv, {"folders": {"Shared": "shared"}})
    assert "Shared" not in zones.suggest(hv)


def test_expand_carves_out_shared(hv):
    got = {p.relative_to(hv).as_posix() for p in zones.expand(hv, [hv / "Shared" / "Recipes"])}
    assert got == {"Secret", "Projects", "일기", "TODO.md", "Shared/Secret-plans"}
    (hv / ".git").mkdir()
    assert hv / ".git" in zones.expand(hv, [hv / "Shared"])                    # history holds every file


def test_claude_rules_switch_off_and_on(tmp_path, hv):
    work, home = _cfgs(tmp_path, hv)
    zones.save(hv, {"folders": {"Shared": "shared", "Shared/Secret-plans": "secret", "Secret": "secret"}})
    settings = Path.home() / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"permissions": {"deny": ["Read(//mine/**)"]}}), encoding="utf-8")
    zones.apply(work, home)
    deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    r = lambda p: private.rule_path(p)  # noqa: E731
    assert deny[0] == "Read(//mine/**)"
    assert f"Read({r(hv / 'Projects')}/**)" in deny and f"Read({r(hv / 'TODO.md')})" in deny
    assert not any(r(hv / "Shared" / "Recipes") in x for x in deny)            # shared stays readable
    assert f"Read({r(hv / 'Shared' / 'Secret-plans')}/**)" in deny             # secret inside shared: denied
    assert f"Read({r(config.mode_dir('home'))}/**)" in deny                     # tokens and keys
    assert f"Read({r(Path(home['claude_config_dir']))}/**)" in deny
    # switch on: only secrets and the home side stay denied; the user's own rule is never touched
    zones.save(hv, {"work_reads_personal": True})
    zones.apply(work, home)
    deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert "Read(//mine/**)" in deny and not any(r(hv / "Projects") in x for x in deny)
    assert f"Read({r(hv / 'Secret')}/**)" in deny
    (hv / ".git").mkdir()
    zones.apply(work, home)
    assert f"Read({r(hv / '.git')}/**)" in json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    # home Claude: never the work vault or the work state
    hs = json.loads((Path(home["claude_config_dir"]) / "settings.json").read_text(encoding="utf-8"))["permissions"]["deny"]
    assert f"Read({r(Path(work['vault']))}/**)" in hs and f"Read({r(config.state_dir())}/**)" in hs
    assert f"Read({r(hv / 'Secret')}/**)" in hs and not any(r(hv / "Projects") in x for x in hs)


def test_legacy_private_rules_are_owned(tmp_path, hv):
    work, home = _cfgs(tmp_path, hv)
    settings = Path.home() / ".claude" / "settings.json"
    settings.parent.mkdir(parents=True)
    legacy = private.deny_rules([hv, Path(home["claude_config_dir"])])
    settings.write_text(json.dumps({"permissions": {"deny": legacy}}), encoding="utf-8")
    zones.save(hv, {"work_reads_personal": True})
    zones.apply(work, home)
    deny = json.loads(settings.read_text(encoding="utf-8"))["permissions"]["deny"]
    assert f"Read({private.rule_path(hv)}/**)" not in deny                      # the switch can open it


def test_codex_block(tmp_path, hv):
    work, home = _cfgs(tmp_path, hv)
    cx = Path.home() / ".codex" / "config.toml"
    cx.parent.mkdir(parents=True)
    cx.write_text('model = "x"\n\n[mcp_servers.a]\ncommand = "a"\n', encoding="utf-8")
    zones.save(hv, {"folders": {"Shared": "shared", "Secret": "secret"}})
    zones.apply(work, home)
    t = tomllib.loads(cx.read_text(encoding="utf-8"))
    assert t["default_permissions"] == "dopa" and t["model"] == "x" and t["mcp_servers"]["a"]["command"] == "a"
    fs = t["permissions"]["dopa"]["filesystem"]
    assert fs[(hv / "Projects").resolve().as_posix()] == "deny" and fs[(hv / "Secret").resolve().as_posix()] == "deny"
    assert hv.resolve().as_posix() not in fs and not any("Shared" in k for k in fs)  # no re-open needed
    first = cx.read_text(encoding="utf-8")
    zones.apply(work, home)
    assert cx.read_text(encoding="utf-8") == first                              # idempotent
    hx = tomllib.loads((Path(home["codex_home"]) / "config.toml").read_text(encoding="utf-8"))
    assert hx["permissions"]["dopa"]["filesystem"][Path(work["vault"]).resolve().as_posix()] == "deny"
    # home mode gone: Dopa's lines leave, the user's stay
    zones.apply(work, {**home, "vault": None})
    assert cx.read_text(encoding="utf-8") == 'model = "x"\n\n[mcp_servers.a]\ncommand = "a"\n'


def test_codex_user_sandbox_mode_skipped(tmp_path, hv):
    work, home = _cfgs(tmp_path, hv)
    cx = Path.home() / ".codex" / "config.toml"
    cx.parent.mkdir(parents=True)
    cx.write_text('sandbox_mode = "workspace-write"\n', encoding="utf-8")
    r = {x["key"]: x for x in zones.apply(work, home)}
    assert r["codex-work"]["status"] == "skipped" and r["codex-work"]["reason"] == "sandbox_mode"
    assert cx.read_text(encoding="utf-8") == 'sandbox_mode = "workspace-write"\n'


def test_untouched_codex_config_without_home(tmp_path):
    cx = Path.home() / ".codex" / "config.toml"
    cx.parent.mkdir(parents=True)
    cx.write_text("model = 'y'", encoding="utf-8")                               # no trailing newline
    zones.apply({"vault": None}, {"vault": None})
    assert cx.read_text(encoding="utf-8") == "model = 'y'"


def test_git_env_keeps_token_out_of_config():
    env = ghlogin.git_env("tok123")
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    assert "tok123" not in env["GIT_CONFIG_VALUE_0"] and env["GIT_TERMINAL_PROMPT"] == "0"


def test_clone_and_sync_with_local_remote(tmp_path, monkeypatch):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True)
    (seed / "a.md").write_text("a", encoding="utf-8")
    g = ["git", "-C", str(seed), "-c", "user.name=t", "-c", "user.email=t@e"]
    subprocess.run([*g, "add", "-A"], check=True)
    subprocess.run([*g, "commit", "-qm", "seed"], check=True)
    subprocess.run([*g, "push", "-q", str(remote), "main"], check=True)
    real = homegit._git  # noqa: SLF001
    monkeypatch.setattr(homegit, "_git", lambda args, cwd=None, tok=None, timeout=120: real(
        [str(remote) if a == "https://github.com/me/notes.git" else a for a in args], cwd, tok, timeout))
    monkeypatch.setattr(ghlogin, "token", lambda: "t")
    monkeypatch.setattr(ghlogin, "account", lambda: "me")
    dst = homegit.clone("me/notes", tmp_path / "home" / "notes")
    assert (dst / "a.md").exists()
    assert subprocess.run(["git", "-C", str(dst), "config", "user.email"], capture_output=True, text=True).stdout.strip() \
        == "me@users.noreply.github.com"
    (dst / "b.md").write_text("b", encoding="utf-8")
    assert homegit.sync(dst, log=lambda *_: None) is True
    assert "b.md" in subprocess.run(["git", "-C", str(remote), "ls-tree", "--name-only", "main"],
                                    capture_output=True, text=True).stdout
    with pytest.raises(ValueError):
        homegit.clone("me/notes", dst)                                         # not empty


def test_startup_never_applies_first(tmp_path, hv, cfg):
    from dopa import app as appmod
    work, home = _cfgs(tmp_path, hv)
    config.save(cfg)
    config.save_profile("home", {"vault": str(hv)})
    appmod.App._zones_quiet()                                                  # an update must not start editing configs
    assert not (Path.home() / ".claude" / "settings.json").exists() and not zones.applied_before()
    zones.apply(work, home)
    assert zones.applied_before()


def test_zones_api_keeps_applied_list(tmp_path, hv, cfg):
    from dopa import app as appmod
    config.save(cfg)
    config.save_profile("home", {"vault": str(hv)})
    a = appmod.App.__new__(appmod.App)
    a.lang = "ko"
    r = a.zones_save({"folders": {"Secret": "secret"}})
    assert isinstance(r["applied"], list) and len(r["applied"]) == 4 and r["applied_once"] is True


def test_browse_lists_folders_and_finds_notes(tmp_path, cfg):
    home = Path.home()
    (home / "Notes" / ".obsidian").mkdir(parents=True)
    (home / "Notes" / "Diary").mkdir()
    (home / "code" / "work-vault").mkdir(parents=True)
    (home / ".hidden").mkdir()
    r = private.browse(None, str(home / "code" / "work-vault"))
    names = [d["name"] for d in r["dirs"]]
    assert "Notes" in names and ".hidden" not in names and r["path"] == str(home.resolve())
    assert [d["path"] for d in r["found"]] == [str((home / "Notes").resolve())]
    sub = private.browse(str(home / "code"), str(home / "code" / "work-vault"))
    assert sub["dirs"][0]["work"] is True and sub["parent"] == str(home.resolve())
    assert private.browse(str(home / "gone" / "x"), None)["path"] == str(home.resolve())  # nearest folder that exists


def test_zones_save_refuses_paths_outside(tmp_path, hv, cfg):
    from dopa import app as appmod
    config.save(cfg)
    config.save_profile("home", {"vault": str(hv)})
    a = appmod.App.__new__(appmod.App)
    a.lang = "ko"
    with pytest.raises(ValueError):
        a.zones_save({"folders": {"../outside": "shared"}})
    v = a.zones_save({"folders": {"Projects": "secret"}})
    t = {f["rel"]: f for f in v["tree"]}
    assert t["Projects"]["kids"] and t["Projects/A"]["zone"] == "secret" and not t["Projects/A"]["own"]


def test_env_cmd_fits_the_shell():
    assert config.env_cmd("CODEX_HOME", "/home/me/.codex-personal", "codex login", win=False) \
        == "CODEX_HOME=/home/me/.codex-personal codex login"
    assert config.env_cmd("X", "/a b", "c", win=False) == "X='/a b' c"
    w = config.env_cmd("CLAUDE_CONFIG_DIR", r"C:\Users\me\.claude-personal", "claude auth login", win=True)
    assert w == r"$env:CLAUDE_CONFIG_DIR='C:\Users\me\.claude-personal'; claude auth login; Remove-Item Env:CLAUDE_CONFIG_DIR"


def test_login_window_runs_known_commands(tmp_path, hv, cfg, monkeypatch):
    from dopa import app as appmod, term
    work, home = _cfgs(tmp_path, hv)
    c = appmod.App.login_cmds({**work, "codex_home": None}, home)
    assert c["gh-work"] == "gh auth login" and c["codex-work"] == "codex login"
    assert c["claude-home"].endswith("claude auth login") and ".claude-personal" in c["claude-home"]
    assert "claude-home" not in appmod.App.login_cmds(work, {**home, "vault": None})
    assert term.argv("x", "win32")[:2] == ["powershell.exe", "-NoExit"]
    assert term.argv("x", "linux", which=lambda n: n == "xterm")[:3] == ["xterm", "-e", "bash"]
    assert term.argv("x", "linux", which=lambda n: None) is None
    config.save(cfg)
    a = appmod.App.__new__(appmod.App)
    a.lang = "ko"
    ran = []
    monkeypatch.setattr(term, "open_cmd", lambda cmd: ran.append(cmd) or True)
    assert a.login_term({"which": "gh-work"}) == {"ok": True, "opened": True} and ran == ["gh auth login"]
    with pytest.raises(ValueError):
        a.login_term({"which": "rm -rf /"})
