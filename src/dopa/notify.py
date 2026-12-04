"""Desktop notifications, at most once per thing (state['notified'])."""
import shutil
import subprocess
import sys

from . import util
from .i18n import t as _t


def send(title: str, body: str):
    try:
        if sys.platform == "win32":
            ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]"
                  " > $null; $t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1);"
                  " $x = $t.GetElementsByTagName('text'); $x.Item(0).AppendChild($t.CreateTextNode($env:WB_T)) > $null;"
                  " $x.Item(1).AppendChild($t.CreateTextNode($env:WB_B)) > $null;"
                  " [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Dopa')"
                  ".Show([Windows.UI.Notifications.ToastNotification]::new($t))")
            import os  # noqa: PLC0415
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], env={**os.environ, "WB_T": title, "WB_B": body},
                           capture_output=True, timeout=20, check=False)
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", "-a", "Dopa", title, body], capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def collect(st: dict, events: dict, today: str) -> list[tuple[str, str]]:
    """(key, line) for everything worth a ping this run that was not pinged before."""
    items, out = st["items"], []
    for iid in events.get("new", []):
        it = items.get(iid)
        if not it:
            continue
        m = it.get("meta") or {}
        if it["source"] == "github" and m.get("role") == "review":
            out.append((f"new:{iid}", _t("n_review", t=it["title"])))
        elif it["source"] in ("gmail", "slack") and not m.get("waiting") and (it["source"] == "slack" or m.get("reply")):
            out.append((f"new:{iid}", f"💬 {m.get('from')}: {it['title'][:60]}"))
    for it in items.values():
        if it["source"] == "jira" and it["status"] == "open" and it.get("due"):
            from .obsidian import dday  # noqa: PLC0415
            d = dday(it["due"], util.now().date())
            if d in ("D-day", "D-1") or d.startswith("D+"):
                out.append((f"due:{it['id']}:{today}", f"⏰ {d} {it['meta']['key']} {it['title']}"))
    for s in events.get("suggested", []):
        out.append((f"sug:{s['id']}", _t("n_sugg", t=s["text"])))
    return [(k, v) for k, v in out if k not in st["notified"]]


def deliver(st: dict, pings: list[tuple[str, str]], quiet: bool = False):
    if not pings:
        return
    if not quiet:
        body = "\n".join(v for _, v in pings[:6]) + (_t("n_more", n=len(pings) - 6) if len(pings) > 6 else "")
        send(_t("n_title", n=len(pings)), body)
    ts = util.iso()
    for k, _ in pings:
        st["notified"][k] = ts
    if len(st["notified"]) > 2000:
        for k in sorted(st["notified"], key=st["notified"].get)[:-1500]:
            del st["notified"][k]
