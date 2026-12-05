"""The desktop app: a local server on 127.0.0.1 plus a Chrome / Edge window in app mode (no browser chrome).

Every request carries a per-launch token, so other local programs and web pages cannot drive the API.
The window URL carries only a one-time nonce (Chrome's argv is readable by other local users); the page
trades it for the token once via /api/hello.
The server exits shortly after the window closes (the page sends a heartbeat).
"""
import contextlib
import datetime as dt
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, breakdown, capture, config, ghlogin, gitinfo, holidays, merge, mobile, notify, obsidian, planner, prefs, projchat, review, store, sync, todo, util, wiki, xp
from .i18n import t as _t

WEB = Path(__file__).with_name("web")


# state outside items / suggestions that undoable actions change (the day plan, weekly review marks)
UNDO_KEYS = ("plan", "reviews", "projects", "xp", "promises")

def _handled_recently(it: dict, now: dt.datetime, days: int = 14) -> bool:
    """A message marked Handled in the last two weeks: the Mail and Slack pages list it, with Undo."""
    if it["status"] != "dismissed" or it["source"] not in ("gmail", "slack") or not it.get("completed_at"):
        return False
    try:
        return (now - dt.datetime.fromisoformat(it["completed_at"])).days < days
    except (TypeError, ValueError):
        return False


