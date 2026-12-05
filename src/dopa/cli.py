"""dopa CLI: sync, status, board, setup, doctor."""
import argparse
import json
import shutil
import subprocess
import sys

from . import __version__, config, obsidian, store, sync, util


def cmd_sync(a, cfg):
    only = a.only.split(",") if a.only else list(sync.LOCAL) if a.local else None
    try:
        s = sync.run(cfg, dry=a.dry_run, only=only, quiet=a.quiet)
    except util.Busy:
        print("another sync is running: skipped")
        return 0
    return 0 if all(r.get("ok") for r in s["sources"].values()) else 1


def cmd_apply(a, cfg):
    """Read the board's checkboxes and rewrite the vault from state; no fetching."""
    try:
        sync.run(cfg, only=[], quiet=True)
    except util.Busy:
        print("another sync is running: skipped")
    return 0


def _todo_path(cfg):
    from pathlib import Path  # noqa: PLC0415
    if not cfg.get("vault"):
        raise SystemExit("vault not set: dopa setup --vault <path>")
    return Path(cfg["vault"]) / cfg["todo_note"]


def cmd_todo(a, cfg):
    from . import todo  # noqa: PLC0415
    path = _todo_path(cfg)
    today = util.now().date()
    if a.action == "add":
        q = todo.parse_quick(" ".join(a.text), sync.todo_areas(path), today)
        due = todo.parse_due(a.due) if a.due else q["due"]
        where = todo.add(path, q["text"], due, a.area or q["area"], a.url, a.priority or q["priority"],
                         inbox=cfg["todo_inbox_heading"], recur=q["recur"],
                         tag=cfg.get("todo_tag") if cfg["active_mode"] == "work" else None,
                         start=q["start"], est=q["est"], time=q["time"], someday=q["someday"])
        print(f"added: {q['text']}" + (f" · 📅 {due} ({obsidian.dday(due, today)})" if due else "")
              + (f" · 🔁 {q['recur']}" if q["recur"] else "") + f" → {where}")
        return 0
    items = todo.open_tasks(path)
    if a.action == "done":
        q = " ".join(a.text).lower()
        hits = [t for t in items if q in t["title"].lower() or t["id"] == q]
        if len(hits) != 1:
            print("more than one match, pick one:" if hits else "not found")
            for t in hits[:10]:
                print(f"  {t['id']}  {t['title']}")
            return 1
        todo.complete(path, hits[0]["id"])
        print(f"done: {hits[0]['title']}")
        return 0
    items.sort(key=lambda t: (t.get("due") or "9999", t["line"]))
    for t in items:
        if not a.all and "#someday" in t["text"]:
            continue
        d = f"{obsidian.dday(t['due'], today):>6} {t['due']}" if t.get("due") else " " * 17
        print(f"{d}  {'  ' * t['indent']}{t['title']}" + (f"  [{t['area']}]" if t.get("area") else ""))
    return 0


def cmd_app(a, cfg):
    from . import app  # noqa: PLC0415
    app.run(cfg["active_mode"], open_window=not a.no_window, port=a.port)
    return 0


def cmd_quick(a, cfg):
    from . import app  # noqa: PLC0415
    app.run(cfg["active_mode"], quick=True)
    return 0


def cmd_hotkey(a, cfg):
    from . import hotkey  # noqa: PLC0415
    if a.action == "remove":
        print("shortcut removed" if hotkey.remove() else "no shortcut registered")
        return 0
    if a.action == "show":
        print("command:", " ".join(hotkey.launcher(a.mode)), "· key:", a.key or cfg["hotkey"])
        return 0
    try:
        print("registered:", hotkey.install(a.key or cfg["hotkey"], a.mode))
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        print(e)
        return 1
    return 0


def cmd_plan(a, cfg):
    from . import planner, todo  # noqa: PLC0415
    st = store.load(cfg=cfg)
    tasks_all = todo.tasks(_todo_path(cfg)) if cfg.get("vault") else []
    for c in planner.candidates(st, [t for t in tasks_all if not t["done"]])[:a.n]:
        print(f"{c['score']:5.1f}  {c['source']:<8} {c['title'][:70]}  · {' · '.join(c['why'])}")
    return 0


def cmd_mode(a, cfg):
    if a.set:
        raw = config.load_raw()
        raw["mode"] = a.set
        config.save(config._merge(config.DEFAULTS, raw))  # noqa: SLF001
        print(f"default mode on this PC: {a.set}")
        return 0
    print(f"mode: {cfg['active_mode']} · board {cfg.get('vault')}/{cfg['board_note']}"
          + (f" · Claude login {cfg['claude_config_dir']}" if cfg.get("claude_config_dir") else ""))
    return 0


