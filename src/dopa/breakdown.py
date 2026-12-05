"""Break a task into small steps with AI, asking a few questions first when the task is too vague.

Only when the user taps the action, through the one provider they connected (same prompt, schema and checks for all):
ChatGPT (Sign in with ChatGPT), a Gemini API key, or the `claude` CLI logged in on their PC. The phone has no CLI:
for claude it leaves a job in the shared state.json (`ai`), a desktop app runs it and writes the answer back,
and the phone reads it after its next pull.
"""
import datetime as dt
import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

from . import ai, claude, mobile, store, util
from .ai import AIError as BreakdownError
from .i18n import t as _t

MAX_ROUNDS = 2      # question rounds before it must split
MAX_Q, MIN_STEPS, MAX_STEPS = 3, 3, 8
EXPIRE_H = 24


PROVIDERS = ("chatgpt", "gemini", "claude")  # also the default order: the first connected one is used


def message(e: BreakdownError) -> str:
    return _t("ai_" + e.code)


# ---------- prompt and schema ----------

SYSTEM = """You help a person with ADHD get started on a task by splitting it into small, concrete steps.

First decide whether you know enough to split this task well.
- If a good split depends on facts only the person knows (what exactly the thing is, which tool or place, who it \
is for, how big it is) and questions are allowed, answer with kind "questions": 1 to 3 short questions, each with \
2 to 4 short answer choices of a few words. Set allow_text to true when the choices may not cover the answer. Ask \
only what would change the steps. Leave steps empty.
- Otherwise answer with kind "steps": 3 to 8 steps, in order.

Rules for steps:
- The first step is tiny and obvious: a physical action of 5 to 10 minutes at most (open the file, put the form \
on the desk, write the first sentence).
- Each step is one concrete action that names the thing it acts on. Start with the verb in English; in Korean, end \
with the verb in its plain noun form (e.g. "보고서 파일 열기").
- No vague steps such as "research", "think about", "plan", "prepare", "work on" or "finish".
- Titles under 60 characters. minutes: an honest estimate for that step, 2 to 60.
- note: one short sentence. If you assumed something because information was missing, state the assumptions; \
otherwise an empty string.

Write questions, choices, steps and note in the language of the task title."""

FORCE = "Questions are not allowed now. Split the task into steps; state what you assumed in note."
JSON_ONLY = "\n\nAnswer with only one JSON object that matches this JSON Schema, no other text:\n"


def schema(ask: bool) -> dict:
    s = lambda: {"type": "string"}  # noqa: E731
    obj = lambda props: {"type": "object", "additionalProperties": False, "required": list(props),  # noqa: E731
                         "properties": props}
    return obj({"kind": {"type": "string", "enum": ["questions", "steps"] if ask else ["steps"]},
                "questions": {"type": "array", "items": obj({"id": s(), "text": s(),
                                                             "options": {"type": "array", "items": s()},
                                                             "allow_text": {"type": "boolean"}})},
                "steps": {"type": "array", "items": obj({"title": s(), "minutes": {"type": "integer"}})},
                "note": s()})


def user_text(task: dict, history: list, force: bool) -> str:
    lines = [f"Task: {task['title']}"]
    for k, label in (("area", "Project"), ("due", "Due"), ("est", "Estimate (minutes)")):
        if task.get(k):
            lines.append(f"{label}: {task[k]}")
    if task.get("children"):
        lines.append("Existing subtasks: " + "; ".join(task["children"]))
    qa = [(q.get("text", ""), (h.get("answers") or {}).get(q.get("id"), "")) for h in history for q in h.get("questions") or []]
    if qa:
        lines.append("\nEarlier questions and the person's answers (empty = skipped, assume something sensible):")
        lines += [f"Q: {q}\nA: {a}" for q, a in qa]
    if force:
        lines.append("\n" + FORCE)
    return "\n".join(lines)


# ---------- validation ----------

def _str(v, most: int) -> str:
    if not isinstance(v, str) or not v.strip() or len(v.strip()) > most:
        raise BreakdownError("bad_output", f"bad string {str(v)[:60]!r}")
    return " ".join(v.split())


def validate(data, ask: bool) -> dict:
    """The model's JSON, checked: counts, types, lengths. Raises BreakdownError('bad_output')."""
    if not isinstance(data, dict) or data.get("kind") not in (("questions", "steps") if ask else ("steps",)):
        raise BreakdownError("bad_output", "kind")
    if data["kind"] == "questions":
        qs = data.get("questions")
        if not isinstance(qs, list) or not 1 <= len(qs) <= MAX_Q:
            raise BreakdownError("bad_output", "question count")
        out, ids = [], set()
        for i, q in enumerate(qs):
            if not isinstance(q, dict) or not isinstance(q.get("options"), list) or not 2 <= len(q["options"]) <= 4:
                raise BreakdownError("bad_output", "options")
            qid = str(q.get("id") or "").strip()[:20] or f"q{i + 1}"
            if qid in ids:
                qid = f"q{i + 1}"
            ids.add(qid)
            out.append({"id": qid, "text": _str(q.get("text"), 200), "options": [_str(o, 60) for o in q["options"]],
                        "allow_text": bool(q.get("allow_text"))})
        return {"kind": "questions", "questions": out}
    st = data.get("steps")
    if not isinstance(st, list) or not MIN_STEPS <= len(st) <= MAX_STEPS:
        raise BreakdownError("bad_output", "step count")
    steps = []
    for s in st:
        m = s.get("minutes") if isinstance(s, dict) else None
        if not isinstance(m, int) or isinstance(m, bool) or not 1 <= m <= 240:
            raise BreakdownError("bad_output", "minutes")
        steps.append({"title": _str(s.get("title"), 120), "minutes": m})
    note = data.get("note")
    return {"kind": "steps", "steps": steps, "note": " ".join(note.split())[:300] if isinstance(note, str) else ""}


