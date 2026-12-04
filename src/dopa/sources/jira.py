"""Jira tickets assigned to me, via the Atlassian connector."""
from .. import claude

TOOL = "mcp__claude_ai_Atlassian__searchJiraIssuesUsingJql"
FIELDS = ["summary", "status", "priority", "duedate", "assignee", "updated", "issuetype", "parent"]


def to_item(n: dict) -> dict:
    f = n.get("fields") or {}
    st = f.get("status") or {}
    it = f.get("issuetype") or {}
    par = f.get("parent")
    return {"id": f"jira-{n['key']}", "source": "jira", "title": f.get("summary") or n["key"], "url": n.get("webUrl"),
            "due": f.get("duedate"), "when": f.get("updated"),
            "meta": {"key": n["key"], "status": st.get("name"), "category": (st.get("statusCategory") or {}).get("key"),
                     "priority": (f.get("priority") or {}).get("name"), "issuetype": it.get("name"),
                     "subtask": bool(it.get("subtask")), "updated": f.get("updated"),
                     "parent": {"key": par["key"], "summary": (par.get("fields") or {}).get("summary")} if par else None}}


def parse(results) -> list[dict]:
    out = {}
    for _inp, data in results:
        issues = data.get("issues") or {}
        for n in issues if isinstance(issues, list) else issues.get("nodes") or []:
            out[n["key"]] = to_item(n)
    return list(out.values())


def fetch(cfg: dict, ctx=None) -> list[dict]:
    if not cfg.get("jira_cloud"):
        raise RuntimeError("jira_cloud not set")
    prompt = (f'Call searchJiraIssuesUsingJql with cloudId "{cfg["jira_cloud"]}", jql "{cfg["jira_jql"]}", '
              f'fields {FIELDS}, maxResults 100. If the result says there is a next page, call it again for that '
              f'page, until there are no more pages. Then reply "done".')
    run = claude.run_tools(cfg, prompt, [TOOL])
    if ctx is not None:
        ctx.update(cost_usd=run.cost_usd, calls=sum(1 for c in run.calls if c[0] == TOOL))
    res = claude.results(run, TOOL)
    if not res:
        raise RuntimeError("searchJiraIssuesUsingJql was not called")
    return parse(res)
