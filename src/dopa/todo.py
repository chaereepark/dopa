"""My own tasks in TODO.md (Obsidian Tasks syntax): add, edit, check off, repeat, and quick-add parsing.

Status chars follow the Tasks plugin: ' ' todo, '/' in progress, 'x' done, '-' cancelled.
"""
import datetime as dt
import re
from pathlib import Path

from . import obsidian, util
from .i18n import t as _t

TASK = re.compile(r"^(\s*)- \[(.)\] (.*)$")
DUE = re.compile(r"📅 ?(\d{4}-\d{2}-\d{2})")
SCHED = re.compile(r"⏳ ?(\d{4}-\d{2}-\d{2})")
START = re.compile(r"🛫 ?(\d{4}-\d{2}-\d{2})")
DONE_AT = re.compile(r"✅ ?(\d{4}-\d{2}-\d{2})")
CREATED = re.compile(r"➕ ?(\d{4}-\d{2}-\d{2})")
RECUR = re.compile(r"🔁 ?([^📅⏳🛫✅➕⏫🔼🔽#%]+)")
TIME = re.compile(r"^(\d{1,2}:\d{2})\s")
EST = re.compile(r"⏱ ?(\d+)m")
OKR = re.compile(r"#(o\d+(?:-kr\d+)?)\b", re.I)
STATUS = {" ": "todo", "/": "doing", "x": "done", "X": "done", "-": "cancelled"}
PRIORITY = {"high": "⏫", "mid": "🔼", "low": "🔽"}
WEEKDAYS = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6,
            "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
DAYS_EN = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
EN_WD = {**{d: i for i, d in enumerate(DAYS_EN)}, **{d[:3]: i for i, d in enumerate(DAYS_EN)},
         "tues": 1, "weds": 2, "thur": 3, "thurs": 3}
EN_WD_RX = "|".join(sorted(EN_WD, key=len, reverse=True))
DUE_WORD = re.compile(r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.]\d{1,2}|오늘|내일|모레|today|tomorrow|tmrw?|\+\d+[dw주일]?|"
                      rf"[월화수목금토](요일)?|일요일|{EN_WD_RX}")  # bare 일 is "task", not Sunday


def parse_due(text: str | None, today: dt.date | None = None) -> str | None:
    """YYYY-MM-DD, MM-DD, M/D, 오늘/내일/모레, today/tomorrow, +N (days), in N days/weeks,
    금 / fri / friday (next such day), 다음주 금 / next fri, next week (its Monday)."""
    if not text:
        return None
    t = text.strip().lower()
    today = today or util.now().date()
    if re.fullmatch(r"\d{4}-\d{1,2}-\d{1,2}", t):
        return dt.date(*map(int, t.split("-"))).isoformat()
    if (m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})", t)):
        d = dt.date(today.year, int(m.group(1)), int(m.group(2)))
        return (d if d >= today else d.replace(year=today.year + 1)).isoformat()
    rel = {"오늘": 0, "today": 0, "내일": 1, "tomorrow": 1, "tmr": 1, "tmrw": 1, "모레": 2}
    if t in rel:
        return (today + dt.timedelta(days=rel[t])).isoformat()
    if (m := re.fullmatch(r"\+(\d+)([dw주일]?)|in (\d+) ?(d|days?|w|weeks?)", t)):
        n = int(m.group(1) or m.group(3)) * (7 if (m.group(2) or m.group(4) or "")[:1] in ("w", "주") else 1)
        return (today + dt.timedelta(days=n)).isoformat()
    if t in ("next week", "다음주", "다음 주"):
        t = "next mon"
    nxt = t.startswith(("다음주", "다음 주", "next "))
    rest = re.sub(r"^(다음 ?주|next|this)\s*", "", t)
    wd = EN_WD.get(rest, WEEKDAYS.get(rest[:1]) if re.fullmatch(r"[월화수목금토](요일)?|일요일", rest) else None)
    if wd is not None:
        if nxt:  # that day in next week (weeks start on Monday)
            ahead = (7 - today.weekday()) + wd
        else:  # the next such day, today included
            ahead = (wd - today.weekday()) % 7
        return (today + dt.timedelta(days=ahead)).isoformat()
    raise ValueError(_t("bad_due", t=text))


def task_id(text: str) -> str:
    return "todo-" + util.short_hash(re.sub(r"\s+", " ", text.strip()))


