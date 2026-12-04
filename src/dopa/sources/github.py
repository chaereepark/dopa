"""GitHub PRs via `gh api graphql` (no tokens spent): my open PRs, and review requests that moved recently."""
import datetime as dt
import json
import shutil
import subprocess

FAIL = ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE")
RUNNING = ("PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED")

PR_FIELDS = """
... on PullRequest {
  number title url isDraft reviewDecision mergeStateStatus updatedAt createdAt
  author { login } repository { nameWithOwner }
  reviewThreads(first: 100) { nodes { isResolved } }
  reviews(last: 50) { nodes { author { login } state submittedAt } }
  reviewRequests(first: 30) { nodes { requestedReviewer { __typename ... on User { login } ... on Team { name } } } }
  commits(last: 1) { nodes { commit { statusCheckRollup { contexts(first: 100) { nodes {
    __typename ... on CheckRun { name status conclusion } ... on StatusContext { context state } } } } } } }
}"""

QUERY = """query($mine: String!, $review: String!) {
  viewer { login }
  mine: search(query: $mine, type: ISSUE, first: 50) { nodes { %s } }
  review: search(query: $review, type: ISSUE, first: 100) { nodes { %s } }
}""" % (PR_FIELDS, PR_FIELDS)


def _gh(*args) -> str:
    if not shutil.which("gh"):
        raise RuntimeError("gh CLI not found")
    p = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip()[-300:])
    return p.stdout


def _latest(reviews, keep):
    by = {}
    for r in reviews:
        login = (r.get("author") or {}).get("login")
        if login and keep(login) and (login not in by or r["submittedAt"] > by[login]["submittedAt"]):
            by[login] = r
    return by


def to_item(pr: dict, role: str, me: str, my_teams: list, gh_cfg: dict) -> dict:
    gates, bots = gh_cfg.get("review_gates") or [], gh_cfg.get("bot_reviewers") or []
    repo, n = pr["repository"]["nameWithOwner"], pr["number"]
    meta = {"role": role, "number": n, "repo": repo, "author": (pr.get("author") or {}).get("login"),
            "draft": pr["isDraft"], "state": pr.get("reviewDecision"), "merge": pr.get("mergeStateStatus"),
            "updated": pr["updatedAt"], "created": pr["createdAt"]}
    reviews = pr["reviews"]["nodes"]
    requests = [r["requestedReviewer"] for r in pr["reviewRequests"]["nodes"] if r.get("requestedReviewer")]
    if role == "mine":
        commit = (pr["commits"]["nodes"] or [{}])[0].get("commit") or {}
        ctxs = ((commit.get("statusCheckRollup") or {}).get("contexts") or {}).get("nodes") or []
        checks = []
        for c in ctxs:
            if c["__typename"] == "StatusContext":
                checks.append((c["context"], c["state"]))
            else:
                checks.append((c["name"], c["conclusion"] if c["status"] == "COMPLETED" else "PENDING"))
        ci = [(k, r) for k, r in checks if k not in gates and r not in ("SKIPPED", "NEUTRAL")]
        failed = sorted({k for k, r in ci if r in FAIL})
        meta.update(
            ci=None if not ci else "fail" if failed else "running" if any(r in RUNNING for _, r in ci) else "pass",
            ci_failed=failed,
            threads_open=sum(1 for t in pr["reviewThreads"]["nodes"] if not t["isResolved"]),
            gates={k: r for k, r in checks if k in gates},
            bots={b: r["state"] for b, r in _latest(reviews, lambda x: x in bots).items()},
            reviewers=[{"login": k, "state": r["state"]}
                       for k, r in _latest(reviews, lambda x: x != me and x not in bots).items()],
            pending=[r.get("login") or r.get("name") for r in requests])
    else:
        meta.update(direct=any(r.get("login") == me for r in requests),
                    teams=[r["name"] for r in requests if r["__typename"] == "Team" and r["name"] in my_teams],
                    my_review=(_latest(reviews, lambda x: x == me).get(me) or {}).get("state"))
    return {"id": f"gh-{repo.replace('/', '-')}-{n}", "source": "github", "title": pr["title"], "url": pr["url"],
            "due": None, "when": pr["updatedAt"], "meta": meta}


def fetch(cfg: dict, ctx=None) -> list[dict]:
    gh_cfg = cfg.get("github") or {}
    since = (dt.date.today() - dt.timedelta(days=int(gh_cfg.get("review_days", 14)))).isoformat()
    data = json.loads(_gh("api", "graphql", "-f", f"query={QUERY}",
                          "-f", "mine=is:pr is:open archived:false author:@me",
                          "-f", f"review=is:pr is:open draft:false archived:false review-requested:@me updated:>={since}"))
    if data.get("errors"):
        raise RuntimeError(str(data["errors"])[:300])
    d = data["data"]
    me = d["viewer"]["login"]
    teams = json.loads(_gh("api", "user/teams", "--paginate", "-q", "[.[].name]").replace("][", ",") or "[]")
    items = {}
    for role in ("mine", "review"):
        for pr in d[role]["nodes"]:
            if pr:
                it = to_item(pr, role, me, teams, gh_cfg)
                items.setdefault(it["id"], it)
    return list(items.values())