def cmd_private(a, cfg):
    from pathlib import Path  # noqa: PLC0415
    from . import private  # noqa: PLC0415
    r = private.setup(Path(a.dir) if a.dir else private.default_dir(), a.email,
                      Path(a.claude_dir) if a.claude_dir else None)
    print(f"private folder: {r['folder']}")
    print(f"personal Claude login folder: {r['claude_dir']}")
    print(f"{len(r['added'])} deny rules added for the work Claude: {r['settings']}")
    for x in r["added"]:
        print(f"  deny {x}")
    print("\nnext steps:")
    print(f"  1. log in with your personal claude.ai account: {config.env_cmd('CLAUDE_CONFIG_DIR', r['claude_dir'], 'claude auth login')}")
    print("  2. in that account's claude.ai settings, connect Gmail and Google Calendar to your personal Google account")
    print("  3. dopa --mode home sync   (make home the default: dopa mode --set home)")
    return 0


def cmd_merge_driver(a, cfg):
    from . import gitmerge  # noqa: PLC0415
    return gitmerge.driver(a.base, a.ours, a.theirs, a.path)


def cmd_status(a, cfg):
    st = store.load(cfg=cfg)
    if a.json:
        print(json.dumps(st["sync"], ensure_ascii=False, indent=1))
        return 0
    print(f"last sync: {st['sync'].get('last_run') or 'never'} on {st['sync'].get('last_run_by') or '?'}"
          f" · last full: {st['sync'].get('last_full') or 'never'}")
    for name, r in st["sync"]["sources"].items():
        print(f"  {'ok ' if r.get('ok') else 'ERR'} {name:<9} {r.get('count')!s:>4}  {r.get('at', '')[:16]}  "
              f"{r.get('error') or r.get('warning') or ''}")
    opened = [i for i in st["items"].values() if i["status"] == "open"]
    by = {}
    for i in opened:
        by[i["source"]] = by.get(i["source"], 0) + 1
    print("open:", ", ".join(f"{k} {v}" for k, v in sorted(by.items())) or "none")
    print("suggestions waiting:", sum(1 for s in st["suggestions"].values() if s["status"] == "new"))
    return 0


def cmd_board(a, cfg):
    sys.stdout.write(obsidian.render_board(store.load(cfg=cfg)))
    return 0


def cmd_setup(a, cfg):
    """Write the keys passed on the command line into the config file."""
    changed = False
    for key in ("vault", "jira_cloud", "slack_user_id"):
        v = getattr(a, key)
        if v is not None:
            cfg[key] = v
            changed = True
    if a.email:
        cfg["my_emails"] = a.email
        changed = True
    if a.lang or (changed and "lang" not in config.load_raw()):
        cfg["lang"] = a.lang or cfg.get("lang") or "en"  # else a vault with no lang would read as an old Korean install
        changed = True
    if changed:
        if cfg["active_mode"] != "work":
            raise SystemExit("setup writes the work profile; for home mode use `dopa private`")
        config.save(cfg)
    print(f"config: {config.config_path()}")
    print(json.dumps({k: cfg[k] for k in ("vault", "lang", "my_emails", "slack_user_id", "jira_cloud")},
                     ensure_ascii=False, indent=1))
    return 0


