<p align="center"><img src="packaging/logo.svg" width="360" alt="dopa"></p>

<p align="center"><b>A work board for people who lose track: everything waiting on you, in one list, ranked.</b></p>

<p align="center">
  <a href="https://github.com/chaereepark/dopa/releases/tag/dev"><img src="https://img.shields.io/badge/build-dev-f2b632" alt="dev build"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-5cc98a" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/platform-Linux%20%7C%20Windows%20%7C%20Android-4a5468" alt="Linux | Windows | Android">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-PolyForm%20Shield-4a5468" alt="PolyForm Shield 1.0.0"></a>
  <img src="https://img.shields.io/badge/data-your%20Obsidian%20vault-ff8fab" alt="data in your Obsidian vault">
</p>

<p align="center"><a href="#install">Install</a> · <a href="#quick-start">Quick start</a> · <a href="#how-it-works">How it works</a> · <a href="#limitations">Limitations</a> · <a href="#faq">FAQ</a></p>

<p align="center"><img src="docs/demo.gif" alt="Dopa: the Today page, quick add, the day plan and the calendar" width="100%"></p>

## Why

Work arrives in six places: review requests on GitHub, tickets in Jira, mail, Slack threads, meetings,
and your own notes. Task apps want you to copy it all in by hand; inbox tools stop at mail. Dopa pulls
what is waiting on **you** from each place into one ranked list, writes it into your Obsidian vault as
plain Markdown, and stays out of the way until you press sync.

## Highlights

- 🔥 **One urgency list** across your tasks, PRs, tickets, mail and Slack (Taskwarrior-style score), so
  "what now?" has one answer.
- 🎯 **Day plan in free time**: pick five things; Dopa slots them between your meetings and writes the
  schedule into today's daily note.
- ⚡ **Quick add from anywhere**: `tomorrow 3pm report #Work !high ~45m every mon` on a global hotkey.
- 🌙 **Evening wrap-up and weekly review**: what got done, what slipped, where the time went, written
  to your notes. Pick tomorrow's first task at the wrap-up; it opens the next working day.
- 🌱 **Points that never go down**: each wrap-up earns XP by the kind of day (a rest day counts too),
  a buddy grows with your level, and Today shows what it takes to reach the next one.