def tasks(path: Path) -> list[dict]:
    """Every task line in the note, with its area (### heading), due and indent."""
    if not path.exists():
        return []
    out, area, in_code, stack = [], None, False, []  # stack: (indent, id) of open ancestors
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if line.startswith("### "):
            area = line[4:].strip()
        elif line.startswith("## "):
            area = None
        if (m := TASK.match(line)):
            body = m.group(3)
            g = lambda rx: (x.group(1).strip() if (x := rx.search(body)) else None)  # noqa: E731
            status = STATUS.get(m.group(2), "done")
            title = clean(body)
            tm = TIME.match(title)
            title = title[tm.end():] if tm else title
            ind = len(m.group(1).expandtabs(4)) // 2
            while stack and stack[-1][0] >= ind:
                stack.pop()
            tid = task_id(body)
            out.append({"id": tid, "line": i, "indent": ind, "parent": stack[-1][1] if stack else None,
                        "done": status in ("done", "cancelled"), "status": status, "text": body, "area": area,
                        "due": g(DUE), "start": g(START), "done_at": g(DONE_AT), "created": g(CREATED),
                        "recur": g(RECUR), "time": tm.group(1) if tm else None,
                        "est": int(e) if (e := g(EST)) else None,
                        "okr": sorted({o.lower() for o in OKR.findall(body)}),
                        "priority": next((k for k, v in PRIORITY.items() if v in body), None),
                        "someday": "#someday" in body, "park": "#park" in body, "waiting": "#waiting" in body,
                        "title": title})
            stack.append((ind, tid))
        elif line.strip() and not line.startswith((" ", "\t")):
            stack = []
    return out


def clean(body: str) -> str:
    """Task text without dates, priority marks, tags and Todoist ids."""
    t = re.sub(r"%%.*?%%", "", body)
    t = re.sub(r"[📅⏳✅🛫➕] ?\d{4}-\d{2}-\d{2}", "", t)
    t = RECUR.sub("", t)
    t = EST.sub("", t)
    t = re.sub(r"[⏫🔼🔽🔺⏬]", "", t)
    t = re.sub(r"(^|\s)#[\w/-]+", " ", t)
    return " ".join(t.split())


def add(path: Path, text: str, due: str | None = None, area: str | None = None, url: str | None = None,
        priority: str | None = None, inbox: str | None = None, todoist: str | bool | None = None, *,
        tag: str | None = None, recur: str | None = None, start: str | None = None, est: int | None = None, time: str | None = None,
        someday: bool = False, park: bool = False, today: dt.date | None = None) -> str:
    text = " ".join(text.split())
    if not text:
        raise ValueError(_t("empty_task"))
    if tag is None and isinstance(todoist, str):  # `todoist` is the old name of `tag`; a bool adds nothing
        tag = todoist
    tag = (tag or "").strip().lstrip("#")
    if recur and not due:
        due = (today or util.now().date()).isoformat()  # a repeating task needs a date to repeat from
    bits = [f"{time} {text}" if time else text, f"🔁 {recur}" if recur else "", f"🛫 {start}" if start else "",
            f"📅 {due}" if due else "", f"⏱ {est}m" if est else "", PRIORITY.get(priority or "", ""),
            f"➕ {today or util.now().date()}", "#someday" if someday else "", "#park" if park else "",
            f"#{tag}" if tag else "", url or ""]
    line = "- [ ] " + " ".join(b for b in bits if b)
    if not path.exists():
        util.write_atomic(path, _t("todo_template"))
    return obsidian.add_todo(path, line, area, inbox=inbox)


def complete(path: Path, tid: str, today: dt.date | None = None) -> bool:
    """Tick the task whose id is `tid`: `- [x] … ✅ date` (the Tasks plugin's own format).
    A 🔁 task gets its next copy on the line above, as the Tasks plugin does."""
    today = today or util.now().date()
    lines = path.read_text(encoding="utf-8").splitlines()
    for t in tasks(path):
        if t["id"] == tid and not t["done"]:
            line = lines[t["line"]]
            lines[t["line"]] = re.sub(r"- \[.\]", "- [x]", line, count=1).rstrip() + f" ✅ {today}"
            if t["recur"]:
                nxt = next_date(t["recur"], dt.date.fromisoformat(t["due"]) if t["due"] else today, today)
                if nxt:
                    copy = re.sub(r"📅 ?\d{4}-\d{2}-\d{2}", f"📅 {nxt}", re.sub(r"- \[.\]", "- [ ]", line, count=1))
                    if t["start"] and t["due"]:  # keep the same lead time
                        lead = dt.date.fromisoformat(t["due"]) - dt.date.fromisoformat(t["start"])
                        copy = START.sub(f"🛫 {dt.date.fromisoformat(nxt) - lead}", copy)
                    copy = CREATED.sub(f"➕ {today}", copy)
                    lines.insert(t["line"], copy)
            util.write_atomic(path, "\n".join(lines) + "\n")
            return True
    return False