def cmd_doctor(a, cfg):
    ok = True

    def line(good, what, detail=""):
        nonlocal ok
        ok = ok and good
        print(f"  {'✓' if good else '✗'} {what}{' · ' + detail if detail else ''}")

    from pathlib import Path  # noqa: PLC0415
    line(bool(cfg.get("vault")) and Path(cfg["vault"]).is_dir(), "vault", str(cfg.get("vault")))
    line(bool(cfg.get("my_emails")), "my_emails", ", ".join(cfg.get("my_emails") or []))
    line(bool(cfg.get("slack_user_id")), "slack_user_id", str(cfg.get("slack_user_id")))
    line(bool(cfg.get("jira_cloud")), "jira_cloud", str(cfg.get("jira_cloud")))
    from . import claude  # noqa: PLC0415
    try:
        cl = claude.binary(cfg)
    except claude.ClaudeError:
        cl = None
    line(bool(cl), "claude CLI", " ".join(cl) if cl else "not found")
    if cl:
        p = subprocess.run([*cl, "auth", "status"], capture_output=True, text=True, timeout=30, check=False)
        line(p.returncode == 0, "claude login", (p.stdout or p.stderr).strip().splitlines()[0][:120] if (p.stdout or p.stderr) else "")
    gh = shutil.which("gh")
    if gh:
        p = subprocess.run([gh, "auth", "status"], capture_output=True, text=True, timeout=30, check=False)
        line(p.returncode == 0, "gh login")
    else:
        line(False, "gh CLI", "not found (GitHub source off)")
    line(bool(shutil.which("serverclaim")), "serverclaim", "optional")
    print(f"  config {config.config_path()}\n  state  {store.path(cfg)}")
    return 0 if ok else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="dopa", description="Dopa: an ADHD-friendly work board (tasks, plan, calendar, reviews) on an Obsidian vault.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--mode", "-m", choices=config.MODES, help="work or home (personal); default: this PC's mode")
    sub = p.add_subparsers(dest="cmd")  # no command = open the app
    ap = sub.add_parser("app", help="open the board app (default when no command is given)")
    ap.add_argument("--no-window", action="store_true", help="serve only; print the URL")
    ap.add_argument("--port", type=int, default=0)
    sub.add_parser("quick", help="small quick-add window (bind it to a key: dopa hotkey install)")
    hk = sub.add_parser("hotkey", help="desktop-wide shortcut for the quick-add window")
    hk.add_argument("action", choices=["install", "remove", "show"])
    hk.add_argument("--key", help="GNOME accelerator, e.g. '<Primary><Alt>space' (Windows: Ctrl+Alt+Space)")
    pl = sub.add_parser("plan", help="what to do now: open things across sources by urgency")
    pl.add_argument("-n", type=int, default=10)
    s = sub.add_parser("sync", help="fetch every source (connectors included) and write the vault")
    s.add_argument("--dry-run", action="store_true", help="fetch and merge, write nothing")
    s.add_argument("--only", help="comma list of sources")
    s.add_argument("--local", action="store_true", help="free sources only: github, projects, running")
    s.add_argument("--quiet", action="store_true", help="no desktop notification")
    st = sub.add_parser("status", help="last sync per source and open counts")
    st.add_argument("--json", action="store_true")
    sub.add_parser("board", help="print the board note")
    sub.add_parser("apply", help="apply board checkboxes and rewrite the vault, no fetching")
    td = sub.add_parser("todo", help="my own tasks in TODO.md")
    tsub = td.add_subparsers(dest="action", required=True)
    ta = tsub.add_parser("add", help="add a task; the text may hold tomorrow 3pm, #area, !high, every mon, ~30m")
    ta.add_argument("text", nargs="+")
    ta.add_argument("--due", "-d")
    ta.add_argument("--area", "-a", help="### heading in TODO.md (e.g. Work); default: inbox")
    ta.add_argument("--url")
    ta.add_argument("--priority", "-p", choices=["high", "mid", "low"])
    tl = tsub.add_parser("list", help="open tasks by due date")
    tl.add_argument("--all", action="store_true", help="include #someday")
    tdn = tsub.add_parser("done", help="tick a task (text fragment or id)")
    tdn.add_argument("text", nargs="+")
    mo = sub.add_parser("mode", help="show the active mode, or set this PC's default")
    mo.add_argument("--set", choices=config.MODES)
    pv = sub.add_parser("private", help="set up home mode: private folder + deny rules for the work Claude")
    pv.add_argument("--dir", help="private folder (default ~/dopa-private); must be outside the work vault")
    pv.add_argument("--email", action="append", help="personal address (repeat for aliases)")
    pv.add_argument("--claude-dir", help="Claude login folder for the personal account (default ~/.claude-personal)")
    md = sub.add_parser("merge-driver", help="(called by git) resolve a conflict in a Dopa vault file")
    for k in ("base", "ours", "theirs", "path"):
        md.add_argument(k)
    se = sub.add_parser("setup", help="set config keys")
    se.add_argument("--vault")
    se.add_argument("--email", action="append", help="my address (repeat for aliases)")
    se.add_argument("--slack-user-id", dest="slack_user_id")
    se.add_argument("--jira-cloud", dest="jira_cloud")
    se.add_argument("--lang", choices=["en", "ko"], help="language of the app and the notes it writes")
    sub.add_parser("doctor", help="check tools, logins and config")
    a = p.parse_args(argv)
    cfg = config.load(mode=a.mode)
    if a.cmd is None:
        a = p.parse_args([*(["--mode", a.mode] if a.mode else []), "app"])
    return {"app": cmd_app, "quick": cmd_quick, "hotkey": cmd_hotkey, "plan": cmd_plan, "sync": cmd_sync, "status": cmd_status, "board": cmd_board, "setup": cmd_setup, "doctor": cmd_doctor,
            "apply": cmd_apply, "merge-driver": cmd_merge_driver,
            "todo": cmd_todo, "mode": cmd_mode, "private": cmd_private}[a.cmd](a, cfg)


if __name__ == "__main__":
    sys.exit(main())