class App:
    def __init__(self, mode: str | None = None):
        self.mode = config.ACTIVE_MODE = mode or config.load()["mode"]
        self.lang = config.load()["lang"]  # fixed for this run: a change in Settings applies on the next start
        self.token = secrets.token_urlsafe(24)
        self.job = {"running": False, "log": [], "error": None, "finished": None}
        self.last_beat = time.time()
        self.lock = threading.Lock()
        self.undo_rec = None
        self.started = False
        self.ui_lock = threading.Lock()
        self.nonces: dict[str, float] = {}  # one-time window nonce -> expiry
        self.nonce_lock = threading.Lock()
        self.pusher = mobile.Pusher(self.cfg) if mobile.enabled() else None
        self.relay = False  # desktop server: answer the phone's AI jobs (set by run())
        self.relay_busy, self.ai_peek, self.ai_head = False, 0.0, None
        self.port = 0  # set by whoever starts the server (the ChatGPT sign-in redirect comes back to it)

    # ---- window nonces ----
    NONCE_TTL = 300

    def new_nonce(self) -> str:
        n = secrets.token_urlsafe(18)
        with self.nonce_lock:
            now = time.time()
            self.nonces = {k: v for k, v in self.nonces.items() if v > now}
            self.nonces[n] = now + self.NONCE_TTL
        return n

    def hello(self, b: dict) -> dict | None:
        """A window's nonce, once, for the session token."""
        with self.nonce_lock:
            exp = self.nonces.pop(str(b.get("nonce") or ""), 0)
        return {"ok": True, "token": self.token} if exp > time.time() else None

    # ---- undo: TODO.md text and the state entries one action changed ----
    def snap(self):
        cfg = self.cfg()
        paths = sync.vault_paths(cfg)
        st = store.load(cfg=cfg)
        f = paths["todo"] if paths else None
        return {"todo": f, "text": f.read_text(encoding="utf-8") if f and f.exists() else None,
                "items": json.loads(json.dumps(st["items"])), "sugg": json.loads(json.dumps(st["suggestions"])),
                "extra": json.loads(json.dumps({k: st.get(k) for k in UNDO_KEYS}))}

    def record(self, before: dict, label: str, files: list | None = None):
        """files: (path, text before, text after) of notes the action wrote; restored only if unchanged since."""
        after = self.snap()
        diff = lambda a, b: {k: a.get(k) for k in set(a) | set(b) if a.get(k) != b.get(k)}  # noqa: E731
        self.undo_rec = {"label": label, "todo": before["todo"], "text": before["text"], "text_after": after["text"],
                         "items": diff(before["items"], after["items"]), "items_after": diff(after["items"], before["items"]),
                         "sugg": diff(before["sugg"], after["sugg"]), "sugg_after": diff(after["sugg"], before["sugg"]),
                         "extra": before["extra"], "extra_after": after["extra"], "files": files or []}

    def undo(self, b: dict) -> dict:
        r = self.undo_rec
        if not r:
            return {"ok": False, "error": _t("nothing_undo")}
        cfg = self.cfg()
        f = r["todo"]
        with store.edit_lock():
            if r["text"] != r["text_after"]:
                if not f or f.read_text(encoding="utf-8") != r["text_after"]:
                    return {"ok": False, "error": _t("todo_changed")}
                util.write_atomic(f, r["text"])
            st = store.load(cfg=cfg)
            for key, cur in (("items", st["items"]), ("sugg", st["suggestions"])):
                for k, v in r[key].items():
                    if cur.get(k) != r[key + "_after"].get(k):
                        continue  # a sync changed it since: keep the newer entry
                    if v is None:
                        cur.pop(k, None)
                    else:
                        cur[k] = v
            for k in UNDO_KEYS:
                if st.get(k) == r["extra_after"].get(k) and r["extra"].get(k) != r["extra_after"].get(k):
                    st[k] = r["extra"][k]
            store.save(st, cfg=cfg)
            for path, before_t, after_t in r.get("files", []):
                p = Path(path)
                if p.exists() and p.read_text(encoding="utf-8") == after_t:
                    if before_t is None:
                        p.unlink()
                    else:
                        util.write_atomic(p, before_t)
        self.undo_rec = None
        self._rewrite(cfg)
        return {"ok": True, "label": r["label"]}

    # ---- helpers ----
    def cfg(self) -> dict:
        return config.load(mode=self.mode, lang_=self.lang)

    def _rewrite(self, cfg):
        """After a change made in the app: rewrite the board note from state (no fetching).
        Best effort: the change is saved already, and a running sync renders the board again when it ends."""
        try:
            sync.run(cfg, only=[], quiet=True, log=lambda *_: None)
        except util.Busy:
            pass

    # ---- views ----
    def _poke(self):
        """Phone: push the vault soon (a change made outside a POST that pushes anyway)."""
        if hasattr(self.pusher, "poke"):
            self.pusher.poke()

    def _sync_prefs(self, cfg: dict) -> dict:
        """Shared settings (prefs.py): publish what changed here, take what another device changed later."""
        if not cfg.get("vault"):
            return cfg
        with store.edit_lock(), self.ui_lock:
            st = store.load(cfg=cfg)
            up, cp, sp = self._ui_path(), config.config_path(), prefs.seen_path()
            ui, raw, seen = util.read_json(up, {}), config.load_raw(), util.read_json(sp, {})
            ch = prefs.reconcile(st, ui, up.stat().st_mtime if up.exists() else None, raw,
                                 cp.stat().st_mtime if cp.exists() else None, seen)
            if ch["ui"]:
                util.write_json(up, ui)
            if ch["cfg"]:
                util.write_atomic(cp, json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            if ch["cfg"] or ch["seen"]:
                util.write_json(sp, seen)
            if ch["state"]:
                store.save(st, cfg=cfg)
        if ch["state"]:
            self._poke()
        return self.cfg() if ch["cfg"] else cfg

    def view(self, q: dict | None = None) -> dict:
        cfg = self._sync_prefs(self.cfg())
        st = store.load(cfg=cfg)
        paths = sync.vault_paths(cfg)

        tasks_all = todo.tasks(paths["todo"]) if paths else []
        now = util.now()
        today = now.date()
        self._relay(st)
        items = [{k: it.get(k) for k in ("id", "source", "title", "url", "when", "due", "status", "start", "end",
                                          "all_day", "meta", "completed_at", "snoozed_until")}
                 for it in st["items"].values() if it["status"] == "open" or it["source"] == "calendar"
                 or (it["status"] == "done" and it.get("completed_at")) or _handled_recently(it, now)]
        return {"mode": cfg["active_mode"], "lang": self.lang, "title": cfg["title"], "vault": cfg.get("vault"), "todo_note": cfg.get("todo_note"),
                "sources": cfg["sources"], "sync": st["sync"], "job": self.job,
                "today": today.isoformat(), "items": items,
                "todos": [t for t in tasks_all if not t["done"]],
                "done_recent": [t for t in tasks_all if t["status"] == "done" and (t.get("done_at") or "") >=
                                (today - dt.timedelta(days=14)).isoformat()],
                "top": planner.candidates(st, [t for t in tasks_all if not t["done"]], now)[:int(cfg["plan_size"]) * 3],
                "plan": planner.mark_done([dict(e) for e in planner.get_plan(st, today)], st, tasks_all, today),
                "review_due": self._review_due(st, today),
                "ui": util.read_json(self._ui_path(), {}),
                "settings": {k: cfg[k] for k in ("work_hours", "breaks", "default_est_min", "plan_size", "hotkey", "daily_dir",
                                                 "holiday_country")},
                "weekly_dir": cfg.get("weekly_dir") or "Weekly",
                "holidays": self._holidays(cfg, today, q or {}),
                "areas": sync.todo_areas(paths["todo"]) if paths else [],
                "projects": self._projects(paths, st, tasks_all), "inbox": cfg["todo_inbox_heading"].lstrip("#").strip(),
                "focus_today": (st.get("focus") or {}).get(today.isoformat(), []),
                "xp": xp.status(st.get("xp") or {}, today, st.get("promises")),
                "promise": (st.get("promises") or {}).get(today.isoformat()),
                "focus_week": [{"day": (d := today - dt.timedelta(days=n)).isoformat(),
                                "min": sum(x.get("min", 0) for x in (st.get("focus") or {}).get(d.isoformat(), []))}
                               for n in range(6, -1, -1)],
                "mobile": {**mobile.public(mode=self.mode), "todo_note": cfg["todo_note"], "daily_dir": cfg.get("daily_dir"),
                           "weekly_dir": cfg.get("weekly_dir"), "version": __version__} if self.pusher else None,
                "ai": [{k: j.get(k) for k in ("id", "task_id", "title", "status", "result", "at", "answers")}
                       for j in (st.get("ai") or {}).values()],
                "suggestions": [s for s in st["suggestions"].values() if s["status"] == "new"]}

    @staticmethod
    def _projects(paths, st: dict, tasks_all: list[dict]) -> list[dict]:
        """TODO.md's ### headings with sections and counts, plus their look and order from state.json."""
        if not paths:
            return []
        meta = st.get("projects") or {}
        out = []
        for k, p in enumerate(todo.projects(paths["todo"])):
            m = meta.get(p["name"]) or {}
            done = sorted((t for t in tasks_all if t["done"] and t["area"] == p["name"]),
                          key=lambda t: t.get("done_at") or "", reverse=True)[:30]
            out.append({**p, "color": m.get("color"), "emoji": m.get("emoji"), "archived": bool(m.get("archived")),
                        "order": m.get("order") if isinstance(m.get("order"), int) else 1000 + k,
                        "done_items": [{k2: t[k2] for k2 in ("id", "title", "section", "done_at", "status")} for t in done]})
        return sorted(out, key=lambda p: p["order"])

    def _project_meta(self, cfg, name: str, new: str | None = None, drop: bool = False, **kw):
        """Change one project's entry in state.json (rename moves it, drop removes it)."""
        with store.edit_lock():
            st = store.load(cfg=cfg)
            pm = st.setdefault("projects", {})
            cur = pm.pop(name, None) if (new or drop) else pm.get(name)
            if not drop:
                cur = {**(cur or {}), **kw, "at": util.iso()}
                pm[new or name] = cur
            store.save(st, cfg=cfg)

    def project_op(self, b: dict) -> dict:
        """op: add | rename | delete | meta (color, emoji, archived) | reorder (names, top first)."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        p, op, name = paths["todo"], b.get("op"), str(b.get("name") or "")
        out = {"ok": True}
        if op == "add":
            with store.edit_lock():
                out["name"] = todo.project_add(p, name)
            if b.get("color") or b.get("emoji"):
                self._project_meta(cfg, out["name"], color=b.get("color") or None, emoji=b.get("emoji") or None)
        elif op == "rename":
            with store.edit_lock():
                out["name"] = todo.project_rename(p, name, b.get("new"))
            if out["name"] != name:
                self._project_meta(cfg, name, new=out["name"])
        elif op == "delete":
            with store.edit_lock():
                out["moved"] = todo.project_delete(p, name, bool(b.get("move")), cfg["todo_inbox_heading"])
            self._project_meta(cfg, name, drop=True)
        elif op == "meta":
            kw = {k: (b[k] or None) for k in ("color", "emoji") if k in b}
            if "archived" in b:
                kw["archived"] = bool(b["archived"])
            if not any(x["name"] == name for x in todo.projects(p)):
                raise ValueError(_t("proj_missing", t=name))
            self._project_meta(cfg, name, **kw)
        elif op == "reorder":
            names = [str(n) for n in b.get("names") or []]
            with store.edit_lock():
                st = store.load(cfg=cfg)
                pm = st.setdefault("projects", {})
                for k, n in enumerate(names):
                    if (pm.get(n) or {}).get("order") != k:
                        pm[n] = {**(pm.get(n) or {}), "order": k, "at": util.iso()}
                store.save(st, cfg=cfg)
        else:
            raise ValueError(f"unknown op {op!r}")
        self._rewrite(cfg)
        return out

    def section_op(self, b: dict) -> dict:
        """op: add | rename | delete (its tasks move up into the project)."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        p, op, proj, name = paths["todo"], b.get("op"), str(b.get("project") or ""), str(b.get("name") or "")
        with store.edit_lock():
            if op == "add":
                out = {"ok": True, "name": todo.section_add(p, proj, name)}
            elif op == "rename":
                out = {"ok": True, "name": todo.section_rename(p, proj, name, b.get("new"))}
            elif op == "delete":
                out = {"ok": True, "moved": todo.section_delete(p, proj, name)}
            else:
                raise ValueError(f"unknown op {op!r}")
        self._rewrite(cfg)
        return out

    def todo_move(self, b: dict) -> dict:
        """A task (with its subtasks) to another project / section; no project = the inbox."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        with store.edit_lock():
            where = todo.move(paths["todo"], b["id"], b.get("project") or None, b.get("section") or None,
                              cfg["todo_inbox_heading"])
        if where is None:
            raise ValueError(_t("no_task"))
        self._rewrite(cfg)
        return {"ok": True, "where": where}

    def _holidays(self, cfg, today: dt.date, q: dict) -> dict:
        """7 days before last month's 1st .. end of next month; ?hol_from=&hol_to= (ISO) widen it, up to ~2 years."""
        first = today.replace(day=1)
        start = (first - dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=7)
        end = (first + dt.timedelta(days=62)).replace(day=1) - dt.timedelta(days=1)
        try:
            start = min(start, dt.date.fromisoformat(q["hol_from"])) if q.get("hol_from") else start
            end = max(end, dt.date.fromisoformat(q["hol_to"])) if q.get("hol_to") else end
        except ValueError:
            pass
        start, end = max(start, today - dt.timedelta(days=750)), min(end, today + dt.timedelta(days=750))
        return holidays.between(cfg.get("holiday_country"), start, end, self.lang)

    @staticmethod
    def _review_due(st: dict, today: dt.date) -> str | None:
        """Monday-ish nudge: last week's review not written yet."""
        last_mon = review.week_bounds(today)[0] - dt.timedelta(days=7)
        return None if last_mon.isoformat() in (st.get("reviews") or {}) or today.weekday() > 2 else last_mon.isoformat()

    def _tasks(self, cfg):
        paths = sync.vault_paths(cfg)
        return paths, (todo.tasks(paths["todo"]) if paths else [])

    def _need_vault(self, cfg):
        paths = sync.vault_paths(cfg)
        if not paths:
            raise ValueError(_t("no_vault"))
        return paths

    # ---- reads ----
    def shutdown_view(self, q: dict) -> dict:
        cfg = self.cfg()
        paths, tasks_all = self._tasks(cfg)
        day = dt.date.fromisoformat(q.get("day") or util.now().date().isoformat())
        st = store.load(cfg=cfg)
        s = review.day_summary(st, tasks_all, day)
        return {"ok": True, **s, "xp": {**xp.status(st.get("xp") or {}, day, st.get("promises")), "types": xp.TYPES,
                                        "suggest": self._day_type(st, s, day, 0), "promise_bonus": xp.PROMISE,
                                        "promise": (st.get("promises") or {}).get(xp.next_workday(day).isoformat())}}

    @staticmethod
    def _day_type(st: dict, s: dict, day: dt.date, moved: int) -> str:
        return xp.suggest(len(s["done_todos"]) + len(s["done_items"]), sum(1 for e in s["plan"] if e.get("done")),
                          len(s["plan"]), xp.meeting_minutes(st["items"], day), moved,
                          sum(int(x.get("min") or 0) for x in (st.get("focus") or {}).get(day.isoformat(), []) if isinstance(x, dict)))

    def review_view(self, q: dict) -> dict:
        cfg = self.cfg()
        _, tasks_all = self._tasks(cfg)
        start = dt.date.fromisoformat(q["week"]) if q.get("week") else \
            review.week_bounds(util.now().date())[0] - dt.timedelta(days=7)
        start, end = review.week_bounds(start)
        st = store.load(cfg=cfg)
        return {"ok": True, **review.weekly(st, tasks_all, start, end), "written": (st.get("reviews") or {}).get(start.isoformat())}

    def stats_view(self, q: dict) -> dict:
        cfg = self.cfg()
        paths, tasks_all = self._tasks(cfg)
        st = store.load(cfg=cfg)
        today = util.now().date()
        okr_p = Path(cfg["vault"]) / cfg["okr_note"] if cfg.get("vault") and cfg.get("okr_note") else None
        mon = review.week_bounds(today)[0]
        return {"ok": True, **review.trends(st, tasks_all, today),
                "okr": review.okr_progress(tasks_all, review.okr_labels(okr_p)),
                "okr_note": cfg.get("okr_note"),
                "time_week": review.timelog.totals(st, mon, today),
                "time_last": review.timelog.totals(st, mon - dt.timedelta(days=7), mon - dt.timedelta(days=1)),
                "time_30": review.timelog.totals(st, today - dt.timedelta(days=29), today)}

    def quick(self, b: dict) -> dict:
        cfg = self.cfg()
        paths = sync.vault_paths(cfg)
        return {"ok": True, **todo.parse_quick(b.get("text", ""), sync.todo_areas(paths["todo"]) if paths else [])}

    # ---- actions ----
    def start_sync(self, local: bool = False) -> dict:
        with self.lock:
            if self.job["running"]:
                return {"ok": False, "error": _t("sync_running")}
            self.job = {"running": True, "log": [], "error": None, "finished": None}
        cfg = self.cfg()

        def work():
            try:
                if self.pusher:  # phone: no sources, only the vault files through GitHub
                    if mobile.public(mode=cfg["active_mode"])["ready"]:
                        mobile.run_sync(cfg, log=self.job["log"].append)
                    sync.run(cfg, only=[], quiet=True, log=self.job["log"].append)
                    return
                sync.run(cfg, only=list(sync.LOCAL) if local else None, log=self.job["log"].append)
                self._home_after_sync(cfg)
            except util.Busy:
                self.job["error"] = _t("other_sync")
            except Exception as e:  # noqa: BLE001
                self.job["error"] = f"{type(e).__name__}: {e}"
            finally:
                self.job.update(running=False, finished=util.iso())
        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def _home_after_sync(self, cfg: dict):
        """Personal vault cloned by Dopa: pull and push it. Then zones again, so new folders get their parent's rules."""
        from . import homegit, zones  # noqa: PLC0415
        log = self.job["log"].append
        if cfg["active_mode"] == "home" and cfg.get("git_sync") and cfg.get("vault"):
            try:
                homegit.sync(Path(cfg["vault"]), log=log)
            except (OSError, RuntimeError, mobile.ApiError) as e:
                log(f"personal vault: {e}")
        try:
            if zones.applied_before():
                zones.apply()
        except (OSError, ValueError) as e:
            log(f"zones: {e}")

    def zones_view(self, q: dict) -> dict:
        from . import zones  # noqa: PLC0415
        return {"ok": True, **zones.view(config.load(mode="work", lang_=self.lang), config.load(mode="home", lang_=self.lang))}

    def zones_save(self, b: dict) -> dict:
        """Folder zones and the work-AI switch; written into every tool's config at once."""
        from . import zones  # noqa: PLC0415
        work, home = config.load(mode="work", lang_=self.lang), config.load(mode="home", lang_=self.lang)
        if not home.get("vault") or not Path(home["vault"]).is_dir():
            raise ValueError("set up home mode first")
        if "folders" in b or "work_reads_personal" in b:
            folders = zones.load(Path(home["vault"]))["folders"]
            for rel, z in (b.get("folders") or {}).items():
                if ".." in Path(rel).parts or Path(rel).is_absolute():
                    raise ValueError(f"not a folder of the notes: {rel}")
                if z in zones.ZONES:
                    folders[rel.strip("/")] = z
                else:  # "" / "inherit": back to the parent's zone
                    folders.pop(rel.strip("/"), None)
            zones.save(Path(home["vault"]), {"folders": folders, **({"work_reads_personal": bool(b["work_reads_personal"])}
                                                                    if "work_reads_personal" in b else {})})
        return {"ok": True, "applied": zones.apply(work, home), **zones.view(work, home)}

    def dirs(self, b: dict) -> dict:
        """Setup picker: folders under a path, so nobody has to type one."""
        from . import private  # noqa: PLC0415
        return {"ok": True, **private.browse(b.get("path") or None, self.cfg().get("vault"))}

    def home_github(self, b: dict) -> dict:
        """Home mode's own GitHub sign-in: start / sign out / list repos (kept out of gh and of work mode)."""
        from . import ghlogin  # noqa: PLC0415
        op = b.get("op")
        if op == "start":
            return {"ok": True, "github": ghlogin.start()}
        if op == "sign_out":
            return {"ok": True, "github": ghlogin.sign_out()}
        if op == "repos":
            return {"ok": True, "repos": ghlogin.repos(), "github": ghlogin.status()}
        return {"ok": True, "github": ghlogin.status()}

    def todo_add(self, b: dict) -> dict:
        """Fields from the form; anything left blank is read from the text itself ("tomorrow 3pm report #Work !high")."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        q = todo.parse_quick(b.get("text", ""), sync.todo_areas(paths["todo"]))
        due = todo.parse_due(b["due"]) if b.get("due") else q["due"]
        recur = todo.normalize_recur(b["recur"]) if b.get("recur") else q["recur"]
        if b.get("recur") and not recur:
            raise ValueError(_t("bad_recur", t=b["recur"]))
        start = todo.parse_due(b["start"]) if b.get("start") else q["start"]
        with store.edit_lock():  # TODO.md: the sync writes it too (board checkboxes)
            had = {t["id"] for t in todo.tasks(paths["todo"])}
            where = todo.add(paths["todo"], q["text"] or b.get("text", ""), due, b.get("area") or q["area"],
                             b.get("url") or None, b.get("priority") or q["priority"], inbox=cfg["todo_inbox_heading"],
                             tag=cfg.get("todo_tag"), recur=recur, start=start,
                             est=int(b["est"]) if b.get("est") else q["est"], time=q["time"], someday=q["someday"],
                             park=bool(b.get("park")), section=b.get("section") or None)
            new = [t["id"] for t in todo.tasks(paths["todo"]) if t["id"] not in had]
        self._rewrite(cfg)
        return {"ok": True, "where": where, "due": due, "text": q["text"], "recur": recur, "id": new[-1] if new else None}

    def todo_update(self, b: dict) -> dict:
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        kw = {}
        for k in ("due", "start"):
            if k in b:
                kw[k] = todo.parse_due(b[k]) if b[k] else None
        if "priority" in b:
            kw["priority"] = b["priority"] or None
        for k in ("someday", "park", "waiting"):
            if k in b:
                kw[k] = bool(b[k])
        if b.get("text"):
            kw["text"] = b["text"]
        with store.edit_lock():
            new = todo.update(paths["todo"], b["id"], status=b.get("status"), **kw)
        self._rewrite(cfg)
        return {"ok": new is not None, "id": new}

    def todo_child(self, b: dict) -> dict:
        """Split: a first small step under the task."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        with store.edit_lock():
            new = todo.add_child(paths["todo"], b["id"], b.get("text", ""))
        self._rewrite(cfg)
        return {"ok": new is not None, "id": new}

    def todo_children(self, b: dict) -> dict:
        """Steps from a breakdown, in order, as sub-tasks (with their ⏱ estimate); one undo for all."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        steps = [s for s in b.get("steps") or [] if isinstance(s, dict) and str(s.get("title") or "").strip()][:12]
        if not steps:
            raise ValueError(_t("empty_task"))
        with store.edit_lock():
            if not any(t["id"] == b["id"] for t in todo.tasks(paths["todo"])):
                raise ValueError(_t("no_task"))
            for s in steps:
                m = s.get("minutes")
                todo.add_child(paths["todo"], b["id"], str(s["title"])[:200],
                               est=int(m) if isinstance(m, int) and 0 < m <= 600 else None)
            if b.get("job"):
                st = store.load(cfg=cfg)
                if breakdown.finish(st, b["job"]):
                    store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": True, "n": len(steps)}

    def capture(self, b: dict) -> dict:
        """A rough note -> tasks to review (nothing is written). The phone's claude goes through a PC, too slow
        for this: split locally there."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        use = breakdown.provider(cfg)
        if self.pusher and use == "claude":
            use = None
        return {"ok": True, **capture.run(cfg, str(b.get("text") or ""), sync.todo_areas(paths["todo"]), use)}

    def todo_addmany(self, b: dict) -> dict:
        """The reviewed tasks from a capture, all at once; one undo."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        areas = sync.todo_areas(paths["todo"])
        ts = [t for t in b.get("tasks") or [] if isinstance(t, dict) and str(t.get("title") or "").strip()][:capture.MAX_TASKS]
        if not ts:
            raise ValueError(_t("empty_task"))
        with store.edit_lock():
            for t in ts:
                due = todo.parse_due(t["due"]) if t.get("due") else None
                tm = t.get("time") if isinstance(t.get("time"), str) and re.fullmatch(r"\d{2}:\d{2}", t["time"]) else None
                est = t.get("est")
                todo.add(paths["todo"], str(t["title"])[:200], due, t.get("area") if t.get("area") in areas else None,
                         priority=t.get("priority") if t.get("priority") in ("high", "mid", "low") else None,
                         inbox=cfg["todo_inbox_heading"], tag=cfg.get("todo_tag"), time=tm,
                         est=est if isinstance(est, int) and not isinstance(est, bool) and 0 < est <= 600 else None,
                         section=str(t["section"]) if t.get("section") and t.get("area") in areas else None)
        self._rewrite(cfg)
        return {"ok": True, "n": len(ts)}

    # ---- AI와 계획하기: a project chat on the desktop (projchat) ----
    def _pchat_project(self, cfg, b: dict) -> tuple[str, list[str]]:
        paths = self._need_vault(cfg)
        name = str(b.get("project") or "")
        p = next((x for x in todo.projects(paths["todo"]) if x["name"] == name), None)
        if not p:
            raise ValueError(_t("no_task"))
        return name, [s["name"] for s in p["sections"]]

    def pchat(self, b: dict) -> dict:
        cfg = self.cfg()
        name, sections = self._pchat_project(cfg, b)
        op = b.get("op") or "open"
        if op == "notes":
            projchat.set_notes(cfg, name, b.get("notes") if isinstance(b.get("notes"), list) else None)
        elif op == "reset":
            projchat.reset(cfg, name)
        elif op == "send":
            if self.pusher:
                raise ValueError(_t("pchat_desktop"))
            text = str(b.get("text") or "").strip()[:4000]
            if not text:
                raise ValueError(_t("empty_task"))
            paths = self._need_vault(cfg)
            try:
                r = projchat.send(cfg, name, text, todo.tasks(paths["todo"]), sections, store.load(cfg=cfg)["items"])
            except breakdown.BreakdownError as e:
                return {"ok": False, "code": e.code, "error": breakdown.message(e), "detail": e.detail}
            return {"ok": True, **projchat.view(cfg, name), "by": r["by"]}
        return {"ok": True, **projchat.view(cfg, name), "sections": sections}

    # ---- AI breakdown: the claude CLI on this PC, or (phone) a job a PC answers ----
    def _task_for_ai(self, cfg, tid: str) -> dict:
        paths = self._need_vault(cfg)
        ts = todo.tasks(paths["todo"])
        t = next((x for x in ts if x["id"] == tid), None)
        if not t:
            raise ValueError(_t("no_task"))
        return {"id": tid, "title": t["title"], "area": t.get("area"), "due": t.get("due"), "est": t.get("est"),
                "children": [x["title"] for x in ts if x["parent"] == tid and not x["done"]][:10]}

    def ai_breakdown(self, b: dict) -> dict:
        cfg = self.cfg()
        task = self._task_for_ai(cfg, str(b.get("id") or ""))
        hist = b.get("history") if isinstance(b.get("history"), list) else []
        use = breakdown.provider(cfg)
        if self.pusher and use == "claude":  # phone: leave a job in the shared state; the pusher sends it, a PC answers
            with store.edit_lock():
                st = store.load(cfg=cfg)
                job = breakdown.ask(st, task, hist, bool(b.get("skip")))
                store.save(st, cfg=cfg)
            return {"ok": True, "kind": "waiting", "job": job["id"]}
        try:
            return {"ok": True, "by": use, **breakdown.run(cfg, task, hist, bool(b.get("skip")), name=use)}
        except breakdown.BreakdownError as e:
            return {"ok": False, "code": e.code, "error": breakdown.message(e), "detail": e.detail}

    # ---- AI sign-ins (Settings > AI); secrets stay in the state dir, answers carry masked forms only ----
    def ai_status(self, q: dict | None = None) -> dict:
        return {"ok": True, "ai": breakdown.status(self.cfg(), store.load(cfg=self.cfg()))}

    def ai_clipkey(self, q: dict | None = None) -> dict:
        """Desktop: a Gemini key the user just copied on the key page. Returns only text shaped like a key."""
        import subprocess  # noqa: PLC0415
        cmds = ([["powershell", "-NoProfile", "-Command", "Get-Clipboard"]] if os.name == "nt" else
                [["pbpaste"]] if sys.platform == "darwin" else
                [["wl-paste", "-n"], ["xclip", "-selection", "clipboard", "-o"], ["xsel", "-b", "-o"]])
        for c in cmds:
            try:
                t = subprocess.run(c, capture_output=True, text=True, timeout=3).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                continue
            if re.fullmatch(r"AIza[0-9A-Za-z_-]{35}", t):
                return {"ok": True, "key": t}
        return {"ok": True, "key": None}

    def ai_connect(self, b: dict) -> dict:
        from . import ai  # noqa: PLC0415
        try:
            if b.get("provider") == "gemini":
                if b.get("key"):
                    ai.gemini_connect(b["key"])
                else:
                    ai.update(gemini=None)
            elif b.get("provider") == "chatgpt":
                if b.get("logout"):
                    ai.gpt_logout()
                else:
                    url = ai.gpt_start(self.port)
                    if not self.pusher:  # desktop: the system browser (the app window is an embedded view)
                        webbrowser.open(url)
                    return {**self.ai_status(), "url": url}
            if "use" in b:
                breakdown.pick(b["use"] or None)
        except breakdown.BreakdownError as e:
            return {"ok": False, "code": e.code, "error": breakdown.message(e)}
        return self.ai_status()

    def auth_callback(self, q: dict) -> str:
        """The browser returns here from ChatGPT sign-in: a plain page, no token (state is the check)."""
        from . import ai  # noqa: PLC0415
        try:
            ai.gpt_callback(q)
            return _t("ai_gpt_done")
        except breakdown.BreakdownError as e:  # the detail (never a secret) helps when the user reports it
            return breakdown.message(e) + (f" ({e.detail})" if e.detail else "")

    def ai_done(self, b: dict) -> dict:
        """A job's result was used or dismissed: drop it."""
        cfg = self.cfg()
        with store.edit_lock():
            st = store.load(cfg=cfg)
            gone = breakdown.finish(st, str(b.get("job") or ""))
            if gone:
                store.save(st, cfg=cfg)
        return {"ok": True, "removed": gone}

    def _relay(self, st: dict):
        """Desktop, on the window's own polls (no timer of its own): answer pending phone jobs; look at the
        remote at most once a minute, and only at start or while jobs are pending or were made in the last 30 min."""
        if not self.relay or self.pusher or self.relay_busy:
            return
        jobs = list((st.get("ai") or {}).values())
        waiting = any(j.get("status") == "pending" for j in jobs)
        recent = any((t := util.parse_ts(j.get("at"))) and (util.now() - t).total_seconds() < 1800 for j in jobs)
        peek = time.time() - self.ai_peek >= 60 and (not self.ai_peek or waiting or recent)
        if not (waiting or peek):
            return
        cfg = self.cfg()
        if not breakdown.cli_status(cfg)["found"]:
            return  # another PC with the CLI may answer
        self.relay_busy = True

        def work():
            try:
                if peek:
                    self.ai_peek = time.time()
                    self.ai_head, remote = breakdown.remote_jobs(cfg, self.ai_head)
                    breakdown.adopt(cfg, remote)
                if breakdown.process(cfg):
                    self._rewrite(cfg)
            except Exception:  # noqa: BLE001 - best effort; the next poll tries again
                pass
            finally:
                self.relay_busy = False
        threading.Thread(target=work, daemon=True).start()

    def focus_log(self, b: dict) -> dict:
        """One focus session (start / end as HH:MM today), kept 14 days and listed in the daily note."""
        cfg = self.cfg()
        today = util.now().date()
        e = {"title": str(b.get("title") or "")[:200], "start": str(b.get("start") or "")[:5], "end": str(b.get("end") or "")[:5],
             "min": max(0, int(b.get("min") or 0)),
             "result": b.get("result") if b.get("result") in ("done", "split", "stop", "pomo") else "stop"}
        with store.edit_lock():
            st = store.load(cfg=cfg)
            log = st.setdefault("focus", {})
            log.setdefault(today.isoformat(), []).append(e)
            for d in [d for d in log if d < (today - dt.timedelta(days=14)).isoformat()]:
                del log[d]
            day_log = log[today.isoformat()]
            store.save(st, cfg=cfg)
        paths = sync.vault_paths(cfg)
        if paths and paths.get("daily"):
            mark = {"done": " ✅", "split": " ✂️", "stop": "", "pomo": " 🍅"}
            lines = [f"- {x['start']}–{x['end']} · {_t('min_n', n=x['min'])} · {x['title']}{mark[x['result']]}" for x in day_log]
            obsidian.write_block(paths["daily"] / f"{today}.md", today, lines, _t("focus_heading"), key="focus", at_end=True)
        return {"ok": True, "today_min": sum(x["min"] for x in day_log)}

    def focus_end(self, b: dict) -> dict:
        """The timer the person started ran out: one desktop notice, in case the window is hidden.
        kind: "task" (a task's timer), "work" (a Pomodoro round, a break follows) or "break" (the break ended)."""
        t, kind = str(b.get("title") or "")[:80], b.get("kind")
        if kind == "work":
            notify.send(_t("focus_brk_t"), _t("focus_brk_b", t=t))
        elif kind == "break":
            notify.send(_t("focus_back_t"), _t("focus_back_b"))
        else:
            notify.send(_t("focus_end_t"), _t("focus_end_b", t=t))
        return {"ok": True}

    def snooze(self, b: dict) -> dict:
        cfg = self.cfg()
        until = todo.parse_due(b["until"]) if b.get("until") else None
        with store.edit_lock():
            st = store.load(cfg=cfg)
            ok = merge.snooze(st["items"], b["id"], until)
            store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": ok, "until": until}

    def plan_save(self, b: dict) -> dict:
        """Today's plan: entries in the order given, fitted into free time, written to the daily note."""
        cfg = self.cfg()
        now = util.now()
        entries = [{"ref": e["ref"], "kind": e["kind"], "title": e["title"], "url": e.get("url"),
                    "source": e.get("source"), "est": int(e.get("est") or cfg["default_est_min"]),
                    "time": e.get("time")} for e in b.get("entries", [])]
        with store.edit_lock():
            st = store.load(cfg=cfg)
            entries = planner.timebox(entries, obsidian.events_on(st["items"], now.date()),
                                      work_hours=cfg["work_hours"], breaks=cfg["breaks"], now=now,
                                      default_est=int(cfg["default_est_min"])) if b.get("timebox", True) else entries
            planner.set_plan(st, now.date(), entries)
            store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": True, "entries": entries, "unplaced": [e["title"] for e in entries if not e.get("start")]}

    def shutdown_write(self, b: dict) -> dict:
        """Evening wrap-up: move what is left to the chosen day, then write the summary into the daily note."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        today = util.now().date()
        moved = []
        for m in b.get("moves", []):
            to = todo.parse_due(m.get("to") or "tomorrow")
            if m["kind"] == "todo":
                with store.edit_lock():
                    ok = todo.update(paths["todo"], m["ref"], due=to)
                if ok:
                    moved.append(f"{m['title']} → {to}")
            else:
                with store.edit_lock():
                    st = store.load(cfg=cfg)
                    if merge.snooze(st["items"], m["ref"], to):
                        moved.append(f"{m['title']} → {to}")
                    store.save(st, cfg=cfg)
        tasks_all = todo.tasks(paths["todo"])
        with store.edit_lock():
            st = store.load(cfg=cfg)
            s = review.day_summary(st, tasks_all, today)
            kind = b.get("day_type") if b.get("day_type") in xp.TYPES else self._day_type(st, s, today, len(moved))
            gained = xp.record(st, today, kind, len(s["done_todos"]), len(s["done_items"]))
            parts = xp.breakdown(st["xp"], today, kind, gained["points"])
            prom = None
            if "promise" in b:
                pt = b.get("promise") or None
                ok = pt and any(t["id"] == pt.get("id") and not t["done"] for t in tasks_all)
                xp.promise(st, today, pt if ok else None)
                prom = pt["title"] if ok else None
            store.save(st, cfg=cfg)
            lv = xp.status(st["xp"], today, st.get("promises"))
        areas = sorted({t["area"] for t in s["done_todos"] if t.get("area")})
        pages = wiki.pages(Path(cfg["vault"]), areas) if areas else {}  # projects with their own wiki page get a link
        lines = review.shutdown_lines(s, moved, pages)
        lines.insert(0, _t("sd_daytype", t=_t("day_" + kind), n=gained["points"]))
        if prom:
            lines.insert(1, _t("sd_promise", t=prom))
        if (note := str(b.get("reflection") or "").strip()):
            lines += [_t("sd_reflect")] + [f"\t- {x.strip()}" for x in note.splitlines() if x.strip()][:20]
        files = []
        if paths.get("daily"):
            daily = paths["daily"] / f"{today}.md"
            if not note and daily.exists():  # rewriting the wrap-up without a reflection keeps the one already written
                lines += _kept_reflection(daily.read_text(encoding="utf-8"), _t("sd_reflect"))
            before_t = daily.read_text(encoding="utf-8") if daily.exists() else None
            obsidian.write_block(daily, today, lines, _t("shutdown_heading"), key="shutdown", at_end=True)
            obsidian.set_front(daily, {"type": "daily", "date": today.isoformat(),
                                       "dopa_done": len(s["done_todos"]) + len(s["done_items"]),
                                       "dopa_projects": areas,
                                       **({"dopa_project_pages": [f"[[{v}]]" for v in pages.values()]} if pages else {}),
                                       "dopa_day_type": kind, "dopa_xp": gained["points"], "dopa_level": lv["level"],
                                       **({"dopa_next_first": prom} if prom else {})},
                               keep=("type", "date"))
            files = [(str(daily), before_t, daily.read_text(encoding="utf-8"))]
        self._rewrite(cfg)
        return {"ok": True, "lines": lines, "xp": {**lv, "gained": gained["points"], "type": kind, "parts": parts},
                "note": f"{cfg.get('daily_dir')}/{today}.md" if paths.get("daily") else None,
                "_files": files}

    def review_write(self, b: dict) -> dict:
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        start, end = review.week_bounds(dt.date.fromisoformat(b["week"]))
        _, tasks_all = self._tasks(cfg)
        with store.edit_lock():
            st = store.load(cfg=cfg)
            w = review.weekly(st, tasks_all, start, end)
            y, wk, _ = start.isocalendar()
            note = Path(cfg["vault"]) / (cfg.get("weekly_dir") or "Weekly") / f"{y}-W{wk:02d}.md"
            before_t = note.read_text(encoding="utf-8") if note.exists() else None
            if not note.exists():
                util.write_atomic(note, f"# {y}-W{wk:02d}\n")
            pages = wiki.pages(Path(cfg["vault"]), list(w.get("by_project") or {}))
            obsidian.write_block(note, start, review.weekly_lines(w, pages), _t("review_heading"), key="review", at_end=True)
            obsidian.set_front(note, {"type": "weekly", "week": f"{y}-W{wk:02d}", "start": w["start"], "end": w["end"],
                                      "dopa_done": len(w["done"]), "dopa_projects": list(w.get("by_project") or {}),
                                      **({"dopa_project_pages": [f"[[{v}]]" for v in pages.values()]} if pages else {})},
                               keep=("type", "week", "start", "end"))
            files = [(str(note), before_t, note.read_text(encoding="utf-8"))]
            st.setdefault("reviews", {})[start.isoformat()] = {"at": util.iso(), "note": str(note.relative_to(cfg["vault"]))}
            store.save(st, cfg=cfg)
        return {"ok": True, "note": str(note.relative_to(cfg["vault"])), "_files": files}

    def todo_done(self, b: dict) -> dict:
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        with store.edit_lock():
            ok = todo.complete(paths["todo"], b["id"])
            kept = False
            if ok:
                st = store.load(cfg=cfg)
                if (kept := xp.keep(st, util.now().date(), str(b["id"]))):
                    store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": ok, "kept": xp.PROMISE if kept else 0}

    def todo_bulk(self, b: dict) -> dict:
        """Several tasks at once (done / tomorrow / someday / drop); one undo for all."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        op, ids, n = b.get("op"), [str(i) for i in (b.get("ids") or [])][:200], 0
        kw = {"done": {"status": "done"}, "drop": {"status": "cancelled"}, "someday": {"someday": True},
              "tomorrow": {"due": todo.parse_due("tomorrow")}}.get(op)
        if kw is None:
            return {"ok": False, "n": 0}
        with store.edit_lock():
            st, kept = store.load(cfg=cfg), False
            for tid in ids:
                if todo.update(paths["todo"], tid, **kw) is not None:
                    n += 1
                    kept = (op == "done" and xp.keep(st, util.now().date(), tid)) or kept
            if kept:
                store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": n > 0, "n": n}

    def item(self, b: dict) -> dict:
        cfg = self.cfg()
        with store.edit_lock():
            st = store.load(cfg=cfg)
            ok = merge.dismiss(st["items"], b["id"]) if b.get("action") == "dismiss" else \
                merge.undismiss(st["items"], b["id"])
            store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": ok}

    def suggestion(self, b: dict) -> dict:
        cfg = self.cfg()
        paths = self._need_vault(cfg) if b.get("action") == "adopt" else None
        with store.edit_lock():
            st = store.load(cfg=cfg)
            s = st["suggestions"].get(b["id"])
            if not s or s["status"] != "new":
                return {"ok": False}
            if paths:
                todo.add(paths["todo"], b.get("text") or s["text"],
                         todo.parse_due(b["due"]) if b.get("due") else s.get("due"), s.get("area"), s.get("url"),
                         inbox=cfg["todo_inbox_heading"], tag=cfg.get("todo_tag"))
                s.update(status="adopted", decided_at=util.iso())
            else:
                s.update(status="ignored", decided_at=util.iso())
            store.save(st, cfg=cfg)
        self._rewrite(cfg)
        return {"ok": True}

    @staticmethod
    def _ui_path() -> Path:
        return config.state_dir() / "ui.json"

    def ui(self, b: dict) -> dict:
        """Window preferences (theme, calendar view, folded nav groups), kept on this PC."""
        with self.ui_lock:  # handler threads run in parallel
            cur = util.read_json(self._ui_path(), {})
            cur.update({k: v for k, v in b.items() if k in ("theme", "accent", "pomo", "cal", "folded", "page", "tfold", "auto_local", "tmore", "navmore", "navhide", "navseen", "navsince", "navauto", "hexseen")})
            util.write_json(self._ui_path(), cur)
        shared = {k: b[k] for k in prefs.UI_KEYS if k in b}
        cfg = self.cfg()
        if shared and cfg.get("vault"):  # the other devices follow (prefs.py)
            with store.edit_lock():
                st = store.load(cfg=cfg)
                changed = prefs.publish(st, shared)
                if changed:
                    store.save(st, cfg=cfg)
            if changed:
                self._poke()
        return {"ok": True, "ui": cur}

    def to_todo(self, b: dict) -> dict:
        """A mail / PR / ticket / project line becomes my own task (with its link and due date)."""
        cfg = self.cfg()
        paths = self._need_vault(cfg)
        st = store.load(cfg=cfg)
        it = st["items"].get(b["id"])
        if not it:
            return {"ok": False, "error": _t("no_item")}
        title = b.get("text") or review.label(it)
        due = todo.parse_due(b["due"]) if b.get("due") else (it.get("due") or "")[:10] or None
        with store.edit_lock():
            where = todo.add(paths["todo"], title, due, b.get("area") or None, it.get("url"), None,
                             inbox=cfg["todo_inbox_heading"], tag=cfg.get("todo_tag"))
        self._rewrite(cfg)
        return {"ok": True, "where": where, "due": due}

    def settings_view(self, q: dict) -> dict:
        from . import autostart  # noqa: PLC0415
        work, home = config.load(mode="work", lang_=self.lang), config.load(mode="home", lang_=self.lang)
        hv = home.get("vault")
        cd = Path(home["claude_config_dir"]) if home.get("claude_config_dir") else None
        return {"ok": True, "ai": breakdown.status(self.cfg(), store.load(cfg=self.cfg())),
                "autostart": autostart.enabled(), "hotkey": self.cfg()["hotkey"], "lang": self.lang,
                "git": gitinfo.info(work.get("vault")),
                "home_git": gitinfo.info(hv, gh=False) if hv else None,
                "codex": self._codex_status(work, home), "claude_work": breakdown.cli_status(work),
                "home_dir": str(Path.home()),
                "lang_saved": config.lang(config.load_raw()),
                "home": {"ready": bool(hv and Path(hv).is_dir() and hv != work.get("vault")), "vault": hv,
                         "claude_dir": str(cd) if cd else None,
                         "logged_in": bool(cd and ((cd / ".credentials.json").exists() or (cd / ".claude.json").exists())),
                         "emails": home.get("my_emails") or [],
                         "login_cmd": config.env_cmd("CLAUDE_CONFIG_DIR", cd, "claude auth login") if cd else None,
                         "git_sync": bool(home.get("git_sync")), "github": ghlogin.status(),
                         "codex_cmd": config.env_cmd("CODEX_HOME", home["codex_home"], "codex login") if home.get("codex_home") else None},
                "shell": "powershell" if sys.platform == "win32" else "sh", "logins": self.login_cmds(work, home)}

    @staticmethod
    def _codex_status(work: dict, home: dict) -> dict:
        """Codex on this PC and which of its two homes holds a login (auth.json), without running it."""
        import shutil  # noqa: PLC0415
        from . import zones  # noqa: PLC0415
        t = {x["key"]: x["file"].parent for x in zones.targets(work, home)}
        return {"found": bool(shutil.which("codex")), "work": (t["codex-work"] / "auth.json").exists(),
                "home": (t["codex-home"] / "auth.json").exists(), "work_cmd": "codex login"}

    @staticmethod
    def login_cmds(work: dict, home: dict) -> dict:
        """The sign-in command for each tool × account, in this OS's shell."""
        from . import zones  # noqa: PLC0415
        t = {x["key"]: x["file"].parent for x in zones.targets(work, home)}
        out = {"gh-work": "gh auth login",
               "claude-work": config.env_cmd("CLAUDE_CONFIG_DIR", work["claude_config_dir"], "claude auth login")
               if work.get("claude_config_dir") else "claude auth login",
               "codex-work": config.env_cmd("CODEX_HOME", t["codex-work"], "codex login")
               if work.get("codex_home") else "codex login"}
        if home.get("vault"):
            out["claude-home"] = config.env_cmd("CLAUDE_CONFIG_DIR", t["claude-home"], "claude auth login")
            out["codex-home"] = config.env_cmd("CODEX_HOME", t["codex-home"], "codex login")
        return out

    def login_term(self, b: dict) -> dict:
        """Open a terminal running one known sign-in command; the page never sends the command itself."""
        from . import term  # noqa: PLC0415
        work, home = config.load(mode="work", lang_=self.lang), config.load(mode="home", lang_=self.lang)
        cmd = self.login_cmds(work, home).get(str(b.get("which")))
        if not cmd:
            raise ValueError("unknown sign-in")
        return {"ok": True, "opened": term.open_cmd(cmd)}  # not opened: no terminal found, the page shows the command

    def settings_save(self, b: dict) -> dict:
        from . import autostart, hotkey, private  # noqa: PLC0415
        out = {"ok": True}
        if "autostart" in b:
            out["autostart"] = autostart.set(bool(b["autostart"]))
        if b.get("hotkey"):
            out["hotkey"] = hotkey.install(self.cfg()["hotkey"])
        if b.get("home_setup"):
            h = b["home_setup"]
            r = private.setup(Path(h.get("folder") or private.default_dir()).expanduser(),
                              [e.strip() for e in (h.get("emails") or "").split(",") if e.strip()] or None,
                              Path(h["claude_dir"]).expanduser() if h.get("claude_dir") else None,
                              kind=h.get("kind") or "new", repo=h.get("repo") or None,
                              codex_home=Path(h["codex_home"]).expanduser() if h.get("codex_home") else None)
            out["home"] = {"folder": str(r["folder"]), "kind": r["kind"], "zones": r["zones"], "suggest": r["suggest"]}
        if "home_emails" in b:  # home setup, step 2 (or changed later)
            em = [e.strip() for e in str(b["home_emails"] or "").split(",") if e.strip()]
            if any("@" not in e for e in em):
                raise ValueError("not an email address")
            raw = config.load_raw()
            raw.setdefault("profiles", {}).setdefault("home", {})["my_emails"] = em
            util.write_atomic(config.config_path(), json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            out["home_emails"] = em
        if "auto_local" in b:
            self.ui({"auto_local": bool(b["auto_local"])})
        if isinstance(b.get("source"), dict):  # Settings > Sources switch
            name, on = str(b["source"].get("name", "")), bool(b["source"].get("on"))
            if name not in self.cfg()["sources"]:
                raise ValueError(f"unknown source {name!r}")
            raw = config.load_raw()
            raw.setdefault("sources", {})[name] = on
            util.write_atomic(config.config_path(), json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            out["source"] = {name: on}
        if "holiday_country" in b:
            out["holiday_country"] = self._save_holiday_country(b["holiday_country"])
        if b.get("lang"):
            config.set_lang(b["lang"])
            if b.get("first") and not self.lang:  # first-run choice applies now; later changes on restart
                self.lang = b["lang"]
            out["restart"] = b["lang"] != self.lang
        return out

    def _save_holiday_country(self, v) -> str | None:
        """'' / None = none, 'auto' = follow the language, else a country code the holidays package knows."""
        v = (v or "").strip().upper()
        if v and v != "AUTO" and (len(v) != 2 or v not in holidays.supported()):
            raise ValueError(f"unknown holiday country {v!r}")
        raw = config.load_raw()
        if v == "AUTO":
            raw.pop("holiday_country", None)
        else:
            raw["holiday_country"] = v or None
        util.write_atomic(config.config_path(), json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
        return config.holiday_auto(self.lang) if v == "AUTO" else (v or None)

    def on_open(self):
        """First page load: free sources once (GitHub, projects, running), unless turned off.
        On the phone: pull the vault files."""
        if self.started:
            return
        self.started = True
        if self.pusher:
            if mobile.public(mode=self.mode)["ready"]:
                self.start_sync()
            return
        if util.read_json(self._ui_path(), {}).get("auto_local", True) and self.cfg()["active_mode"] == "work":
            self.start_sync(local=True)
        threading.Thread(target=self._zones_quiet, daemon=True).start()

    @staticmethod
    def _zones_quiet():
        """Start-up: rewrite the zone rules (a tool may have rewritten its config, or folders appeared). Only once
        the user has applied zones from Settings: an update never starts editing their tool configs by itself."""
        from . import zones  # noqa: PLC0415
        try:
            if zones.applied_before() and config.load(mode="home").get("vault"):
                zones.apply()
        except (OSError, ValueError):
            pass

    def set_mode(self, b: dict) -> dict:
        if b.get("mode") not in config.MODES:
            return {"ok": False}
        self.mode = config.ACTIVE_MODE = b["mode"]
        if b.get("default"):
            raw = config.load_raw()
            raw["mode"] = self.mode
            config.save(config._merge(config.DEFAULTS, raw))  # noqa: SLF001
        if self.pusher and mobile.public(mode=self.mode)["ready"]:
            self.start_sync()  # phone: take what this mode's vault got meanwhile
        return {"ok": True}

    def mobile_setup(self, b: dict) -> dict:
        if not self.pusher:
            raise ValueError("phone only")
        out = mobile.setup(b, self.mode)
        self.start_sync()
        return {"ok": True, "mobile": out}

    def mobile_logout(self, b: dict) -> dict:
        if not self.pusher:
            raise ValueError("phone only")
        return {"ok": True, "mobile": mobile.sign_out(self.mode)}

    def parse_due(self, b: dict) -> dict:
        try:
            return {"ok": True, "due": todo.parse_due(b.get("due"))}
        except ValueError as e:
            return {"ok": False, "error": str(e)}


def handler(app: App):
    routes = {"/api/sync": lambda b: app.start_sync(bool(b.get("local"))), "/api/todo/add": app.todo_add,
              "/api/todo/done": app.todo_done, "/api/todo/update": app.todo_update, "/api/item": app.item,
              "/api/item/snooze": app.snooze, "/api/suggestion": app.suggestion, "/api/mode": app.set_mode,
              "/api/due": app.parse_due, "/api/quick": app.quick, "/api/plan": app.plan_save,
              "/api/shutdown": app.shutdown_write, "/api/review": app.review_write, "/api/ui": app.ui,
              "/api/undo": app.undo, "/api/item/todo": app.to_todo, "/api/settings": app.settings_save,
              "/api/todo/child": app.todo_child, "/api/focus": app.focus_log, "/api/focus/end": app.focus_end,
              "/api/nonce": lambda b: {"ok": True, "nonce": app.new_nonce()}, "/api/mobile/setup": app.mobile_setup,
              "/api/mobile/login": lambda b: {"ok": True, "login": mobile.login_start()},
              "/api/mobile/repos": lambda b: {"ok": True, "mobile": mobile.login_status(app.mode)},
              "/api/mobile/logout": app.mobile_logout, "/api/lists/project": app.project_op,
              "/api/lists/section": app.section_op, "/api/todo/move": app.todo_move,
              "/api/todo/children": app.todo_children, "/api/ai/breakdown": app.ai_breakdown, "/api/ai/done": app.ai_done,
              "/api/ai/connect": app.ai_connect, "/api/capture": app.capture,
              "/api/todo/addmany": app.todo_addmany, "/api/pchat": app.pchat,
              "/api/todo/bulk": app.todo_bulk, "/api/zones": app.zones_save, "/api/home/github": app.home_github,
              "/api/dirs": app.dirs, "/api/login_term": app.login_term}
    # phone: these change the vault, so a push follows a few seconds later
    no_push = {"/api/sync", "/api/nonce", "/api/capture", "/api/pchat", "/api/due", "/api/quick", "/api/ui", "/api/mode", "/api/mobile/setup",
               "/api/focus/end", "/api/mobile/login", "/api/mobile/repos", "/api/mobile/logout",
               "/api/zones", "/api/home/github", "/api/dirs", "/api/login_term"}
    undoable = {"/api/todo/add": "u_add", "/api/todo/done": "u_done", "/api/todo/update": "u_edit", "/api/item": "u_hide",
                "/api/item/snooze": "u_snooze", "/api/suggestion": "u_sugg", "/api/item/todo": "u_totodo",
                "/api/shutdown": "u_moves", "/api/plan": "u_plan", "/api/review": "u_review", "/api/todo/child": "u_child",
                "/api/lists/project": "u_proj", "/api/lists/section": "u_proj", "/api/todo/move": "u_move",
                "/api/todo/children": "u_steps", "/api/todo/addmany": "u_add", "/api/todo/bulk": "u_bulk"}
    gets = {"/api/view": app.view, "/api/shutdown": app.shutdown_view, "/api/review": app.review_view,
            "/api/stats": app.stats_view, "/api/ping": lambda q: {"ok": True, "mode": app.mode},
            "/api/settings": app.settings_view, "/api/ai": app.ai_status, "/api/ai/clipkey": app.ai_clipkey,
            "/api/zones": app.zones_view}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authed(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-Token", ""), app.token)

        def _host_ok(self) -> bool:
            """DNS rebinding: a page on evil.example resolved to 127.0.0.1 still sends its own Host."""
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}", f"{WINDOW_HOST}:{port}")

        def _fail(self, e: Exception):
            if isinstance(e, util.Busy):
                return self._send(409, {"ok": False, "error": _t("busy")})
            if isinstance(e, (ValueError, KeyError, OSError, RuntimeError)):
                return self._send(400, {"ok": False, "error": str(e)})
            return self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]})

        def do_GET(self):
            from urllib.parse import parse_qsl, urlsplit  # noqa: PLC0415
            if not self._host_ok():
                return self._send(403, {"error": "host"})
            u = urlsplit(self.path)
            if u.path == "/" or u.path == "/index.html":
                return self._send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path in ("/app-icon.svg", "/favicon.ico", "/icon.svg"):  # the buddy (window icon, in-page art); /icon.svg: older builds' probe
                return self._send(200, (WEB / "app-icon.svg").read_bytes(), "image/svg+xml")
            if u.path == "/auth/callback":  # ChatGPT sign-in, in the system browser: no session token there
                msg = app.auth_callback(dict(parse_qsl(u.query)))
                page = (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                        f"<title>Dopa</title><body style='font:16px sans-serif;padding:32px'><p>{html.escape(msg)}</p>")
                return self._send(200, page.encode(), "text/html; charset=utf-8")
            if u.path == "/jua.woff2":  # title font (SIL OFL, see web/Jua-OFL.txt)
                return self._send(200, (WEB / "jua.woff2").read_bytes(), "font/woff2")
            if not self._authed():
                return self._send(403, {"error": "token"})
            app.last_beat = time.time()
            if u.path == "/api/view":
                app.on_open()
            fn = gets.get(u.path)
            if not fn:
                return self._send(404, {"error": "not found"})
            try:
                return self._send(200, fn(dict(parse_qsl(u.query))))
            except Exception as e:  # noqa: BLE001 - always answer in JSON, never drop the connection
                return self._fail(e)

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, {"error": "host"})
            n = int(self.headers.get("Content-Length") or 0)
            if self.path == "/api/hello":
                try:
                    res = app.hello(json.loads(self.rfile.read(n) or b"{}"))
                except (ValueError, AttributeError):  # not JSON / not an object
                    res = None
                return self._send(200, res) if res else self._send(403, {"error": "nonce"})
            if not self._authed():
                return self._send(403, {"error": "token"})
            app.last_beat = time.time()
            fn = routes.get(self.path)
            if not fn:
                return self._send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                with mobile.WRITE if app.pusher else contextlib.nullcontext():
                    before = app.snap() if self.path in undoable else None
                    res = fn(body)
                if app.pusher and self.path not in no_push and res.get("ok", True):
                    app.pusher.poke()
                files = res.pop("_files", None) if isinstance(res, dict) else None
                if before is not None and res.get("ok", True):
                    app.record(before, _t(undoable[self.path]), files)
                    res["undo"] = _t(undoable[self.path])
                return self._send(200, res)
            except Exception as e:  # noqa: BLE001 - always answer in JSON, never drop the connection
                return self._fail(e)
    return H


