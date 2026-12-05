"""Strings the Python side writes (vault notes, notifications, errors). The UI has its own table in index.html.

`use()` is called by config.load, so the active language follows the loaded config.
"""
LANGS = ("en", "ko")

S: dict[str, dict] = {
    "en": {
        # vault defaults (config values win)
        "board_note": "Board.md", "title": "Work board", "inbox": "### 📥 Inbox", "schedule": "## Schedule",
        "home_title": "Personal board", "home_board_note": "Personal board.md",
        "areas_default": ["Work", "Projects", "Admin", "Other"],
        "todo_parent": "## Tasks", "todo_template": "# TODO\n\n## Tasks\n",
        "private_template": "# Personal tasks\n\n## Tasks\n\n### 📥 Inbox\n",
        "shutdown_heading": "## Wrap-up", "review_heading": "## Board review",
        "focus_heading": "## Focus", "min_n": "{n} min", "focus_end_t": "Time's up",
        "focus_end_b": "{t}: done, a bit more, or split it?", "focus_brk_t": "Break time",
        "focus_brk_b": "{t}: a few minutes away from the screen", "focus_back_t": "Break's over",
        "focus_back_b": "Start the next focus round when you are ready", "sd_reflect": "- 💭 Thoughts", "u_child": "split",
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
        # obsidian board
        "ago_m": "{n}m ago", "ago_h": "{n}h ago", "ago_d": "{n}d ago",
        "approved": "👍 approved", "changes": "✋ changes requested", "direct": "asked directly", "team": "team: ",
        "my_review": "my review {s}", "all_day": "all day", "today": "today", "tomorrow": "tomorrow",
        "empty_day": " · empty",
        "todo_head": "## 📝 My tasks · due in 7 days {soon} · rest {later}",
        "todo_none": "- Nothing due in the next 7 days",
        "todo_later": "> [!todo]- The rest: {n} (by due date, #someday left out)",
        "board_note1": "> [!note]- This note is rewritten on every sync",
        "board_note2": ("> Only checkboxes are read (on the next sync). Ticking my task completes it in TODO.md; "
                        "reply and project lines get hidden (shown again when a new message comes); suggestions: "
                        "`[x]` adopt → TODO.md, `[-]` ignore. Other edits vanish on the next sync."),
        "sync_failed": "> [!warning] Failed this sync: {s} (earlier items kept)",
        "h_today": "## 📅 Today", "no_events": "- No events",
        "h_plan": "## 🎯 Today's plan ({n})", "h_top": "## 🔥 Do now (most urgent)", "h_week": "## 🗓️ Next 7 days",
        "h_due": "## ⏰ Due soon", "h_replies": "## 💬 Replies ({n})", "need_reply": "needs reply", "unread": "unread",
        "h_pr": "## 🔀 PRs · review requests {rev} · mine {mine}",
        "h_jira": "## 🎫 Jira · in progress / due {a} · rest {r}", "jira_rest": "> [!example]- The rest: {n} (recently updated)",
        "h_running": "## 🏃 Running ({n})", "stalled": " · ⚠️ stalled", "claude_session": "Claude session",
        "h_projects": "## 📁 Project open items ({n})",
        "h_sugg": "## ✨ Suggestions ({n}) · `[x]` adopt → TODO.md, `[-]` ignore", "source": "source",
        "h_done": "## ✅ Recently done (7 days)",
        # review (daily note / weekly note lines)
        "sd_done": "- Done: {n}", "sd_daytype": "- Day: {t} (+{n} XP)", "sd_promise": "- First thing next workday: {t}", "day_fire": "On fire", "day_steady": "Steady day", "day_step": "One step", "day_rest": "Rest day", "day_tough": "Hung in there", "auto": ", auto", "sd_plan": "- Today's plan: {n}/{total} done",
        "sd_moved": "- Moved: {n}", "sd_left": "- Plan left unfinished: {n}", "sd_meetings": "- Meetings: {n}: ",
        "wk_range": "- Week {a} ~ {b}", "wk_done": "- Tasks done {n} · PRs, tickets, messages handled {m}",
        "wk_slipped": "- Slipped {n} (past due, still open)", "wk_snoozed": "- Snoozed {n}",
        "wk_new": "- New tasks {n} · new PRs, tickets, messages {m}", "wk_meet": "- Meetings {n} · {h} h",
        "wk_time": "- Time per project (Claude sessions + server jobs, estimate)", "wk_session": "sessions",
        # planner reasons
        "overdue": "{n}d overdue", "overdue_old": "{n}d overdue (stale)", "due_today": "due today",
        "due_tomorrow": "due tomorrow", "prio_high": "high priority", "prio_mid": "medium priority", "doing": "in progress",
        "review_direct": "review asked directly", "review_team": "team review request", "days": "{n}d",
        "ci_fail": "my PR: CI failing", "changes_got": "changes requested", "comments": "{n} review comments",
        "approved_wait": "approved, ready to merge", "reply_wait": "awaiting reply", "reply_d": " {n}d", "reply_h": " {n}h",
        "proj_open": "project open item",
        # todo / app errors
        "bad_due": "Can't read the date: {t!r} (e.g. 2026-12-10, 12/10, tomorrow, +3, fri, next mon)",
        "empty_task": "The task is empty", "pchat_desktop": "Planning with AI runs in the desktop app",
        "bad_name": "Give it a name (one line, not starting with #)", "proj_exists": "A project named {t!r} exists already",
        "proj_missing": "No project named {t!r}", "proj_not_empty": "{t!r} still has {n} tasks: move them to the inbox first",
        "sec_exists": "{t!r} already has a section named {s!r}", "sec_missing": "No section {s!r} in {t!r}",
        "no_task": "That task is not in TODO.md any more", "u_proj": "project change", "u_move": "move",
        "bad_recur": "Can't read the repeat rule: {t!r} (e.g. every day, every mon, every 2 weeks, every 3 days)",
        "nothing_undo": "Nothing to undo", "todo_changed": "TODO.md changed in the meantime; can't undo",
        "no_vault": "No vault set: dopa setup --vault <folder>", "sync_running": "Already syncing",
        "other_sync": "Another sync is running", "no_item": "No such item", "busy": "Syncing; try again in a moment",
        "u_add": "added", "u_done": "done", "u_edit": "edited", "u_hide": "hidden", "u_snooze": "snoozed",
        "u_sugg": "suggestion handled", "u_totodo": "made a task", "u_moves": "wrap-up moves", "u_plan": "plan saved", "u_review": "weekly note written",
        "check_result": "Check result: {t} ({h})",
        "u_steps": "steps added",
        "u_bulk": "bulk change",
        "ai_no_cli": "Claude CLI not found on this PC. Install Claude Code, run `claude`, then /login",
        "ai_cli": "Claude CLI failed. Check that it is logged in (run `claude`, then /login)",
        "ai_bad_output": "The AI answer was not usable. Try again",
        "ai_no_provider": "No AI connected. Settings > AI", "ai_network": "No connection to the AI service. Check the network",
        "ai_bad_key": "The key was not accepted. Check it in Google AI Studio", "ai_quota": "Free quota used up for now. Try again later",
        "ai_busy": "The AI service is busy. Try again in a moment", "ai_refusal": "The AI declined this one. Rephrase the task and try again",
        "ai_truncated": "The answer was cut off. Try again", "ai_bad_request": "The AI service rejected the request",
        "ai_key_format": "That doesn't look like an API key", "ai_no_model": "No suitable model on this account",
        "ai_gpt_state": "Sign-in expired or came from elsewhere. Start ChatGPT sign-in again in Dopa",
        "ai_gpt_denied": "ChatGPT sign-in was cancelled", "ai_gpt_signin": "ChatGPT sign-in needed again (Settings > AI)",
        "ai_gpt_not_eligible": "ChatGPT plan use isn't available for this account or app yet (needs Plus or Pro; preview)",
        "ai_gpt_limit": "ChatGPT usage limit reached. See usage in ChatGPT settings",
        "ai_gpt_unavailable": "ChatGPT is not available right now. Try again later",
        "ai_gpt_done": "Signed in with ChatGPT. You can close this tab and go back to Dopa.",
        # notifications, sources, time log
        "n_review": "🔀 Review request: {t}", "n_sugg": "✨ Suggestion: {t}", "n_more": "\n{n} more",
        "n_title": "Dopa · {n} new", "untitled": "(no title)", "no_text": "(no text)",
        "other": "Other", "server_job": "server job",
        # hotkey
        "hk_name": "Dopa Quick Add", "hk_win": "Start menu shortcut {f} · hotkey {k}", "hk_gnome": "GNOME shortcut {k}",
        "hk_none": "This desktop can't register shortcuts automatically. Bind this command to a key: ",
    },
    "ko": {
        "board_note": "업무 보드.md", "title": "업무 보드", "inbox": "### 📥 자동 수집", "schedule": "## 일정",
        "home_title": "개인 보드", "home_board_note": "개인 보드.md",
        "areas_default": ["업무", "프로젝트", "행정", "기타"],
        "todo_parent": "## 할 일", "todo_template": "# TODO\n\n## 할 일\n",
        "private_template": "# 개인 할 일\n\n## 할 일\n\n### 📥 자동 수집\n",
        "shutdown_heading": "## 하루 마무리", "review_heading": "## 업무 보드 리뷰",
        "focus_heading": "## 집중 기록", "min_n": "{n}분", "focus_end_t": "시간 됐어요",
        "focus_end_b": "{t}: 끝냈나요, 조금 더 할까요, 쪼갤까요?", "focus_brk_t": "쉬는 시간",
        "focus_brk_b": "{t}: 잠깐 화면에서 떨어져요", "focus_back_t": "휴식 끝",
        "focus_back_b": "준비되면 다음 집중을 시작해요", "sd_reflect": "- 💭 회고", "u_child": "쪼개기",
        "weekdays": list("월화수목금토일"),
        "ago_m": "{n}분 전", "ago_h": "{n}시간 전", "ago_d": "{n}일 전",
        "approved": "👍 승인", "changes": "✋ 변경 요청", "direct": "직접 요청", "team": "팀: ",
        "my_review": "내 리뷰 {s}", "all_day": "종일", "today": "오늘", "tomorrow": "내일",
        "empty_day": " · 비어 있음",
        "todo_head": "## 📝 내 할 일 · 7일 안 마감 {soon} · 나머지 {later}",
        "todo_none": "- 7일 안에 마감인 할 일 없음",
        "todo_later": "> [!todo]- 나머지 {n}건 (마감순, 언젠가 #someday 제외)",
        "board_note1": "> [!note]- 이 노트는 동기화마다 새로 씁니다",
        "board_note2": ("> 체크박스만 읽어 갑니다(다음 동기화 때). 내 할 일을 체크하면 TODO.md에서 완료 처리, 답장·남은 일 줄은 숨김"
                        "(새 메시지가 오면 다시 표시), 제안은 `[x]` 채택 → TODO.md, `[-]` 무시. 다른 수정은 다음 동기화 때 사라집니다."),
        "sync_failed": "> [!warning] 이번 동기화 실패: {s} (이전 항목 유지)",
        "h_today": "## 📅 오늘 일정", "no_events": "- 일정 없음",
        "h_plan": "## 🎯 오늘 계획 ({n})", "h_top": "## 🔥 지금 할 것 (긴급도 상위)", "h_week": "## 🗓️ 다음 7일",
        "h_due": "## ⏰ 마감 임박", "h_replies": "## 💬 답장 ({n})", "need_reply": "답장 필요", "unread": "안 읽음",
        "h_pr": "## 🔀 PR · 리뷰 요청 {rev} · 내 PR {mine}",
        "h_jira": "## 🎫 Jira · 진행 중·마감 {a} · 나머지 {r}", "jira_rest": "> [!example]- 나머지 {n}건 (최근 수정순)",
        "h_running": "## 🏃 진행 중 ({n})", "stalled": " · ⚠️ 멈춤", "claude_session": "Claude 세션",
        "h_projects": "## 📁 프로젝트 남은 일 ({n})",
        "h_sugg": "## ✨ 제안 ({n}) · `[x]` 채택 → TODO.md, `[-]` 무시", "source": "출처",
        "h_done": "## ✅ 최근 완료 (7일)",
        "sd_done": "- 끝냄 {n}건", "sd_daytype": "- 오늘: {t} (+{n} XP)", "sd_promise": "- 내일 첫 할 일: {t}", "day_fire": "불꽃 데이", "day_steady": "꾸준한 날", "day_step": "한 걸음", "day_rest": "쉰 날", "day_tough": "버틴 날", "auto": ", 자동", "sd_plan": "- 오늘 계획 {n}/{total} 완료",
        "sd_moved": "- 미룸 {n}건", "sd_left": "- 못 끝낸 계획 {n}건", "sd_meetings": "- 회의 {n}건: ",
        "wk_range": "- 기간 {a} ~ {b}", "wk_done": "- 끝낸 할 일 {n}건 · 처리한 PR·티켓·메시지 {m}건",
        "wk_slipped": "- 밀린 것 {n}건 (마감 지났는데 열려 있음)", "wk_snoozed": "- 미뤄 둔 것 {n}건",
        "wk_new": "- 새로 생긴 할 일 {n}건 · 새 PR·티켓·메시지 {m}건", "wk_meet": "- 회의 {n}건 · {h}시간",
        "wk_time": "- 프로젝트별 시간 (Claude 세션 + 서버 job, 추정)", "wk_session": "세션",
        "overdue": "{n}일 지남", "overdue_old": "{n}일 지남 (오래됨)", "due_today": "오늘 마감",
        "due_tomorrow": "내일 마감", "prio_high": "우선순위 높음", "prio_mid": "우선순위 중간", "doing": "진행 중",
        "review_direct": "리뷰 직접 요청", "review_team": "팀 리뷰 요청", "days": "{n}일째",
        "ci_fail": "내 PR CI 실패", "changes_got": "변경 요청 받음", "comments": "리뷰 코멘트 {n}개",
        "approved_wait": "승인됨, 머지 대기", "reply_wait": "답장 대기", "reply_d": " {n}일", "reply_h": " {n}시간",
        "proj_open": "프로젝트 남은 일",
        "bad_due": "마감일을 읽을 수 없음: {t!r} (예: 2026-12-10, 12/10, 내일, +3, 금, 다음주 월)",
        "empty_task": "할 일 내용이 비어 있음", "pchat_desktop": "AI와 계획하기는 PC 앱에서 돼요",
        "bad_name": "이름을 적어 주세요 (한 줄, #으로 시작하지 않게)", "proj_exists": "{t!r} 프로젝트가 이미 있어요",
        "proj_missing": "{t!r} 프로젝트가 없어요", "proj_not_empty": "{t!r}에 할 일이 {n}개 남아 있어요: 먼저 받은 일함으로 옮겨야 해요",
        "sec_exists": "{t!r}에 {s!r} 섹션이 이미 있어요", "sec_missing": "{t!r}에 {s!r} 섹션이 없어요",
        "no_task": "그 할 일이 TODO.md에 더 이상 없어요", "u_proj": "프로젝트 변경", "u_move": "이동",
        "bad_recur": "반복 규칙을 읽을 수 없음: {t!r} (예: 매일, 매주 월, 격주, 3일마다)",
        "nothing_undo": "되돌릴 것이 없음", "todo_changed": "TODO.md가 그 사이 바뀌어 되돌릴 수 없음",
        "no_vault": "vault가 설정되지 않음: dopa setup --vault <폴더>", "sync_running": "이미 동기화 중",
        "other_sync": "다른 동기화가 돌고 있음", "no_item": "항목 없음", "busy": "동기화 중이라 잠시 뒤에 다시",
        "u_add": "추가", "u_done": "완료", "u_edit": "수정", "u_hide": "숨김", "u_snooze": "미루기",
        "u_sugg": "제안 처리", "u_totodo": "할 일 만들기", "u_moves": "마무리 옮기기", "u_plan": "계획 저장", "u_review": "주간 노트 쓰기",
        "check_result": "결과 확인: {t} ({h})",
        "u_steps": "단계 추가",
        "u_bulk": "일괄 변경",
        "ai_no_cli": "이 PC에서 claude CLI를 찾지 못했어요. Claude Code를 설치하고 `claude` 실행 후 /login 하세요",
        "ai_cli": "claude CLI 실행에 실패했어요. 로그인돼 있는지 확인하세요 (`claude` 실행 후 /login)",
        "ai_bad_output": "AI 답을 쓸 수 없었어요. 다시 해 보세요",
        "ai_no_provider": "연결된 AI가 없어요. 설정 > AI", "ai_network": "AI 서비스에 연결할 수 없어요. 네트워크를 확인하세요",
        "ai_bad_key": "키가 거부됐어요. Google AI Studio에서 확인하세요", "ai_quota": "무료 사용량을 다 썼어요. 잠시 뒤에 다시 해 보세요",
        "ai_busy": "AI 서비스가 바빠요. 잠시 뒤에 다시 해 보세요", "ai_refusal": "AI가 이 요청을 거절했어요. 할 일을 바꿔 적고 다시 해 보세요",
        "ai_truncated": "답이 중간에 끊겼어요. 다시 해 보세요", "ai_bad_request": "AI 서비스가 요청을 받지 않았어요",
        "ai_key_format": "API 키 형식이 아니에요", "ai_no_model": "이 계정에서 쓸 수 있는 모델이 없어요",
        "ai_gpt_state": "로그인이 만료됐거나 다른 곳에서 왔어요. Dopa에서 ChatGPT 로그인을 다시 시작하세요",
        "ai_gpt_denied": "ChatGPT 로그인을 취소했어요", "ai_gpt_signin": "ChatGPT에 다시 로그인해야 해요 (설정 > AI)",
        "ai_gpt_not_eligible": "이 계정이나 앱에서는 아직 ChatGPT 요금제를 쓸 수 없어요 (Plus 이상, 미리보기)",
        "ai_gpt_limit": "ChatGPT 사용 한도에 닿았어요. ChatGPT 설정에서 사용량을 확인하세요",
        "ai_gpt_unavailable": "지금은 ChatGPT를 쓸 수 없어요. 잠시 뒤에 다시 해 보세요",
        "ai_gpt_done": "ChatGPT로 로그인했어요. 이 탭을 닫고 Dopa로 돌아가세요.",
        "n_review": "🔀 리뷰 요청: {t}", "n_sugg": "✨ 제안: {t}", "n_more": "\n외 {n}건",
        "n_title": "Dopa · 새 항목 {n}", "untitled": "(제목 없음)", "no_text": "(내용 없음)",
        "other": "기타", "server_job": "서버 job",
        "hk_name": "Dopa 빠른 추가", "hk_win": "시작 메뉴 바로가기 {f} · 단축키 {k}", "hk_gnome": "GNOME 단축키 {k}",
        "hk_none": "이 데스크톱은 자동 등록을 지원하지 않음. 이 명령을 단축키에 연결하세요: ",
    },
}

_cur = "en"


def use(lang: str | None):
    global _cur  # noqa: PLW0603
    _cur = lang if lang in LANGS else "en"


def current() -> str:
    return _cur


def t(key: str, lang: str | None = None, **kw):
    v = S[lang if lang in LANGS else _cur].get(key, S["en"].get(key, key))
    return v.format(**kw) if kw and isinstance(v, str) else v


def variants(key: str) -> list:
    """The key's value in the current language first, then the others (to find headings an older note has)."""
    return [t(key)] + [S[x][key] for x in LANGS if x != _cur and S[x][key] != t(key)]
