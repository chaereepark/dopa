"""Writes into the vault: the board note (regenerated), adopted suggestions into TODO.md, today's schedule block.

Lines a person wrote are never rewritten, except the one TODO line the app is asked to change.
"""
import datetime as dt
import json
import re
from pathlib import Path

from . import i18n, util
from .i18n import t as _t

MARK = re.compile(r"^\s*- \[(.)\]\s.*%%wb:([\w.:-]+)%%")
BLOCK_START, BLOCK_END = "%% workboard:start %%", "%% workboard:end %%"


# ---------- board note ----------

def read_marks(text: str) -> dict:
    """{item id: checkbox char} for every marked line of the board note."""
    return {m.group(2): m.group(1) for line in text.splitlines() if (m := MARK.match(line))}


def safe(text, code: bool = False) -> str:
    """Remote text for one note line: no line breaks (a forged `%%wb:` task line), no `%%`, no inline code
    (Dataview `$=` runs JS). code=True: for inside a code span, where backslash escapes do not work."""
    t = re.sub(r"%{2,}", "%", " ".join(str(text or "").split()))
    return t.replace("`", "'") if code else re.sub(r"\\*`", r"\\`", t)


def _link(title: str, url: str | None) -> str:
    title = safe(title).replace("[", "(").replace("]", ")")
    url = safe(url).replace(" ", "%20").replace(")", "%29").replace("`", "%60") if url else ""
    return f"[{title}]({url})" if url else title


