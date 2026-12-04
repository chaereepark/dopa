"""One sync run: read checkboxes, fetch sources in parallel, merge, suggest, write the vault, notify."""
import contextlib
import copy
import datetime as dt
import platform
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gitmerge, i18n, merge, notify, obsidian, planner, review, store, suggest, timelog, todo, util
from .sources import calendar, github, gmail, jira, projects, running, slack

SOURCES = {"github": github, "jira": jira, "gmail": gmail, "calendar": calendar, "slack": slack,
           "projects": projects, "running": running}
CONNECTORS = ("jira", "gmail", "calendar", "slack")  # go through Claude connectors (cost tokens)
LOCAL = ("github", "projects", "running")           # free


def vault_paths(cfg: dict) -> dict | None:
    if not cfg.get("vault"):
        return None
    v = Path(cfg["vault"])
    return {"vault": v, "board": v / cfg["board_note"], "todo": v / cfg["todo_note"],
            "daily": v / cfg["daily_dir"] if cfg.get("daily_dir") else None}


def areas_default() -> list[str]:
    return i18n.t("areas_default")


def todo_areas(path: Path, parent: str | None = None) -> list[str]:
    """The ### headings of TODO.md's tasks section (inbox left out); generic ones only for an empty file."""
    if not path.exists():
        return areas_default()
    lines = path.read_text(encoding="utf-8").splitlines()
    sec = obsidian._section(lines, parent or obsidian.todo_parent(lines))  # noqa: SLF001
    if not sec:
        return areas_default()
    return [l[4:].strip() for l in lines[sec[0]:sec[1]]
            if l.startswith("### ") and "📥" not in l and "자동 수집" not in l] or areas_default()


def apply_marks(cfg: dict, st: dict, paths: dict | None, dry: bool) -> dict:
    """Checkboxes from the board note: dismiss items, adopt / ignore suggestions."""
    out = {"dismissed": [], "adopted": [], "ignored": []}
    if not paths or not paths["board"].exists():
        return out
    marks = obsidian.read_marks(paths["board"].read_text(encoding="utf-8"))
    for iid, ch in marks.items():
        if iid.startswith("todo-"):
            if ch in "xX" and not dry and todo.complete(paths["todo"], iid):
                out["dismissed"].append(iid)
            continue
        if iid in st["suggestions"]:
            s = st["suggestions"][iid]
            if s["status"] != "new" or ch == " ":
                continue
            if ch in "xX":
                if not dry:
                    todo.add(paths["todo"], s["text"], s.get("due"), s.get("area"), s.get("url"),
                             inbox=cfg["todo_inbox_heading"], tag=cfg.get("todo_tag"))
                s.update(status="adopted", decided_at=util.iso())
                out["adopted"].append(iid)
            else:
                s.update(status="ignored", decided_at=util.iso())
                out["ignored"].append(iid)
        elif ch in "xX-" and merge.dismiss(st["items"], iid):
            out["dismissed"].append(iid)
    return out


def fetch_all(cfg: dict, names: list[str]) -> dict:
    def one(name):
        t, ctx = time.time(), {}
        try:
            return name, SOURCES[name].fetch(cfg, ctx), None, time.time() - t, ctx
        except Exception as e:  # noqa: BLE001 - any failure only skips this source
            return name, None, f"{type(e).__name__}: {e}"[:300], time.time() - t, ctx
    with ThreadPoolExecutor(max_workers=len(names) or 1) as ex:
        return {n: (items, err, secs, ctx) for n, items, err, secs, ctx in ex.map(one, names)}


