"""Builds a fictional Dopa setup (vault + state + config) for screenshots and the README GIF.

Every name, address and repository here is made up. Usage:
    python tools/demo_data.py /tmp/dopa-demo --lang en
    DOPA_CONFIG=/tmp/dopa-demo/config.json DOPA_STATE_DIR=/tmp/dopa-demo/state dopa app --no-window
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from dopa import merge, store, suggest, util  # noqa: E402  pylint: disable=wrong-import-position

TEXT = {
    "en": {
        "areas": ["Work", "Projects", "Admin", "Other"],
        "todo": [
            ("Work", "Draft the Q3 roadmap slides ⏫", 1, None),
            ("Work", "Review onboarding checklist for new hires", 0, "14:00"),
            ("Work", "Reply to vendor about invoice #42", -2, None),
            ("Projects", "Write tests for the CSV importer #o1-kr1", 2, None),
            ("Projects", "Benchmark the search index rebuild ⏱ 60m #o1-kr2", 4, None),
            ("Admin", "Book flights for the team offsite", 6, None),
            ("Other", "Read 'Designing Data-Intensive Applications' ch. 5 #someday", None, None),
            ("Other", "Maybe a dark mode for the export page? #park", None, None),
            ("Work", "Get the Q3 budget sign-off from finance #waiting", 3, None),
        ],
        "slack_wait": ("Could you send me the staging logs from Tuesday?", "Mia Chen", 26 * 60),
        "focus": [("Draft the Q3 roadmap slides", "09:40", "10:05", 25, "split"), ("Reply to vendor about invoice #42", "11:00", "11:20", 20, "done")],
        "okr": ["- o1: Ship the importer v2", "- o1-kr1: 90% test coverage", "- o1-kr2: rebuild under 5 min"],
        "status": ["- [ ] Compare parser speed on the 2 GB sample", "- [ ] Write the migration note"],
        "mail": [("Contract renewal: questions on section 4", "Alex Kim", 20, True),
                 ("Can you share the latest metrics deck?", "Priya Nair", 3, True)],
        "slack": [("@you can you take a look at the release notes draft?", "Sam Lee", "#release", 5),
                  ("Quick question about the API rate limits", "Mia Chen", None, 30)],
        "prs": [("Add retry with backoff to the uploader", "review", True, None),
                ("Cache parsed headers between runs", "mine", None, "fail"),
                ("Fix timezone in weekly report", "mine", None, "pass")],
        "jira": [("DEMO-128", "Importer drops rows with empty IDs", 1, "In Progress", "indeterminate"),
                 ("DEMO-131", "Document the export API", 5, "To Do", "new")],
        "events": [("Team standup", 10, 0, 15), ("Design review: importer v2", 13, 30, 60),
                   ("1:1 with Jordan", 16, 0, 30)],
        "running": [("Nightly index rebuild (staging)", "build-1", "62%")],
        "sugg": [("Send Priya the metrics deck before Friday", 3), ("Add the rate-limit FAQ to the API docs", None)],
        "project": "Importer-v2",
        # extra projects for the Projects page: (name, colour, emoji, [(section, [(text, due days or None, done)])])
        "lists": [("Website relaunch", "sky", None, [(None, [("Collect feedback from the beta group", 2, False)]),
                                                     ("Design", [("Pick the new type scale", 1, False), ("Draft the pricing page", 5, False),
                                                                 ("Moodboard for the hero", None, True)]),
                                                     ("Build", [("Set up preview deploys", 3, False)])]),
                  ("Home", None, "🏠", [("Errands", [("Renew the parking permit", 4, False), ("Return the library books", 0, False)])])],
    },
    "ko": {
        "areas": ["업무", "프로젝트", "행정", "기타"],
        "todo": [
            ("업무", "3분기 로드맵 슬라이드 초안 ⏫", 1, None),
            ("업무", "신규 입사자 온보딩 체크리스트 검토", 0, "14:00"),
            ("업무", "거래처 송장 #42 회신", -2, None),
            ("프로젝트", "CSV 임포터 테스트 작성 #o1-kr1", 2, None),
            ("프로젝트", "검색 인덱스 재구축 벤치마크 ⏱ 60m #o1-kr2", 4, None),
            ("행정", "팀 워크숍 항공권 예약", 6, None),
            ("기타", "데이터 중심 애플리케이션 설계 5장 읽기 #someday", None, None),
            ("기타", "내보내기 화면에 다크 모드가 있으면? #park", None, None),
            ("업무", "재무팀 3분기 예산 승인 받기 #waiting", 3, None),
        ],
        "slack_wait": ("화요일 스테이징 로그 보내주실 수 있나요?", "최민준", 26 * 60),
        "focus": [("3분기 로드맵 슬라이드 초안", "09:40", "10:05", 25, "split"), ("거래처 송장 #42 회신", "11:00", "11:20", 20, "done")],
        "okr": ["- o1: 임포터 v2 출시", "- o1-kr1: 테스트 커버리지 90%", "- o1-kr2: 재구축 5분 이내"],
        "status": ["- [ ] 2GB 샘플로 파서 속도 비교", "- [ ] 마이그레이션 노트 작성"],
        "mail": [("계약 갱신: 4항 관련 문의", "김지훈", 20, True), ("최신 지표 자료 공유 부탁드려요", "이수민", 3, True)],
        "slack": [("@you 릴리스 노트 초안 한번 봐주실 수 있나요?", "박서연", "#release", 5),
                  ("API 호출 제한 관련 질문이 있어요", "최민준", None, 30)],
        "prs": [("업로더에 재시도와 백오프 추가", "review", True, None), ("실행 간 파싱한 헤더 캐시", "mine", None, "fail"),
                ("주간 리포트 시간대 수정", "mine", None, "pass")],
        "jira": [("DEMO-128", "ID가 빈 행을 임포터가 누락함", 1, "진행 중", "indeterminate"),
                 ("DEMO-131", "내보내기 API 문서화", 5, "할 일", "new")],
        "events": [("팀 스탠드업", 10, 0, 15), ("디자인 리뷰: 임포터 v2", 13, 30, 60), ("조던과 1:1", 16, 0, 30)],
        "running": [("야간 인덱스 재구축 (staging)", "build-1", "62%")],
        "sugg": [("금요일 전에 수민님께 지표 자료 보내기", 3), ("API 문서에 호출 제한 FAQ 추가", None)],
        "project": "Importer-v2",
        "lists": [("웹사이트 개편", "sky", None, [(None, [("베타 그룹 피드백 모으기", 2, False)]),
                                              ("디자인", [("새 글자 크기 체계 정하기", 1, False), ("가격 페이지 초안", 5, False),
                                                        ("히어로 무드보드", None, True)]),
                                              ("개발", [("미리보기 배포 설정", 3, False)])]),
                  ("집", None, "🏠", [("심부름", [("주차 허가 갱신", 4, False), ("도서관 책 반납", 0, False)])])],
    },
}


def build(out: Path, lang: str):
    T = TEXT[lang]
    now = util.now().replace(second=0, microsecond=0)
    today = now.date()
    vault = out / "vault"
    (vault / "Projects" / T["project"]).mkdir(parents=True, exist_ok=True)
    d = lambda n: (today + dt.timedelta(days=n)).isoformat()  # noqa: E731
    ago = lambda m: util.iso(now - dt.timedelta(minutes=m))  # noqa: E731

    lines = ["# TODO", "", "## Tasks" if lang == "en" else "## 할 일", ""]
    for area in T["areas"]:
        lines += [f"### {area}"]
        for a, text, due, time in T["todo"]:
            if a == area:
                lines.append(f"- [ ] {time + ' ' if time else ''}{text}" + (f" 📅 {d(due)}" if due is not None else "")
                             + f" ➕ {d(-3)}")
        if area == T["areas"][0]:
            lines.append(f"- [x] {T['todo'][0][1].replace(' ⏫', '')} (v0) ✅ {d(-1)}")
        lines.append("")
    for name, _, _, secs in T["lists"]:
        lines.append(f"### {name}")
        for sec, items in secs:
            if sec:
                lines.append(f"#### {sec}")
            for text, due, done in items:
                lines.append(f"- [{'x' if done else ' '}] {text}" + (f" 📅 {d(due)}" if due is not None else "") + f" ➕ {d(-3)}"
                             + (f" ✅ {d(-1)}" if done else ""))
        lines.append("")
    (vault / "TODO.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (vault / "OKR.md").write_text("\n".join(T["okr"]) + "\n", encoding="utf-8")
    (vault / "Projects" / T["project"] / "STATUS.md").write_text("# Status\n\n" + "\n".join(T["status"]) + "\n",
                                                                  encoding="utf-8")

    st = store.load(vault / ".workboard" / "state.json")
    mail = [{"id": f"mail-demo{i}", "source": "gmail", "title": s, "url": None, "due": None, "when": ago(h * 60),
             "meta": {"from": f, "snippet": "", "reply": r, "unread": True, "count": 2, "last_id": f"m{i}"}}
            for i, (s, f, h, r) in enumerate(T["mail"])]
    slack = [{"id": f"slack-demo{i}", "source": "slack", "title": t, "url": None, "due": None, "when": ago(m),
              "meta": {"from": f, "channel": c, "dm": c is None, "ts": "0", "text": t}}
             for i, (t, f, c, m) in enumerate(T["slack"])]
    wt, wf, wm = T["slack_wait"]
    slack.append({"id": "slack-wait-demo", "source": "slack", "title": wt, "url": None, "due": None, "when": ago(wm),
                  "meta": {"from": wf, "channel": None, "dm": True, "ts": "0", "text": wt, "waiting": True}})
    prs = []
    for i, (t, role, direct, ci) in enumerate(T["prs"]):
        meta = {"role": role, "number": 100 + i, "repo": "example/importer", "author": "you" if role == "mine" else
                "sam-lee", "draft": False, "state": None, "merge": "CLEAN", "updated": ago(90 * (i + 1)),
                "created": ago(3000)}
        meta.update(direct=direct, teams=[], my_review=None) if role == "review" else meta.update(
            ci=ci, ci_failed=["unit-tests"] if ci == "fail" else [], threads_open=0, gates={}, bots={}, reviewers=[],
            pending=["jordan-p"] if ci == "pass" else [])
        prs.append({"id": f"gh-example-importer-{100 + i}", "source": "github", "title": t,
                    "url": f"https://github.com/example/importer/pull/{100 + i}", "due": None, "when": ago(90 * (i + 1)),
                    "meta": meta})
    jira = [{"id": f"jira-{k}", "source": "jira", "title": t, "url": None, "due": d(due), "when": ago(600),
             "meta": {"key": k, "status": s, "category": c, "priority": "Medium", "issuetype": "Task", "subtask": False,
                      "updated": ago(600), "parent": None}} for k, t, due, s, c in T["jira"]]
    tz = now.tzinfo
    cal = []
    for i, (t, h, m, mins) in enumerate(T["events"]):
        s = dt.datetime.combine(today, dt.time(h, m), tz)
        cal.append({"id": f"cal-demo{i}", "source": "calendar", "title": t, "url": None, "due": None,
                    "when": s.isoformat(), "start": s.isoformat(), "end": (s + dt.timedelta(minutes=mins)).isoformat(),
                    "all_day": False, "meta": {"location": None, "meet": None, "response": "accepted"}})
    run = [{"id": f"run-job-{h}-1", "source": "running", "title": t, "url": None, "due": None, "when": ago(95),
            "meta": {"kind": "job", "host": h, "job_kind": "build", "progress": p, "eta": None, "log": None,
                     "stall": None}} for t, h, p in T["running"]]
    for src, fresh in (("gmail", mail), ("slack", slack), ("github", prs), ("jira", jira), ("calendar", cal),
                       ("running", run)):
        merge.apply(st["items"], src, fresh, now)
        st["sync"]["sources"][src] = {"ok": True, "at": util.iso(now), "count": len(fresh)}
    st["sync"]["last_run"] = util.iso(now - dt.timedelta(minutes=12))
    st["focus"] = {today.isoformat(): [{"title": t, "start": a, "end": b, "min": m, "result": r} for t, a, b, m, r in T["focus"]]}
    for text, due in T["sugg"]:
        suggest.add(st, text, due=d(due) if due is not None else None, frm=T["mail"][1][1])
    for w in range(8):  # a few weeks of history for the stats page
        day = (today - dt.timedelta(weeks=w, days=1)).isoformat()
        st["stats"][day] = {"demo-pc": {"at": f"{day}T18:00:00+00:00", "open_todos": 9 + w % 3, "overdue": (w * 3) % 4,
                                        "done_todos": 3 + (w * 5) % 4, "done_items": 6 + (w * 7) % 5,
                                        "reply_hours": [2 + w % 3, 5, 1.5]}}
    st["timelog"]["demo-pc"] = {"at": util.iso(now), "jobs": {}, "sessions": {
        d(-i): {T["project"]: 95 - 10 * i, "docs-site": 30 + 5 * i, "api-gateway": 20} for i in range(5)}}
    st["projects"] = {name: {"color": color, "emoji": emoji, "at": util.iso(now)} for name, color, emoji, _ in T["lists"]}
    store.save(st, vault / ".workboard" / "state.json")

    cfg = {"vault": str(vault), "lang": lang, "my_emails": ["you@example.com"],
           "projects_globs": ["Projects/**/STATUS.md"],
           "sources": {k: True for k in ("github", "jira", "gmail", "calendar", "slack", "projects", "running",
                                         "suggest")}}
    (out / "state").mkdir(parents=True, exist_ok=True)
    # no sync when the window opens: the demo must never call gh / claude
    (out / "state" / "ui.json").write_text(json.dumps({"auto_local": False}), encoding="utf-8")
    (out / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DOPA_CONFIG={out / 'config.json'} DOPA_STATE_DIR={out / 'state'} dopa app")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--lang", choices=("en", "ko"), default="en")
    a = ap.parse_args()
    build(a.out, a.lang)


if __name__ == "__main__":
    main()