def update(path: Path, tid: str, *, status: str | None = None, due: str | None = "", start: str | None = "",
           priority: str | None = "", someday: bool | None = None, text: str | None = None,
           park: bool | None = None, waiting: bool | None = None, today: dt.date | None = None) -> str | None:
    """Change one task line in place. '' means leave as is; None clears. Returns the new id (the id is the text hash)."""
    if status == "done":
        return tid if complete(path, tid, today) else None
    lines = path.read_text(encoding="utf-8").splitlines()
    t = next((x for x in tasks(path) if x["id"] == tid), None)
    if not t:
        return None
    line = lines[t["line"]]
    head, body = line[:line.index("] ") + 2], line[line.index("] ") + 2:]
    if status:
        head = re.sub(r"\[.\]", "[" + {"todo": " ", "doing": "/", "cancelled": "-"}[status] + "]", head, count=1)
        body = DONE_AT.sub("", body)

    def put(rx, mark, val):
        nonlocal body
        body = rx.sub("", body)
        if val:
            body = body.rstrip() + f" {mark} {val}"
    if text:
        keep = re.findall(r"(?:[📅⏳🛫✅➕] ?\d{4}-\d{2}-\d{2}|🔁 ?[^📅⏳🛫✅➕⏫🔼🔽#%]+|⏱ ?\d+m|[⏫🔼🔽]|(?<!\S)#[\w/-]+|%%.*?%%)", body)
        new_text = " ".join(text.split())
        if t["time"]:
            new_text = f"{t['time']} {new_text}"
        body = " ".join([new_text, *[k.strip() for k in keep]])
    if due != "":
        put(DUE, "📅", due)
    if start != "":
        put(START, "🛫", start)
    if priority != "":
        body = re.sub(r"\s*[⏫🔼🔽]", "", body)
        if priority:
            body = body.rstrip() + " " + PRIORITY[priority]
    for tag, on in (("someday", someday), ("park", park), ("waiting", waiting)):  # list tags, None = leave
        if on is not None:
            body = re.sub(rf"\s*#{tag}\b", "", body)
            if on:
                body = body.rstrip() + f" #{tag}"
    body = re.sub(r"  +", " ", body).strip()
    lines[t["line"]] = head + body
    util.write_atomic(path, "\n".join(lines) + "\n")
    return task_id(body)


def add_child(path: Path, tid: str, text: str, today: dt.date | None = None) -> str | None:
    """A sub-task under `tid`, after its last descendant (the first step of a split). Returns the new id."""
    text = " ".join(text.split())
    if not text:
        raise ValueError(_t("empty_task"))
    ts = tasks(path)
    t = next((x for x in ts if x["id"] == tid), None)
    if not t:
        return None
    lines = path.read_text(encoding="utf-8").splitlines()
    under, last = {tid}, t["line"]
    for x in ts:
        if x["parent"] in under:
            under.add(x["id"])
            last = max(last, x["line"])
    indent = re.match(r"\s*", lines[t["line"]]).group(0)
    body = f"{text} ➕ {today or util.now().date()}"
    lines.insert(last + 1, f"{indent}  - [ ] {body}")
    util.write_atomic(path, "\n".join(lines) + "\n")
    return task_id(body)


# ---------- repeating tasks (🔁, Tasks plugin wording) ----------

RECUR_KO = [(r"매일", "every day"), (r"평일마다|매 평일", "every weekday"), (r"격주", "every 2 weeks"),
            (r"매달|매월", "every month"), (r"매년", "every year")]
EN_RECUR = {"daily": "every day", "weekly": "every week", "monthly": "every month", "yearly": "every year",
            "annually": "every year", "weekdays": "every weekday", "every other week": "every 2 weeks"}


def _en_days(s: str) -> list[int] | None:
    words = [w for w in re.split(r"[\s,]+|\band\b", s) if w]
    return [EN_WD[w] for w in words] if words and all(w in EN_WD for w in words) else None