def run(cfg: dict, *, dry: bool = False, only: list[str] | None = None, quiet: bool = False,
        log=print) -> dict:
    now = util.now()
    paths = vault_paths(cfg)
    names = [n for n in SOURCES if cfg["sources"].get(n, True) and (only is None or n in only)]
    fetching = bool(names) or (cfg["sources"].get("suggest", True) and (only is None or "suggest" in only))
    # Only fetching runs exclude each other; state.json itself is guarded by the short edit lock, and the
    # final save merges in whatever the app or a git pull wrote during the fetch.
    with store.lock() if fetching else contextlib.nullcontext():
        with store.edit_lock():
            st = store.load(cfg=cfg)
            base = copy.deepcopy(st)
            first_run = not st["sync"].get("last_run")  # everything is "new": record, don't ping
            marks = apply_marks(cfg, st, paths, dry)
            if not dry and any(marks.values()):  # save now: a rewrite meanwhile must not apply them again
                store.save(st, cfg=cfg)
                base = copy.deepcopy(st)
        res = fetch_all(cfg, names)
        events = {"new": [], "done": [], "reopened": [], "gone": [], "suggested": []}
        gone_jobs, waits = [], []
        for name, (items, err, secs, ctx) in res.items():
            rec = {"ok": err is None, "at": util.iso(), "secs": round(secs, 1),
                   "count": len(items) if items is not None else None, "error": err}
            if ctx.get("cost_usd"):
                rec.update(cost_usd=round(ctx["cost_usd"], 4), calls=ctx.get("calls"))
            prev = st["sync"]["sources"].get(name) or {}
            if err is None and prev.get("count") and len(items) == 0 and prev["count"] >= 5:
                rec["warning"] = f"0 items (was {prev['count']})"
            st["sync"]["sources"][name] = rec
            if err is not None:
                continue
            before = {i: dict(v) for i, v in st["items"].items() if v["source"] == name} \
                if name in ("running", "gmail", "slack") else {}
            ev = merge.apply(st["items"], name, items, now)
            for k in ("new", "done", "reopened", "gone"):
                events[k] += ev[k]
            gone_jobs += [before[i] for i in ev["gone"] if i in before and before[i]["meta"].get("kind") == "job"]
            waits += review.reply_waits([before[i] for i in ev["gone"] if i in before and before[i]["status"] == "open"], now)

        for j in gone_jobs:
            s = suggest.add(st, i18n.t("check_result", t=j["title"], h=j["meta"].get("host")), kind="job",
                            area=None, frm=j["meta"].get("host"))
            if s:
                events["suggested"].append(s)

        cost = 0.0
        if cfg["sources"].get("suggest", True) and (only is None or "suggest" in only):
            fresh = [st["items"][i] for i in st["items"] if st["items"][i]["status"] == "open"]
            msgs = suggest.new_texts(st, fresh)
            rec = {"ok": True, "at": util.iso(), "count": 0, "error": None, "input": len(msgs)}
            t0 = time.time()
            try:
                areas = todo_areas(paths["todo"]) if paths else areas_default()
                todos = obsidian.existing_todos(paths["todo"]) if paths else []
                found, cost = suggest.extract(cfg, st, msgs, todos, areas)
                for f in found:
                    src = st["items"].get(f["source_id"] or "") or {}
                    s = suggest.add(st, f["text"], due=f["due"], area=f["area"], source_id=f["source_id"],
                                    url=src.get("url"), frm=(src.get("meta") or {}).get("from"))
                    if s:
                        events["suggested"].append(s)
                rec["count"] = len(found)
                for m in msgs:
                    st["seen_text"][m["key"]] = util.iso()
            except Exception as e:  # noqa: BLE001
                rec.update(ok=False, error=f"{type(e).__name__}: {e}"[:300])
            rec["cost_usd"] = round(cost, 4)
            rec["secs"] = round(time.time() - t0, 1)
            st["sync"]["sources"]["suggest"] = rec

        if names:
            try:
                timelog.record(st, cfg, gone_jobs, now)
            except OSError as e:
                log(f"  time log skipped: {e}")
        merge.prune(st["items"], int(cfg["done_keep_days"]), now)
        planner.prune_plans(st, today=now.date())
        suggest.prune(st)
        st["sync"]["last_run"] = util.iso()
        st["sync"]["last_run_by"] = platform.node()
        if only is None or set(CONNECTORS) <= set(only):
            st["sync"]["last_full"] = util.iso()
        ran = set(names) | ({"suggest"} if "suggest" in st["sync"]["sources"] and (only is None or "suggest" in only)
                             else set())
        summary = {"marks": marks, "events": {k: len(v) for k, v in events.items()},
                   "sources": {k: v for k, v in st["sync"]["sources"].items() if k in ran}, "open": sum(1 for i in st["items"].values() if i["status"] == "open")}
        if dry:
            log_summary(summary, log)
            return summary

        if paths:
            try:
                if (what := gitmerge.ensure(cfg)):
                    log(f"  vault git: set up conflict auto-resolve ({what})")
            except (OSError, subprocess.SubprocessError) as e:
                log(f"  vault git setup skipped: {e}")
        with store.edit_lock():
            st = store.with_disk(st, base, cfg)
            if paths:
                # Re-read checkboxes made while we were fetching, so writing the board does not drop them.
                late = apply_marks(cfg, st, paths, dry)
                for k in late:
                    marks[k] += late[k]
                tasks_all = todo.tasks(paths["todo"])  # read now: app edits during the fetch are on the board
                open_t = [t for t in tasks_all if not t["done"]]
                review.snapshot(st, tasks_all, now, waits)
                top = planner.candidates(st, open_t, util.now())[:5]
                util.write_atomic(paths["board"], obsidian.render_board(st, util.now(), open_t, cfg["sources"], cfg["title"], top))
                write_daily(cfg, st, paths, tasks_all)
            pings = notify.collect(st, events, str(now.date()))
            notify.deliver(st, pings, quiet=quiet or first_run)
            store.save(st, cfg=cfg)
    log_summary(summary, log)
    return summary


def write_daily(cfg: dict, st: dict, paths: dict, tasks_all: list[dict]) -> bool:
    """Today's events and planned slots into the daily note's schedule block."""
    today = util.now().date()
    if not paths.get("daily"):
        return False
    daily = paths["daily"] / f"{today}.md"
    events = obsidian.events_on(st["items"], today) if cfg["sources"].get("calendar", True) else []
    plan = planner.mark_done([dict(e) for e in planner.get_plan(st, today)], st, tasks_all, today)
    if not (daily.exists() or events or plan):
        return False
    if not plan and not st["sync"]["sources"].get("calendar", {}).get("ok"):
        return False  # calendar fetch failed and nothing planned: keep what the note has
    return obsidian.write_schedule(daily, today, obsidian.schedule_lines(events, planner.plan_lines(plan)),
                                   cfg["schedule_heading"])


def log_summary(s: dict, log=print):
    for name, r in s["sources"].items():
        state = "ok " if r.get("ok") else "ERR"
        extra = r.get("error") or r.get("warning") or ""
        cost = f" ${r['cost_usd']}" if r.get("cost_usd") else ""
        calls = f" {r['calls']} calls" if r.get("calls") else ""
        log(f"  {state} {name:<9} {r.get('count')!s:>4}  {r.get('secs', '')!s:>5}s{cost}{calls}  {extra}")
    e = s["events"]
    m = s["marks"]
    log(f"  open {s['open']} · new {e['new']} · done {e['done']} · reopened {e['reopened']} · gone {e['gone']}"
        f" · suggested {e['suggested']} · checked: dismissed {len(m['dismissed'])}, adopted {len(m['adopted'])},"
        f" ignored {len(m['ignored'])}")