- 📝 **Plain Markdown you own**: tasks use [Obsidian Tasks](https://publish.obsidian.md/tasks/) syntax;
  two PCs can share one git-synced vault (Dopa resolves its own merge conflicts), and settings set on
  one device (theme, colour, menu, work hours, plan size, language) follow on the others.
- ✨ **Break it down**: AI splits a task into 3–8 small steps (the first one tiny), asking up to three
  questions first when the task is vague; you edit, reorder and add them as sub-tasks. Connect ChatGPT
  (Plus/Pro, preview), a free Gemini key, or the `claude` CLI on your PC (the phone relays through the vault).
- 🗺️ **Plan a project with AI** (desktop): a chat on each project's page reads that project's notes in your
  vault, suggests what to do next citing the note, and splits the work into 5–60 minute steps placed in your
  free time. Nothing is added until you say so.
- 🧠 **Feeds your LLM wiki**: every note Dopa writes is linked, structured Markdown, so the wiki you (or an
  LLM) keep in the vault gets a work log for free. [More below](#with-an-llm-wiki).
- 🧱 **Work and personal apart**: a home mode with its own vault (new, existing, or cloned with a personal
  GitHub sign-in) and per-folder zones (personal / shared / secret) that Dopa writes as deny rules into
  Claude Code and Codex, for the work and the personal account each. [More below](#work-and-personal).
- 🔒 **Read-only by design**: never sends mail or Slack, never changes PRs or tickets, no telemetry.

## Compared with

| | Dopa | Todoist / TickTick | Sunsama / Akiflow | Obsidian Tasks plugin |
|---|---|---|---|---|
| Pulls PRs, tickets, mail, Slack in | ✅ (read-only) | ❌ (manual or Zapier) | ✅ | ❌ |
| One ranked list across them | ✅ | ❌ | partly | ❌ |
| Data as Markdown in your vault | ✅ | ❌ | ❌ | ✅ |
| Feeds an LLM / Obsidian wiki (links, front matter) | ✅ | ❌ | ❌ | partly |
| Works offline / local only | ✅ (sync needs network) | ❌ | ❌ | ✅ |
| Mobile app | Android (no sources) | ✅ | ✅ | via Obsidian |
| Team sharing | ❌ | ✅ | ✅ | ❌ |
| Setup effort | medium (CLI + Claude login) | low | low | low |
| Price | free | free / paid | paid | free |

Dopa is a personal tool: one person, one or two desktops and a phone. If you need iOS, sharing or no setup,
the others fit better.

## Install

**Linux:** download `Dopa-x86_64.AppImage` from the [dev build](https://github.com/chaereepark/dopa/releases/tag/dev),
`chmod +x` it and run it.<br>
**Windows:** download `dopa-app.exe` (window) or `dopa.exe` (console) from the same page.<br>
**Android:** install `Dopa.apk` from the same page (64-bit ARM phones; allow installs from your browser). Tap *Sign in with
GitHub*, type the code shown on GitHub, install the Dopa GitHub App on your vault repository only, and pick it.
(Or use a [fine-grained token](https://github.com/settings/personal-access-tokens/new) for that one repository
with *Contents: Read and write*.) The phone keeps only `TODO.md`, the board state, the
OKR note and the recent daily and weekly notes; it pulls when opened and pushes a few seconds after each change,
merging with the same rules as the desktop merge driver. Sources are off on the phone: run sync on a desktop.<br>
**From source** (any OS with Python 3.10+):

```sh
uv tool install git+https://github.com/chaereepark/dopa
```

Optional, per source: [`gh`](https://cli.github.com) logged in for GitHub; the
[Claude Code CLI](https://docs.claude.com/en/docs/claude-code) logged in to a claude.ai account with the
Gmail, Google Calendar, Slack and Atlassian connectors enabled for those sources. Chrome or Edge for the
app window.

## Quick start

```sh
dopa setup --vault ~/vault --email you@example.com      # writes the config
dopa doctor                                               # checks vault, gh and claude logins
dopa                                                      # opens the app; pick English or 한국어
dopa hotkey install                                       # quick add on Ctrl+Alt+Space
```

Then press **Sync** in the app. Optional flags for `setup`: `--slack-user-id U123`,
`--jira-cloud example.atlassian.net`.

## Usage

<p align="center"><img src="docs/today.png" alt="The Today page: urgency list, today's events, replies and suggestions" width="100%"></p>

| Page | What it is for |
|---|---|
| Today | Urgency top 5 (yesterday's pick for today first), today's tasks, events, replies, suggestions, how far the next level is |
| Plan · Wrap-up · Weekly review | Morning plan into free time; evening wrap-up with parked thoughts, a short reflection, tomorrow's first task and the kind of day (XP); weekly review into your notes |
| Focus | ▶ Start on the top task (or `f`): a countdown, one notice at the end, then done / +10 min / split into a first step; sessions go to the daily note |
| Tasks · Kanban | Today / upcoming / someday / parked / deferred tabs; drag between todo, doing, done. Alt+Enter parks a thought without a date |
| Projects | TickTick-style lists: unsorted / due today / next 7 days / all / done, then your projects (TODO.md `###` headings) with `####` sections, inline add, move between projects, colour and emoji |
| Calendar | Week and month; drag a task to another day to move its due date |
| Inbox | Replies (mail, Slack), Waiting (questions you asked with no answer, your PRs waiting for review, tasks marked waiting), PRs, Jira, suggestions |
| Running · Project notes | Running jobs and Claude Code sessions; open items from project STATUS notes |
| Stats · OKR | Done per week, overdue trend, reply wait, time per project, OKR progress |

Keyboard: `j`/`k` select, `x` done, `e` defer, `r` rename, `t` make a task, `u` undo, `/` search,
digits open the pages in menu order, `?` help.

| Command | What it does |
|---|---|
| `dopa` | Open the app (reuses a running one) |
| `dopa sync` | Fetch every source and write the vault (`--local`: free sources only) |
| `dopa quick` | Small quick-add window |
| `dopa todo add <text>` | Add a task with the quick-add syntax |
| `dopa plan` | Print the urgency list |
| `dopa --mode home` | A separate private board (personal mail and calendar only) |
| `dopa doctor` | Check tools, logins and config |

Quick-add syntax (English and Korean words both work): `today`, `tomorrow`, `fri`, `next mon`,
`3pm` / `15:00`, `#Area`, `!high` / `!mid` / `!low`, `~45m`, `every day` / `every mon`, `someday`.

Config: `~/.config/dopa/config.json` (Windows `%APPDATA%\dopa\config.json`). Useful keys: `lang`,
`work_hours`, `breaks`, `default_est_min`, `plan_size`, `daily_dir`, `weekly_dir`, `okr_note`, `hotkey`.
`holiday_country`: public holidays on the calendar (`"KR"`, `"US"`, ... or `null`; default KR for Korean, none for English).

## With an LLM wiki

Many people now keep an "LLM wiki": a folder of Markdown pages (one per project, person or topic) that an
LLM reads and keeps up to date. Dopa writes into the same vault, so the two help each other:

- **Your work log lands on the right page.** When a project has its own page (same file name, or listed in
  its `aliases` / `title`), the wrap-up and the weekly review write the project as a link, `(project: [[Importer-v2]])`.
  The page's backlinks become a dated record of every day you worked on it, with no extra step.
- **Structured fields, not prose to parse.** Daily notes get front matter `type`, `date`, `dopa_done`,
  `dopa_projects`, `dopa_project_pages`, `dopa_day_type`, `dopa_xp`, `dopa_next_first`; weekly notes `week`,
  `start`, `end`, `dopa_done`, `dopa_projects`. An LLM (or Dataview) can answer "what did I ship on X this
  month?" from fields instead of guessing from text. Your own keys are left alone.
- **The AI planner reads the wiki.** "AI와 계획하기" picks the notes for a project from the wiki: its page, notes
  tagged with it (`project:` or `tags:`) and notes that link `[[project]]`, STATUS / README style pages first.
  Its suggestions cite the page they came from, and the panel shows (and lets you edit) which notes it sent.
- **Tasks stay plain text.** `TODO.md` is [Obsidian Tasks](https://publish.obsidian.md/tasks/) syntax with
  projects as `###` headings, so an LLM can read and edit it like any other page, and Dopa reads its edits
  back at the next sync.
- **Nothing leaves the vault on its own.** Notes go only to the AI you connected, and only when you open the
  planner or ask for a breakdown.

## Work and personal

Home mode is a second board with its own vault, its own AI keys and, on the desktop, its own GitHub
sign-in (kept by Dopa, not by `gh`). The personal vault can be a new folder, a folder you already keep, or
a clone of a personal repository, which Dopa then pulls and pushes on every refresh.

Each folder of the personal vault is in a zone. Dopa turns the zones into rules for four configs and keeps
them in step (it only ever touches the rules it wrote):

| | Work vault | Personal | Shared | Secret |
|---|---|---|---|---|
| Claude Code · work (`~/.claude`) | ✅ | switch, off by default | ✅ | ❌ |
| Codex · work (`~/.codex`) | ✅ | switch, off by default | ✅ | ❌ |
| Claude Code · personal (`~/.claude-personal`) | ❌ | ✅ | ✅ | ❌ |
| Codex · personal (`CODEX_HOME=~/.codex-personal`) | ❌ | ✅ | ✅ | ❌ |

Work tools are also denied the personal sign-in and keys; personal tools are denied the work tool folders
and Dopa's work state. Zones live in the vault (`.workboard/zones.json`), so every device gets the same
ones. Nothing is written until you apply once in Settings.

These are guardrails for one OS user, not a security boundary: tools other than Claude Code and Codex are
not covered, Codex ignores the rules when started with `--sandbox`, full access or a `sandbox_mode` setting,
and Claude Code's Bash rules only match commands that name the path.

## How it works

<p align="center"><img src="docs/architecture.svg" alt="Sources → sync → Obsidian vault → app" width="100%"></p>

- **Sources are read, never written.** GitHub through `gh`; Jira, Gmail, Calendar and Slack through
  claude.ai connectors in a headless `claude -p` run that may call only read tools. Dopa keeps the raw
  tool results and decides every rule in Python; a failed source is skipped and never closes its items.
- **The vault is the source of truth.** The board note, `TODO.md`, blocks in daily and weekly notes, and
  `.workboard/state.json` (item history). What you tick in the app or in Obsidian is read back at the next
  sync.
- **The app is a local page.** A server on `127.0.0.1` with a token per launch, shown in a Chrome / Edge
  app window; it stops when the window closes.

## Limitations

- Sources other than GitHub need a claude.ai account with connectors and the Claude Code CLI; each sync
  costs a few cents of model usage.
- Linux and Windows desktops, plus an Android app that edits the vault but fetches no sources. macOS should
  run from source but is untested. The Android app is not on Google Play yet and has had little testing on
  real devices; a focus timer that ends while the app is in the background shows no notification.
- On the phone, a line changed on both sides keeps the desktop's text; the phone's copy is saved under
  `.workboard/conflicts/` in the vault.
- The global hotkey is set up automatically only on GNOME and Windows.
- Time per project is an estimate from Claude Code session logs: parallel sessions count twice.
- The vault format keeps the app's earlier name (`.workboard/`, `%% workboard %%` blocks).
- Work / personal zones are guardrails for Claude Code and Codex on one OS user (see [above](#work-and-personal));
  secret folders still sync to GitHub as plain files, and personal tools can read them through the vault's git
  history.
- No version numbers yet: the `dev` build changes with every push.

## FAQ

**Does Dopa send anything on my behalf?** No. It never sends mail or Slack messages and never changes
PRs, tickets or calendars. Suggestions become tasks only when you adopt them.

**Where is my data?** In your vault (Markdown and one JSON file) and in a small local state folder.
Nothing goes to a Dopa server; there is none.

**Do I need Obsidian?** No, the vault is plain Markdown, but Obsidian with the Tasks plugin shows it best.

**Can I use only GitHub and my own tasks?** Yes. Turn the other sources and `suggest` off in the config
(`sources`); no Claude login is needed then.

**Why does sync not run on a timer?** On purpose: you decide when new work comes in. The app can sync
the free local sources once when it opens (Settings).

**Two computers?** Sync the vault with git. The first sync adds a merge driver to the vault, so Dopa's own files merge
without conflicts. Your theme, colour, menu, timer lengths, work hours, breaks, plan size, default estimate,
holiday country and language travel with the vault too: change them on one device and the others take the newer
value at their next sync (language applies after a restart).

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). `uv sync --extra dev && uv run pytest -q`; screenshots come from
`tools/demo_data.py` (fictional data). Builds: `.github/workflows/build.yml` tests on Ubuntu and Windows,
then publishes the AppImage, the Windows executables and the Android APK to the `dev` pre-release.

## License

[PolyForm Shield 1.0.0](LICENSE): free to use, change and share, at home or at work, for anything except
building a product that competes with Dopa. The source is open to read; it is not an OSI open-source license.
The Dopa name and logo are not licensed. Versions up to commit `13caf53` (2026-12-06) stay available under
Apache-2.0. The mascot shares a family with [serverclaim](https://github.com/chaereepark/serverclaim).
Titles use the [Jua](https://fonts.google.com/specimen/Jua) font (SIL Open Font License, `src/dopa/web/Jua-OFL.txt`).

If Dopa helps you keep track, a ⭐ helps others find it.