# ---------- the CLI ----------

def cli_status(cfg: dict) -> dict:
    """found: the claude CLI is on this PC; logged_in: its config dir holds a login (best guess, no call)."""
    if mobile.enabled():
        return {"found": False, "logged_in": False}
    found = bool(cfg.get("claude_bin") or shutil.which("claude"))
    d = Path(cfg.get("claude_config_dir") or Path.home() / ".claude").expanduser()
    login = (d / ".credentials.json").exists() or _has_account(d / ".claude.json") \
        or _has_account(Path.home() / ".claude.json") or bool(os.environ.get("ANTHROPIC_API_KEY"))
    return {"found": found, "logged_in": found and login}


def _has_account(p: Path) -> bool:
    try:
        return bool((json.loads(p.read_text(encoding="utf-8")) or {}).get("oauthAccount"))
    except (OSError, ValueError, AttributeError):
        return False


def _claude(cfg: dict, system: str, user: str, schema_: dict) -> str:
    if not cli_status(cfg)["found"]:
        raise BreakdownError("no_cli")
    try:
        r = claude.run_text(cfg, system + "\n\n" + user + JSON_ONLY + json.dumps(schema_, ensure_ascii=False),
                            model=cfg["models"].get("breakdown"), timeout=240)
    except claude.ClaudeError as e:
        raise BreakdownError("cli", str(e)[:200]) from None
    return r.text


# the provider interface: (cfg, system, user text, JSON schema) -> the model's answer text (JSON)
ASK = {"chatgpt": lambda cfg, sy, u, sc: ai.gpt_ask(sy, u + JSON_ONLY + json.dumps(sc, ensure_ascii=False), sc),
       "gemini": lambda cfg, sy, u, sc: ai.gemini_ask(sy, u, sc),
       "claude": _claude}


def connected(cfg: dict) -> dict:
    """Which providers can run here. On the phone claude means the PC relay, always offered."""
    g = ai.gpt_status()
    return {"chatgpt": g["connected"] and g["plan"], "gemini": ai.gemini_status()["connected"],
            "claude": mobile.enabled() or cli_status(cfg)["found"]}


def provider(cfg: dict) -> str | None:
    """The user's pick when it is connected, else the first connected in PROVIDERS order."""
    on = connected(cfg)
    pick = ai.load().get("provider")
    if pick in on and on[pick]:
        return pick
    return next((p for p in PROVIDERS if on[p]), None)


def pick(name: str | None):
    if name and name not in PROVIDERS:
        raise ValueError(f"unknown provider {name!r}")
    ai.update(provider=name or None)


def status(cfg: dict, st: dict | None = None) -> dict:
    """For Settings: never a secret (keys masked)."""
    return {"use": provider(cfg), "pick": ai.load().get("provider"), "connected": connected(cfg),
            "chatgpt": ai.gpt_status(), "gemini": ai.gemini_status(), "claude": cli_status(cfg),
            "phone": mobile.enabled(), "pc": (st or {}).get("ai_pc") or {}}


def run(cfg: dict, task: dict, history: list | None = None, skip: bool = False, name: str | None = None) -> dict:
    """task: {title, area?, due?, est?, children?}; history: earlier rounds [{questions, answers: {id: text}}].
    name: the provider (default: provider(cfg)). Returns validated questions or steps."""
    history = [h for h in (history or []) if isinstance(h, dict)][:MAX_ROUNDS]
    force = skip or len(history) >= MAX_ROUNDS
    name = name or provider(cfg)
    if not name:
        raise BreakdownError("no_provider")
    text = ASK[name](cfg, SYSTEM, user_text(task, history, force), schema(not force))
    try:
        data = claude.json_block(text)
    except (claude.ClaudeError, ValueError) as e:
        raise BreakdownError("bad_output", str(e)[:120]) from None
    return validate(data, not force)


# ---------- phone relay: jobs in state.json ----------
# job: {id, task_id, title, context, answers: [{questions, answers}], skip, status, result, at}
# status: pending (phone asked) -> questions | steps | error (a PC answered). Removed when used or dismissed.

