# Changelog

Dopa has no version numbers yet: every push to `main` replaces the rolling
[`dev` build](https://github.com/chaereepark/dopa/releases/tag/dev).

## Unreleased
- 하루 마무리: day types and XP. Dopa proposes the day's type from what happened (불꽃 데이 5+ done or 80% of the plan, 버틴 날 when 4h+ of meetings or 3+ moves but something done, 꾸준한 날 2–4, 한 걸음 1, 쉰 날 0); the five animated buddies let you pick another. Writing the wrap-up records base points + 5 per task + 2 per handled item (max +30) + a streak bonus (2 per day, max +20); nothing is ever taken away and weekends do not break the streak. A reward sheet shows the buddy, the points and the level bar filling (level n→n+1 costs 100 + 50 n). Points sync between devices (newer per day), undo removes them, and the daily note gets `dopa_day_type`, `dopa_xp`, `dopa_level`. Reduced motion stops the animations.
- Settings: menu visibility moved to its own 메뉴 편집 screen (one row in Settings says how many are hidden; the drawer's hidden-count link opens it; back returns to Settings).
- Notes Dopa writes are easier for an LLM wiki or Dataview to read: the daily note gets front matter `type`, `date`, `dopa_done`, `dopa_projects` on wrap-up and the weekly note `type`, `week`, `start`, `end`, `dopa_done`, `dopa_projects` (existing keys kept; `type`/`date` never overwritten); finished tasks carry `(project: …)` and the weekly review a per-project count line.
- Fixed: on Windows' coarse clock a phone's second breakdown request could carry the same time as the PC's answer and be lost in the merge.
- AI와 계획하기 (desktop): a project's page has a chat panel. The AI reads the project's tasks, the vault notes that match its name (STATUS / README first; the list is shown and editable), recent daily-log lines about it and the next two weeks (work hours, meetings, what is already due), suggests the next pieces of work citing the note, and on request splits them into 5–60 minute steps placed on days and times. The plan is an editable card; adding it puts the steps under the project with due date, time and ⏱, one undo. The chat stays on this PC; the claude CLI is used when present, else the AI picked in Settings.
- Menus hide themselves: entries not opened for 14 days leave the drawer (ones with something new stay); Settings > 메뉴 sets each to 자동 / 보이기 / 숨기기, and the drawer says how many are hidden.
- Header: the wordmark alone, in one colour.
- Gemini: the paste box is always shown under the card, and Dopa still connects a copied key after Android reloads the page while the key page is open. ChatGPT sign-in is not offered on the phone (OpenAI admits phone apps only with a client it registered) and says so; the sign-in result page now shows the reason code.
- 대충 적기 / Brain dump: a chip in the add sheet opens a note box; write several things at once, roughly. AI splits it into tasks and picks each one's project and due date (counted from today); a preview lets you fix titles, projects and dates or drop rows before 넣기 adds them all with one undo. With no AI connected (or on the phone with only the PC's claude) it splits by lines, commas and bullets and reads each piece like the add bar.
- First screen: 오늘 shows the one task to start plus the next two; the plan, the rest of the urgency list, due-soon tasks and replies wait behind one "나머지 N개" fold (remembered).
- 프로젝트: each project in the list shows its next step (in progress first, then the nearest due date); a project with none says so in red.
- Shorter menu: 할 일 = 목록 · 프로젝트 · 캘린더. 계획, 하루 마무리, 주간 리뷰, 칸반, 집중 타이머, 진행 중, 프로젝트 노트, 통계 moved into a folded 더보기 group.
- Gemini: "Google에서 키 받기" opens the AI Studio key page; copy the key there and come back, and Dopa connects it by itself (phone: reads the clipboard on return and clears it; desktop: the local server reads the clipboard). Only text shaped like a Gemini key (`AIza…`) is taken, and only within 15 minutes of tapping the button. Pasting by hand is still under 직접 붙여넣기.
- ChatGPT sign-in: the host id is now a `urn:uuid:` value as OpenAI requires (the sign-in page refused the old one).
- 잘게 쪼개기 / Break it down: from the task ⋯ menu, the task panel or the add sheet, AI splits a task into 3–8 concrete steps (first step ≤10 min, verbs, no "research"), asking up to 3 multiple-choice questions first (at most 2 rounds; 건너뛰기 lets it assume). The preview lets you edit titles and minutes, drop and reorder steps; 추가 adds them as sub-tasks with ⏱ estimates, undoable. Settings > AI connects ChatGPT (Sign in with ChatGPT, preview), a Gemini API key, or the PC's `claude` CLI; the first connected one is used unless you pick. On the phone, Claude requests go as a job through the vault and the desktop app answers it. Keys and tokens stay in the local state folder (0600).
- Rounder buddy: the hexagon body (header logo, icons) and the score badges have softer, rounder corners.
- Android: R8 shrinking off and the SQLite library back in, as the slim release APK closed at start (about 2 MB bigger).
- Android: a startup failure shows its error instead of closing the app, a crash is shown on the next start, and a WebView renderer crash reloads the page.

- Android: the back gesture closes the open menu, dialog, task panel, add sheet, search or page list first, then returns to the previous page; at the first page it asks "한 번 더 누르면 종료" and a second back within 2 s leaves the app.
- Phone restyle (grey page, white sections): light grey background with 20px-radius white blocks and no borders, grey text steps, bold 26px titles in the sans, 60px rows, filled grey secondary buttons and chips (selected = accent), full-width 52px main buttons, round checkboxes, menus / details / help as bottom sheets with a grab handle, press feedback; inbox text no longer drawn at 65% opacity.
- Projects page (할 일 → 프로젝트), modelled on TickTick's lists: smart lists (받은 일함, 오늘, 다음 7일, 전체, 완료) with counts, then your projects with a colour dot or emoji, open count and progress; a project shows its `####` sections (foldable, with counts), an inline "+ 할 일 추가" per section, "+ 섹션 추가" and completed tasks folded at the bottom. Project ⋯: rename, colour, emoji, add section, show/hide completed, move up/down, archive, delete (tasks go to the inbox after a confirm). Task ⋯ and the task panel gain 프로젝트로 이동 (any project or section, subtasks and 🔁 kept); task ⋯ also gets 우선순위 and 삭제. The add sheet has a project chip that defaults to the project page it was opened from. Projects are TODO.md's `### ` headings and sections `#### ` headings; colour / emoji / order / archive live in `.workboard/state.json`. The old "Projects" page (STATUS note items) is now "Project notes" (프로젝트 노트).
- Phone: the running timer is a honey card with large time and a filled 끝냈어요; inbox rows show 처리함 + 내일로 with the rest under ⋯; "to task" icon is a plus-list and Today rows show their source icon; one word for snoozing (미루기 / 미룬 것) and the toast says where it went; menus and plain toasts close on page change.
- Phone: tap the urgency hexagon to see how its score adds up; the add sheet has a short placeholder, a tappable syntax hint, "메모" instead of "주차" and a scrolling row of due chips; the 회사/집 switch in the header is lighter.

- Phone: the page area fills the screen height; the Plan confirm bar is pinned to the bottom (opaque, safe-area padding) and each plan row shows its duration and ↑/↓ only when tapped (selected); List filters are one scrolling row and hide empty ones; the month calendar has a colour legend; the Focus title box uses the app's input style; Kanban drops the column heading the switch already names; Waiting rows put their chips under the title.
- Android: `Dopa.apk` 43.4 MB → 22.7 MB: 64-bit ARM only (the Play bundle keeps x86_64 too; 22.7 → 19.2 MB), R8 shrinking, a phone-only `holidays` with 14 countries (KR, US, JP, CN, TW, HK, SG, GB, DE, FR, CA, AU, IN, VN), and no SQLite library.

- Header logo: the buddy (no antenna) holding up a checklist note, larger on the phone (52 px).

- Settings: colour choice next to the theme: honey yellow + charcoal (default), green + charcoal, mono; the focus-timer choices are now kept between launches.
- Phone: the page stays on its loading screen until the first pull ends (no reply-only Today, no false "nothing today"); the Today hero stays the same until acted on or the page is left; a running timer on the hero task replaces the hero card; the Focus ring counts every logged block like the log below, and the 7-day bars list today first.
- Phone layout: Kanban shows one column at a time behind a To do / In progress / Done switch (remembered); Plan rows put the title on its own wrapping line with the duration and ↑/↓ as 44 px targets below; the floating + is gone from Settings, Plan, Wrap-up and Review; the sibling-page row has even side padding and fades its edge only when it actually scrolls.
- Phone: row actions use line icons with labels (Start, To task, Snooze as a clock); a task's other actions sit behind ⋯. Every segmented control marks the selected option with the same raised pill. Header summary chips, focus presets and start, and drawer items are 44 px tall; the sync time is 11.5 px.

- Settings: colour choice (yellow, green, mono) next to the theme; the focus-timer choices are now kept between launches.

- Phone: one-row header (logo/☰, Work/Home, search icon, sync icon with how long ago), a row of the current group's sibling pages under it, a floating + on every page, 44 px tap targets, and no keyboard hints on touch screens.
- Phone: the ☰ page drawer lists its pages one per row again (it had kept the old horizontal tab layout).
- Phone Settings, second pass: an Account card (GitHub login, repository, last sync) with Sign out behind an inline confirm (forgets the sign-in on this phone only; the notes stay); Focus timer rows (focus / short break / long break / rounds, used by the Focus page); About (version, quick-add help, open source, privacy); small group labels, 56 px rows, plain error sentences with Try again; "vault" reads "notes repository".
- Phone: Settings redesigned as grouped lists: sync status card, repository radio list with an inline confirm, collapsed advanced options, segmented theme control.

- First public release.
- Android app (`Dopa.apk`, sideload): the same board on the phone, syncing the vault files through the GitHub API.
- Android: Settings lists the repositories you gave Dopa and switches the vault with two taps, without signing in again; switching clears the phone's copy instead of carrying the old vault's tasks over. The sign-in survives two syncs refreshing it at once.
- Android: Work and Home each have their own vault repository (one GitHub sign-in); the Work / Home switch is in the top bar on the phone too.
- Top bar: the theme button is gone (Settings → Theme); the Dopa logo opens Settings. On narrow screens "More" reads "Less" while open.
- Phone: the page list is a drawer opened from the logo (☰), instead of the sliding tab row.
- Mail and Slack pages: open rows by kind, Later (snoozed) and Handled (last two weeks) with Undo.
- Calendar on the phone: each task shows once (the first sync no longer re-adds tasks the vault already has), a day lists all-day items then by time, late tasks get a thin outline instead of a side stripe, 44 px buttons, month bars readable in dark mode, out-of-month days muted, "tap a day" hint instead of "drag", an empty-week note, and the year beside a week outside this year.
- Inbox: Replies, Mail and Slack are one page with All · To reply · Mail · Slack segments (counts, last one remembered; All marks each row's source). Old page names and links open the matching segment; key `5` opens Inbox.
- Focus page: Pomodoro rounds (25/50 min) with automatic breaks (every 4th long), today's sessions and the last 7 days.
- Calendar month view: the title and note no longer squeeze the grid; holiday names no longer break the day number;
  on a phone, events are colour bars and a tap opens that week.
- Android: links open in their app (Slack, GitHub, Jira, Gmail) when one is installed, else the browser.
- Mail and Slack rows: "Hide" is now "Handled" (back only when a new message comes), and "Later" takes a row out of today and shows it again tomorrow.
- Focus timer: ▶ Start (or `f`) on a task; done / +10 min / split at the end; sessions in the daily note.
- Parked thoughts (`#park`, Alt+Enter in the add bar), triaged in the wrap-up.
- Waiting page: questions you asked with no answer (Slack, mail), PRs waiting for review, tasks marked `#waiting`.
- Wrap-up: a short reflection written with the summary, and a kind word based on the day; a small cheer on finishing a task.
- English and Korean UI; the language is picked on first start and changed in Settings.
- Public holidays in the calendar data (`holiday_country`, from the `holidays` package; Korean lunar and substitute days).