def browser() -> list[str] | None:
    cands = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "msedge"]
    if sys.platform == "win32":
        import os  # noqa: PLC0415
        for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"), os.environ.get("LOCALAPPDATA")):
            for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                if base and Path(base, rel).exists():
                    return [str(Path(base, rel))]
    for c in cands:
        if (p := shutil.which(c)):
            return [p]
    return None


def _discovery(mode: str) -> Path:
    return config.state_dir() / f"app-{mode}.json"


def _kept_reflection(text: str, head: str) -> list[str]:
    start, stop = obsidian.block_marks("shutdown")
    L = text.splitlines()
    if start not in L or stop not in L:
        return []
    blk = L[L.index(start) + 1:L.index(stop)]
    if head not in blk:
        return []
    i = blk.index(head)
    return [head] + [x for x in blk[i + 1:] if x.startswith("\t- ")]


# Chrome names an --app window after the URL's host (WM_CLASS "127.0.0.1") and ignores --class, so GNOME
# could not tie the window to dopa.desktop. *.localhost always resolves to loopback in Chrome / Edge.
WINDOW_HOST = "dopa.localhost"


def _takes_window_host(port: int) -> bool:
    """A server from an older build answers 403 to the dopa.localhost Host; open that one by IP."""
    import urllib.error  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415
    req = urllib.request.Request(f"http://127.0.0.1:{port}/icon.svg", headers={"Host": f"{WINDOW_HOST}:{port}"})
    try:
        with urllib.request.urlopen(req, timeout=1.5):  # noqa: S310 - loopback only
            return True
    except (OSError, ValueError):
        return False