def _ago(ts: str | None, now: dt.datetime) -> str:
    t = util.parse_ts(ts)
    if not t:
        return ""
    s = (now - t).total_seconds()
    if s < 3600:
        return _t("ago_m", n=max(1, int(s // 60)))
    if s < 86400:
        return _t("ago_h", n=int(s // 3600))
    return _t("ago_d", n=int(s // 86400))


def dday(due: str | None, today: dt.date) -> str:
    if not due:
        return ""
    d = (dt.date.fromisoformat(due[:10]) - today).days
    return "D-day" if d == 0 else f"D-{d}" if d > 0 else f"D+{-d}"


def _hm(ts: str) -> str:
    t = util.parse_ts(ts)
    return t.astimezone().strftime("%H:%M") if t else ""


def events_on(items: dict, day: dt.date) -> list[dict]:
    out = []
    for it in items.values():
        if it["source"] != "calendar":
            continue
        s = util.parse_ts(it.get("start"))
        if it.get("all_day"):
            e = dt.date.fromisoformat(it["end"][:10]) if it.get("end") else dt.date.fromisoformat(it["start"][:10])
            if dt.date.fromisoformat(it["start"][:10]) <= day < max(e, dt.date.fromisoformat(it["start"][:10]) +
                                                                      dt.timedelta(days=1)):
                out.append(it)
        elif s and s.astimezone().date() == day:
            out.append(it)
    return sorted(out, key=lambda i: (not i.get("all_day"), i.get("start") or ""))


def _pr_line(it: dict) -> str:
    m = it.get("meta") or {}
    bits = []
    if m.get("role") == "mine":
        bits.append({"fail": "❌ CI", "running": "⏳ CI", "pass": "✅ CI"}.get(m.get("ci"), ""))
        if m.get("threads_open"):
            bits.append(f"💬 {m['threads_open']}")
        if m.get("state") == "APPROVED":
            bits.append(_t("approved"))
        elif m.get("state") == "CHANGES_REQUESTED":
            bits.append(_t("changes"))
        if m.get("draft"):
            bits.append("draft")
    else:
        bits.append(f"@{safe(m.get('author'))}")
        bits.append(_t("direct") if m.get("direct") else
                    (_t("team") + safe(", ".join(m.get("teams") or []))) if m.get("teams") else "")
        if m.get("my_review"):
            bits.append(_t("my_review", s=safe(m["my_review"]).lower()))
    tail = " · ".join(b for b in bits if b)
    label = f"#{safe(m.get('number'))} {it['title']}"
    return f"- {_link(label, it.get('url'))}" + (f" · {tail}" if tail else "")


def _week(items: dict, todos: list[dict], today: dt.date, days: int = 7) -> list[str]:
    """Next `days` days: events, my TODO due dates and Jira due dates per day."""
    L = []
    for k in range(days):
        d = today + dt.timedelta(days=k)
        rows = []
        for e in events_on(items, d):
            when = _t("all_day") if e.get("all_day") else _hm(e["start"])
            rows.append(f"{when} {safe(e['title'])}")
        rows += [f"📝 {t['title']}" for t in todos if t.get("due") == d.isoformat()]
        rows += [f"🎫 {safe(i['meta'].get('key'))} {safe(i['title'])}" for i in items.values()
                 if i["source"] == "jira" and i["status"] == "open" and (i.get("due") or "")[:10] == d.isoformat()]
        label = _t("today") if k == 0 else _t("tomorrow") if k == 1 else ""
        L.append(f"- **{d.month}/{d.day} ({_t('weekdays')[d.weekday()]})**{' ' + label if label else ''}"
                 + ("" if rows else _t("empty_day")))
        L += [f"\t- {r}" for r in rows]
    return L


def _todo_section(todos: list[dict], today: dt.date) -> list[str]:
    def line(t):
        due = f" · **{dday(t['due'], today)}** {t['due'][5:]}" if t.get("due") else ""
        area = f" · {t['area']}" if t.get("area") else ""
        return f"- [ ] {t['title']}{due}{area} %%wb:{t['id']}%%"
    soon = sorted((t for t in todos if t.get("due") and (dt.date.fromisoformat(t["due"]) - today).days <= 7),
                  key=lambda t: t["due"])
    later = [t for t in todos if t not in soon and not t.get("someday") and not t.get("park")]
    later.sort(key=lambda t: (t.get("due") or "9999", t["line"]))
    L = [_t("todo_head", soon=len(soon), later=len(later))]
    L += [line(t) for t in soon] or [_t("todo_none")]
    if later:
        L += ["", _t("todo_later", n=len(later))] + ["> " + line(t) for t in later]
    L.append("")
    return L


def render_board(st: dict, now: dt.datetime | None = None, todos: list[dict] | None = None,
                 sources: dict | None = None, title: str | None = None, top: list[dict] | None = None) -> str:
    now = now or util.now()
    today = now.date()
    title = title or _t("title")
    items = st["items"]
    on = lambda src: (sources or {}).get(src, True)  # noqa: E731 - sections of sources this mode does not use stay out
    opened = [i for i in items.values() if i["status"] == "open"
              and not (i.get("snoozed_until") and i["snoozed_until"] > today.isoformat())]
    by = lambda src: [i for i in opened if i["source"] == src and not (i.get("meta") or {}).get("waiting")]  # noqa: E731
    sync = st.get("sync") or {}
    failed = [k for k, v in (sync.get("sources") or {}).items() if not v.get("ok")]
    L = ["---", f"updated: {now.strftime('%Y-%m-%d %H:%M')}", "generated: workboard", "---", "",
         f"# {title} · {today.month}/{today.day} ({_t('weekdays')[today.weekday()]})", "",
         _t("board_note1"), _t("board_note2"), ""]
    if failed:
        L += [_t("sync_failed", s=", ".join(failed)), ""]

    ev = events_on(items, today)
    mark = len(L)
    L.append(_t("h_today"))
    for e in ev:
        when = _t("all_day") if e.get("all_day") else f"{_hm(e['start'])}–{_hm(e.get('end') or e['start'])}"
        done = " ✓" if e["status"] == "done" else ""
        loc = safe((e.get("meta") or {}).get("location"))
        L.append(f"- {when} {_link(e['title'], e.get('url'))}{' · ' + loc if loc else ''}{done}")
    if not ev:
        L.append(_t("no_events"))
    L.append("")
    if not on("calendar"):
        del L[mark:]

    todos = [t for t in (todos or []) if not (t.get("start") and t["start"] > today.isoformat())]
    plan = ((st.get("plan") or {}).get(today.isoformat()) or {}).get("entries") or []
    if plan:
        L.append(_t("h_plan", n=len(plan)))
        for e in plan:
            slot = f"{e['start']}–{e['end']} " if e.get("start") else ""
            L.append(f"- {slot}{_link(e['title'], e.get('url'))}")
        L.append("")
    if top:
        L.append(_t("h_top"))
        L += [f"- {_link(c['title'], c.get('url'))} · {safe(' · '.join(c['why'])) or c['source']}" for c in top]
        L.append("")
    L += _todo_section(todos, today)
    L.append(_t("h_week"))
    L += _week(items, todos, today)
    L.append("")

    soon = sorted((i for i in by("jira") if i.get("due") and
                   (dt.date.fromisoformat(i["due"][:10]) - today).days <= 3), key=lambda i: i["due"])
    if soon:
        L.append(_t("h_due"))
        L += [f"- {_link((i['meta'].get('key') or '') + ' ' + i['title'], i.get('url'))} · **{dday(i['due'], today)}** · "
              f"{safe(i['meta'].get('status'))}" for i in soon]
        L.append("")

    replies = sorted(by("gmail") + by("slack"), key=lambda i: i.get("when") or "", reverse=True)
    mark = len(L)
    L.append(_t("h_replies", n=len(replies)))
    for i in replies:
        m = i.get("meta") or {}
        if i["source"] == "gmail":
            tag = _t("need_reply") if m.get("reply") else _t("unread")
            L.append(f"- [ ] ✉️ {_link(i['title'], i.get('url'))} · {safe(m.get('from'))} · {tag} · "
                     f"{_ago(i.get('when'), now)} %%wb:{i['id']}%%")
        else:
            where = "DM" if m.get("dm") else safe(m.get("channel"))
            L.append(f"- [ ] 💬 {_link(i['title'][:80], i.get('url'))} · {safe(m.get('from'))} · {where} · "
                     f"{_ago(i.get('when'), now)} %%wb:{i['id']}%%")
    L.append("")
    if not (on("gmail") or on("slack")):
        del L[mark:]

    mark = len(L)
    prs = by("github")
    upd = lambda i: (i.get("meta") or {}).get("updated") or ""  # noqa: E731
    mine = sorted((i for i in prs if (i.get("meta") or {}).get("role") == "mine"), key=upd, reverse=True)
    rev = sorted((i for i in prs if (i.get("meta") or {}).get("role") == "review"), key=upd, reverse=True)
    L.append(_t("h_pr", rev=len(rev), mine=len(mine)))
    L += [_pr_line(i) for i in rev]
    if rev and mine:
        L.append("")
    L += [_pr_line(i) for i in mine]
    L.append("")
    if not on("github"):
        del L[mark:]

    mark = len(L)
    jira = by("jira")
    active = sorted((i for i in jira if i.get("due") or (i.get("meta") or {}).get("category") == "indeterminate"),
                    key=lambda i: (i.get("due") or "9999", i["meta"].get("updated") or ""))
    rest = sorted((i for i in jira if i not in active), key=lambda i: i["meta"].get("updated") or "", reverse=True)

    def jline(i):
        d = f" · {dday(i['due'], today)}" if i.get("due") else ""
        return f"- {_link((i['meta'].get('key') or '') + ' ' + i['title'], i.get('url'))} · {safe(i['meta'].get('status'))}{d}"
    L.append(_t("h_jira", a=len(active), r=len(rest)))
    L += [jline(i) for i in active]
    if rest:
        L += ["", _t("jira_rest", n=len(rest))] + ["> " + jline(i) for i in rest]
    L.append("")
    if not on("jira"):
        del L[mark:]

    mark = len(L)
    run = by("running")
    L.append(_t("h_running", n=len(run)))
    for i in sorted(run, key=lambda i: i.get("when") or "", reverse=True):
        m = i["meta"]
        if m.get("kind") == "job":
            L.append(f"- 🖥️ {safe(i['title'])} · {safe(m.get('host'))}" + (f" · {safe(m['progress'])}" if m.get("progress") else "")
                     + (_t("stalled") if m.get("stall") else ""))
        else:
            L.append(f"- 🤖 {_t('claude_session')} \"{safe(i['title'])}\" · {_ago(i.get('when'), now)}"
                     + (f" · `{safe(m['cwd'], code=True)}`" if m.get("cwd") else ""))
    L.append("")
    if not on("running"):
        del L[mark:]

    mark = len(L)
    proj = by("projects")
    L.append(_t("h_projects", n=len(proj)))
    cur = None
    for i in sorted(proj, key=lambda i: (i["meta"]["project"], i["meta"]["line"])):
        if i["meta"]["project"] != cur:
            cur = i["meta"]["project"]
            L.append(f"- **[[{i['meta']['file'][:-3]}|{cur}]]**")
        L.append(f"\t- [ ] {i['title']} %%wb:{i['id']}%%")
    L.append("")
    if not on("projects"):
        del L[mark:]

    sug = [s for s in st.get("suggestions", {}).values() if s["status"] == "new"]
    L.append(_t("h_sugg", n=len(sug)))
    for s in sorted(sug, key=lambda s: (s.get("due") or "9999", s.get("created") or "")):
        due = f" 📅 {s['due']}" if s.get("due") else ""
        src = f" · {_link(s.get('from') or _t('source'), s.get('url'))}" if s.get("url") or s.get("from") else ""
        L.append(f"- [ ] {safe(s['text'])}{due}{src} %%wb:{s['id']}%%")
    L.append("")

    done = sorted((i for i in items.values() if i["status"] == "done" and i["source"] != "calendar"),
                  key=lambda i: i.get("completed_at") or "", reverse=True)[:30]
    if done:
        L.append(_t("h_done"))
        L += [f"- {_link(i['title'], i.get('url'))} · {i['source']} · {(i.get('completed_at') or '')[:10]}"
              for i in done]
        L.append("")
    return "\n".join(L).rstrip() + "\n"


# ---------- TODO.md ----------

def _section(lines: list[str], heading: str) -> tuple[int, int] | None:
    """[start, end) line range of a '## heading' section (end = next ## heading or EOF)."""
    lvl = len(heading) - len(heading.lstrip("#"))
    for i, line in enumerate(lines):
        if line.strip() == heading:
            for j in range(i + 1, len(lines)):
                m = re.match(r"^(#+)\s", lines[j])
                if m and len(m.group(1)) <= lvl:
                    return i, j
            return i, len(lines)
    return None


def todo_parent(lines: list[str]) -> str:
    """The tasks section heading the note already has (either language), else the current language's."""
    return next((h for h in i18n.variants("todo_parent") if _section(lines, h)), _t("todo_parent"))


def area_key(heading: str) -> str:
    """Heading text compared without case, emoji or extra spaces: '🛠  Platform' == 'platform'."""
    return " ".join(re.sub(r"[^\w\s-]", " ", heading).lower().split())


def add_todo(path: Path, line: str, area: str | None, inbox: str | None = None,
             parent: str | None = None) -> str:
    """Append `line` under the '### <area>' heading inside `parent`, or under the inbox heading. Returns heading."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    inbox = inbox or _t("inbox")
    parent = parent or todo_parent(lines)
    sec = _section(lines, parent)
    if sec is None:
        lines += ["", parent, ""]
        sec = (len(lines) - 2, len(lines))
    s, e = sec
    subs = [i for i in range(s + 1, e) if lines[i].startswith("### ")]
    target = None
    if area and (a := area_key(area)):
        target = next((i for i in subs if area_key(lines[i][4:]) == a), None)
    if target is None:
        target = next((i for i in subs if lines[i].strip() == inbox), None)
    if target is None:
        k = e
        while k > s + 1 and lines[k - 1].strip() in ("", "---"):
            k -= 1
        lines[k:k] = ["", inbox]
        target = k + 1
        e += 2
    end = next((i for i in range(target + 1, e) if lines[i].startswith("#")), e)
    k = end
    while k > target + 1 and lines[k - 1].strip() in ("", "---"):
        k -= 1
    lines.insert(k, line)
    util.write_atomic(path, "\n".join(lines) + ("\n" if text.endswith("\n") else ""))
    return lines[target].strip()


def existing_todos(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [re.sub(r"^\s*- \[.\]\s*", "", l).strip() for l in path.read_text(encoding="utf-8").splitlines()
            if re.match(r"^\s*- \[.\]", l)]


# ---------- daily note schedule ----------

def schedule_lines(events: list[dict], planned: list[tuple[str, str]] | None = None) -> list[str]:
    """Timed events, plus the day plan's (start, line) slots, in time order."""
    rows = [(_hm(e["start"]), f"- {_hm(e['start'])} - {_hm(e.get('end') or e['start'])} {safe(e['title'])}")
            for e in events if not e.get("all_day")]
    rows += planned or []
    return [line for _, line in sorted(rows, key=lambda r: r[0])]


def write_schedule(path: Path, day: dt.date, lines: list[str], heading: str | None = None) -> bool:
    """Replace the marked block under `heading` (creating heading/block if absent). Returns True if changed."""
    return write_block(path, day, lines, heading or _t("schedule"))


def block_marks(key: str | None) -> tuple[str, str]:
    return (BLOCK_START, BLOCK_END) if not key else (f"%% workboard:{key}:start %%", f"%% workboard:{key}:end %%")


def write_block(path: Path, day: dt.date | str, lines: list[str], heading: str, key: str | None = None,
                at_end: bool = False) -> bool:
    """Replace workboard's marked block `key` under `heading`; create the note / heading if absent.
    A new heading goes before the first `## ` section, or at the end with at_end. Returns True if changed."""
    start, stop = block_marks(key)
    block = [start, *(re.sub(r"[\r\n]+", " ", l) for l in lines), stop]  # one entry = one line
    if path.exists():
        text = path.read_text(encoding="utf-8")
    else:
        text = f"# {day}\n"
    L = text.splitlines()
    if start in L and stop in L and L.index(start) < L.index(stop):
        a, b = L.index(start), L.index(stop)
        new = L[:a] + block + L[b + 1:]
    else:
        sec = _section(L, heading)
        if sec:
            new = L[:sec[0] + 1] + block + L[sec[0] + 1:]
        elif at_end:
            while L and not L[-1].strip():
                L.pop()
            new = L + ["", heading, *block]
        else:
            k = next((i for i, l in enumerate(L) if l.startswith("## ")), len(L))
            new = L[:k] + [heading, *block, ""] + L[k:]
    out = "\n".join(new) + "\n"
    if out == text:
        return False
    util.write_atomic(path, out)
    return True


# ---------- front matter: structured fields an LLM wiki (and Dataview) can read without parsing prose ----------

def _yaml(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_yaml(x) for x in v) + "]"
    return json.dumps(str(v), ensure_ascii=False)  # a JSON string is valid YAML


def set_front(path: Path, fields: dict, keep: tuple = ()) -> bool:
    """Set these top-level keys in the note's YAML front matter (made if absent), leaving every other key and
    line as it is. Keys in `keep` are only added, never overwritten (the user's own `type`, `date`)."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    m = re.match(r"\A---\n(.*?\n)?---\n", text, re.S)
    head = (m.group(1) or "").splitlines() if m else []
    body = text[m.end():] if m else text
    for k, v in fields.items():
        line = f"{k}: {_yaml(v)}"
        at = next((i for i, l in enumerate(head) if re.match(rf"{re.escape(k)}\s*:", l)), None)
        if at is None:
            head.append(line)
        elif k not in keep:
            end = at + 1
            while end < len(head) and re.match(r"\s+(- |\S)", head[end]) and not re.match(r"[\w-]+\s*:", head[end]):
                end += 1  # the old value's block-list lines
            head[at:end] = [line]
    out = "---\n" + "".join(l + "\n" for l in head) + "---\n" + body
    if out == text:
        return False
    util.write_atomic(path, out)
    return True