def _now(after: str | None = None) -> str:
    """Later than `after` even on a coarse clock (Windows ticks ~15 ms): the newer write must win the merge."""
    now = util.now()
    prev = util.parse_ts(after) if after else None
    if prev and now <= prev:
        now = prev + dt.timedelta(microseconds=1)
    return now.isoformat(timespec="microseconds")


def prune(st: dict, now: dt.datetime | None = None) -> bool:
    now = now or util.now()
    jobs = st.setdefault("ai", {})
    old = [k for k, j in jobs.items() if not (t := util.parse_ts(j.get("at"))) or (now - t).total_seconds() > EXPIRE_H * 3600]
    for k in old:
        del jobs[k]
    return bool(old)


def ask(st: dict, task: dict, history: list | None = None, skip: bool = False) -> dict:
    """A new job for the task, or the task's job again with the new answers (one job per task)."""
    prune(st)
    jid = "ai-" + util.short_hash(task["id"])
    j = {"id": jid, "task_id": task["id"], "title": task["title"][:200],
         "context": {k: task[k] for k in ("area", "due", "est", "children") if task.get(k)},
         "answers": [h for h in (history or []) if isinstance(h, dict)][:MAX_ROUNDS], "skip": bool(skip),
         "status": "pending", "result": None, "at": _now((st["ai"].get(jid) or {}).get("at"))}
    st["ai"][jid] = j
    return j


def finish(st: dict, jid: str) -> bool:
    return st.setdefault("ai", {}).pop(jid, None) is not None


def pending(st: dict) -> list[dict]:
    return [j for j in (st.get("ai") or {}).values() if j.get("status") == "pending"]


def answer(cfg: dict, job: dict) -> dict:
    """Run one job; the fields to write back (status, result)."""
    task = {"title": job["title"], **(job.get("context") or {})}
    try:
        res = run(cfg, task, job.get("answers"), job.get("skip"), name="claude")
        return {"status": res["kind"], "result": res}
    except BreakdownError as e:
        return {"status": "error", "result": {"code": e.code, "error": message(e)}}


def process(cfg: dict, host: str | None = None, log=lambda *_: None) -> int:
    """Desktop: answer every pending job in this vault's state. Each answer is written only if the phone has
    not changed the job meanwhile. Returns how many were answered."""
    n = 0
    for job in pending(store.load(cfg=cfg)):
        log(f"AI: {job['title'][:40]}")
        upd = answer(cfg, job)
        with store.edit_lock():
            st = store.load(cfg=cfg)
            cur = (st.get("ai") or {}).get(job["id"])
            if not cur or cur.get("at") != job.get("at"):
                continue
            cur.update(upd, at=_now(cur.get("at")), by=host or platform.node())
            st["ai_pc"] = {"at": cur["at"], "by": cur["by"]}
            store.save(st, cfg=cfg)
        n += 1
    return n


def adopt(cfg: dict, jobs: dict) -> int:
    """Copy pending jobs seen on the remote (not yet pulled here) into this PC's state.json, so `process`
    answers them and the user's own git sync carries the answers back. Returns how many were new."""
    if not jobs:
        return 0
    with store.edit_lock():
        st = store.load(cfg=cfg)
        mine = st.setdefault("ai", {})
        new = {k: j for k, j in jobs.items() if isinstance(j, dict) and j.get("status") == "pending"
               and (k not in mine or (j.get("at") or "") > (mine[k].get("at") or ""))}
        if new:
            mine.update(new)
            prune(st)
            store.save(st, cfg=cfg)
    return len(new)


# ---------- desktop: cheap look at the remote while the phone may be waiting ----------

def _git(vault: str, *args, timeout: int = 20) -> str | None:
    try:
        p = subprocess.run(["git", "-C", vault, *args], capture_output=True, text=True, encoding="utf-8",
                           timeout=timeout, check=False, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def remote_jobs(cfg: dict, last: str | None) -> tuple[str | None, dict]:
    """(remote head, its ai jobs). One `git ls-remote` when nothing moved since `last`; a fetch of the
    branch and a read of its state.json only when it did. Never touches the working tree."""
    vault = cfg.get("vault")
    if not vault or not shutil.which("git"):
        return last, {}
    up = (_git(vault, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}") or "").strip()
    if "/" not in up:
        return last, {}
    remote, branch = up.split("/", 1)
    head = ((_git(vault, "ls-remote", remote, f"refs/heads/{branch}") or "").split() or [None])[0]
    if not head or head == last:
        return head or last, {}
    if _git(vault, "fetch", "-q", remote, branch, timeout=60) is None:
        return last, {}
    top = (_git(vault, "rev-parse", "--show-toplevel") or "").strip()
    rel = store.path(cfg).resolve().relative_to(Path(top).resolve()).as_posix() if top else ".workboard/state.json"
    text = _git(vault, "show", f"{head}:{rel}")
    if text is None:
        return head, {}
    from .gitmerge import load_state_text  # noqa: PLC0415
    try:
        return head, load_state_text(text).get("ai") or {}
    except ValueError:
        return head, {}