def normalize_recur(text: str) -> str | None:
    """'매주 월' / '매일' / 'every mon' / 'every 2 weeks' -> Tasks plugin form ('every week on Monday', ...)."""
    t = " ".join(text.strip().lower().split())
    t = EN_RECUR.get(t, t)
    t = re.sub(r"^every (\d+) (day|week|month|year)$", r"every \1 \2s", t)
    if (m := re.fullmatch(r"every (?:week on )?([a-z][a-z, ]*)", t)) and (days := _en_days(m.group(1))):
        return "every week on " + ", ".join(DAYS_EN[d].capitalize() for d in sorted(set(days)))
    if (m := re.fullmatch(r"매주\s*([월화수목금토일](?:\s*[,·]?\s*[월화수목금토일])*)?(?:요일)?", t)):
        if not m.group(1):
            return "every week"
        days = [DAYS_EN[WEEKDAYS[c]].capitalize() for c in re.findall(r"[월화수목금토일]", m.group(1))]
        return "every week on " + ", ".join(days)
    for ko, en in RECUR_KO:
        if re.fullmatch(ko, t):
            return en
    if (m := re.fullmatch(r"(\d+)\s*(일|주|달|개월)마다", t)):
        unit = {"일": "days", "주": "weeks", "달": "months", "개월": "months"}[m.group(2)]
        return f"every {m.group(1)} {unit}"
    if re.fullmatch(r"every (day|week|month|year|weekday|\d+ (days|weeks|months|years))"
                    r"( on [a-z, ]+)?( when done)?", t):
        return re.sub(r" on (.*)", lambda mm: " on " + ", ".join(d.strip().capitalize() for d in mm.group(1).split(",")), t)
    return None


def next_date(rule: str, base: dt.date, today: dt.date | None = None) -> str | None:
    """The next due date after `base` (from today when the rule ends in 'when done')."""
    r = rule.strip().lower()
    if r.endswith("when done"):
        base, r = today or base, r[:-len("when done")].strip()
    if (m := re.fullmatch(r"every week on ([a-z, ]+)", r)):
        wanted = sorted(DAYS_EN.index(d.strip()) for d in m.group(1).split(",") if d.strip() in DAYS_EN)
        for k in range(1, 8):
            if (base + dt.timedelta(days=k)).weekday() in wanted:
                return (base + dt.timedelta(days=k)).isoformat()
        return None
    if r == "every weekday":
        d = base + dt.timedelta(days=1)
        while d.weekday() >= 5:
            d += dt.timedelta(days=1)
        return d.isoformat()
    m = re.fullmatch(r"every (?:(\d+) )?(day|week|month|year)s?", r)
    if not m:
        return None
    n, unit = int(m.group(1) or 1), m.group(2)
    if unit == "day":
        return (base + dt.timedelta(days=n)).isoformat()
    if unit == "week":
        return (base + dt.timedelta(weeks=n)).isoformat()
    months = n * (12 if unit == "year" else 1)
    y, mo = divmod(base.month - 1 + months, 12)
    y += base.year
    for day in range(base.day, 0, -1):  # Jan 31 + 1 month -> Feb 28/29
        try:
            return dt.date(y, mo + 1, day).isoformat()
        except ValueError:
            continue
    return None


# ---------- quick add: "내일 3시 보고서 #Work !high 매주 월" ----------