def _window(url: str, size: str = "1280,860", by_name: bool = True):
    if sys.platform.startswith("linux") and by_name:
        url = url.replace("http://127.0.0.1:", f"http://{WINDOW_HOST}:", 1)
    b = browser()
    if not b:
        webbrowser.open(url)
        return
    profile = config.state_dir() / "app-window"
    subprocess.Popen([*b, f"--app={url}", f"--user-data-dir={profile}", f"--window-size={size}",
                      "--no-first-run", "--no-default-browser-check"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _post(d: dict, path: str, body: dict | None = None) -> dict:
    import urllib.request  # noqa: PLC0415
    req = urllib.request.Request(f"http://127.0.0.1:{d['port']}{path}", data=json.dumps(body or {}).encode(),
                                 headers={"X-Token": d["token"], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=1.5) as r:  # noqa: S310 - loopback only
        return json.loads(r.read())


def _remote_nonce(d: dict) -> str | None:
    """A fresh window nonce from the app already running (its token is in the 0600 discovery file)."""
    try:
        return _post(d, "/api/nonce").get("nonce")
    except (OSError, ValueError):
        return None


def running(mode: str) -> dict | None:
    """The app already serving this mode on this PC, if it answers."""
    import urllib.request  # noqa: PLC0415
    d = util.read_json(_discovery(mode), None)
    if not d:
        return None
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{d['port']}/api/ping", headers={"X-Token": d["token"]})
        with urllib.request.urlopen(req, timeout=1.5) as r:  # noqa: S310 - loopback only
            return d if json.loads(r.read()).get("ok") else None
    except (OSError, ValueError):
        return None


QUICK_SIZE = "620,250"


def run(mode: str | None = None, open_window: bool = True, port: int = 0, quick: bool = False):
    mode = mode or config.load()["mode"]
    if open_window and (d := running(mode)) and (n := _remote_nonce(d)):  # one server per mode: another window
        _window(f"http://127.0.0.1:{d['port']}/#n={n}" + ("&quick" if quick else ""),
                QUICK_SIZE if quick else "1280,860", by_name=_takes_window_host(d["port"]))
        return
    app = App(mode)
    app.relay = True
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler(app))
    app.port = srv.server_address[1]
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    disc = _discovery(mode)
    util.write_json(disc, {"port": srv.server_address[1], "token": app.token, "pid": os.getpid()}, mode=0o600)
    if open_window:
        _window(f"{url}#n={app.new_nonce()}" + ("&quick" if quick else ""), QUICK_SIZE if quick else "1280,860")
        print(f"Dopa: {url}", flush=True)
    else:  # no window: the one-time link goes to this terminal only
        print(f"Dopa: {url}#n={app.new_nonce()}", flush=True)
    try:
        while time.time() - app.last_beat < 90 or app.job["running"]:  # window closed: no heartbeat
            time.sleep(2)
    except KeyboardInterrupt:
        pass
    finally:
        if (util.read_json(disc, {}) or {}).get("pid") == os.getpid():
            disc.unlink(missing_ok=True)
    srv.shutdown()