def parse_time(tok: str, pm: bool | None = None) -> str | None:
    if (m := re.fullmatch(r"(\d{1,2}):(\d{2})", tok)):
        h, mi = int(m.group(1)), int(m.group(2))
    elif (m := re.fullmatch(r"(\d{1,2})시(?:(\d{1,2})분|반)?", tok)):
        h, mi = int(m.group(1)), int(m.group(2) or (30 if tok.endswith("반") else 0))
        if pm is None and 1 <= h <= 7:
            pm = True  # "3시" at work means 15:00
    elif (m := re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)", tok)):
        h, mi, pm = int(m.group(1)), int(m.group(2) or 0), m.group(3) == "pm"
        if h == 12:
            h = 0 if not pm else 12
    else:
        return None
    if pm and h < 12:
        h += 12
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def parse_quick(text: str, areas: list[str] | None = None, today: dt.date | None = None) -> dict:
    """One line -> fields. Words that are not a date, time, !priority, #area, repeat or ~estimate stay in the text."""
    today = today or util.now().date()
    toks = text.split()
    out = {"text": "", "due": None, "time": None, "priority": None, "area": None, "recur": None, "est": None,
           "start": None, "someday": False, "picked": []}
    keep, i, pm = [], 0, None
    prio = {"!high": "high", "!h": "high", "!1": "high", "!!!": "high", "!mid": "mid", "!m": "mid", "!2": "mid",
            "!!": "mid", "!low": "low", "!l": "low", "!3": "low", "!": "low"}
    while i < len(toks):
        tok, nxt = toks[i], (toks[i + 1] if i + 1 < len(toks) else "")
        low = tok.lower()
        bare = re.sub(r"(까지|에)$", "", tok)
        if low in prio:
            out["priority"] = prio[low]
        elif low in ("someday", "언젠가"):
            out["someday"] = True
        elif low in ("at", "by", "on", "due") and nxt and (parse_time(nxt.lower(), pm) or DUE_WORD.fullmatch(nxt.lower())
                                                         or nxt.lower() in ("next", "this")):
            i += 1  # "at 3pm", "by fri", "on monday": the word goes with what follows
            continue
        elif low == "in" and i + 2 < len(toks) and re.fullmatch(r"\d+", nxt) and \
                re.fullmatch(r"d|days?|w|weeks?", toks[i + 2].lower()) and not out["due"]:
            out["due"] = parse_due(f"in {nxt} {toks[i + 2].lower()}", today)
            out["picked"].append(" ".join(toks[i:i + 3]))
            i += 3
            continue
        elif tok.startswith("#") and areas and (a := next((x for x in areas if x.lower().startswith(tok[1:].lower())
                                                           and len(tok) > 2), None)):
            out["area"] = a
        elif low in ("오전", "am"):
            pm = False
            i += 1
            continue
        elif low in ("오후", "pm", "저녁"):
            pm = True
            i += 1
            continue
        elif (tm := parse_time(bare, pm)) and not out["time"]:
            out["time"] = tm
        elif (m := re.fullmatch(r"~(\d+)(m|분|h|시간)", low)):
            out["est"] = int(m.group(1)) * (60 if m.group(2) in ("h", "시간") else 1)
        elif low.startswith(("매", "격주")) or low == "every" or re.fullmatch(r"\d+(일|주|달|개월)마다", low):
            span = [tok]
            j = i + 1
            if low == "every":
                while j < len(toks) and re.fullmatch(r"\d+|other|and|day|days|week|weeks|month|months|year|years|weekday|"
                                                     rf"on|when|done|({EN_WD_RX}),?", toks[j].lower()):
                    span.append(toks[j])
                    j += 1
                while len(span) > 1 and not normalize_recur(" ".join(span)):  # longest span that reads as a rule
                    span.pop()
                    j -= 1
            elif low.startswith("매주"):
                while j < len(toks) and re.fullmatch(r"[월화수목금토일](요일)?,?", toks[j]):
                    span.append(toks[j])
                    j += 1
            rule = normalize_recur(" ".join(span))
            if rule:
                out["recur"] = rule
                out["picked"].append(" ".join(span))
                i = j
                continue
            keep.append(tok)
        elif low.startswith("미루기:") or low.startswith("start:"):
            try:
                out["start"] = parse_due(tok.split(":", 1)[1], today)
            except ValueError:
                keep.append(tok)
        else:
            due = None
            if low in ("다음주", "다음", "next", "this") and nxt:
                try:
                    if not out["due"]:
                        w = re.sub(r"(까지|에)$", "", nxt)
                        out["due"] = parse_due(f"next {w}" if low != "this" else w, today)
                        out["picked"].append(f"{tok} {nxt}")
                        i += 2
                        continue
                except ValueError:
                    pass
            if due is None and not out["due"]:
                try:
                    due = parse_due(bare, today) if DUE_WORD.fullmatch(bare.lower()) else None
                except ValueError:
                    due = None
            if due and not out["due"]:
                out["due"] = due
            else:
                keep.append(tok)
                i += 1
                continue
        out["picked"].append(tok)
        i += 1
    out["text"] = " ".join(keep)
    return out


def open_tasks(path: Path) -> list[dict]:
    return [t for t in tasks(path) if not t["done"]]


def hidden(t: dict, today: dt.date) -> bool:
    """Deferred (🛫 start date in the future): kept out of today's lists until then."""
    return bool(t.get("start")) and t["start"] > today.isoformat()
