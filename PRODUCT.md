# Product

<!-- impeccable:product-schema 1 -->

## Platform

web (desktop app window), plus an Android WebView wrapper of the same page

## Users

Primary: the author. A software engineer with ADHD whose work arrives in many places at once (GitHub
review requests, Jira tickets, mail, Slack threads, meetings, long-running jobs, project notes). Works
on two desktops (Linux and Windows) that share one git-synced Obsidian vault, and reads the board
many times a day to answer "what now?".

Secondary: users who find the public repository. Individual developers with the same scattered inflow who are willing
to do a CLI setup (gh login, Claude Code login with connectors). One person, one or two desktops; not
teams.

## Product Purpose

Dopa pulls what is waiting on the user from each source into one place, ranks it, and writes it into
the user's Obsidian vault as plain Markdown. Success: the user opens the app, sees the one thing to
start with, and trusts that nothing important is missing elsewhere.

## Positioning

Two mechanisms carry equal weight:

- **One answer to "what now?"**: tasks, PRs, tickets, mail and Slack in a single urgency-ranked
  list (Taskwarrior-style score, formula visible), with the top item shown as the place to start.
- **The vault is the source of truth**: data lives as Markdown (Obsidian Tasks syntax) the user owns;
  the app only collects, shows and edits it. Two PCs merge through git with Dopa's own merge driver.

## Operating Context

- Local server on 127.0.0.1 shown in a Chrome/Edge app window; Linux AppImage and Windows exe.
- Android APK: the same server in the app (Chaquopy) and the page in a WebView; the vault comes through
  the GitHub API (no git on the phone), sources stay off.
- Sync runs only when the user presses the button (local free sources may sync once at open).
- Rituals: morning plan into free time between meetings, evening wrap-up, Monday weekly review,
  all written to daily/weekly notes.
- Work mode and a separate private home mode (personal mail and calendar only).
- Quick add from a global hotkey with plain-words syntax (`tomorrow 3pm report #Work !high ~45m`).

## Capabilities and Constraints

- Read-only toward sources: never sends mail or Slack, never changes PRs, tickets or calendars.
  Suggestions become tasks only when adopted. The agent writes drafts only.
- No automatic sync timers; no telemetry; no Dopa server.
- A failed source is skipped and never closes its items.
- Pages: Today, Plan, Wrap-up, Weekly review, Tasks, Kanban, Calendar (week/month, public
  holidays), Replies, Waiting, PR, Jira, Suggestions, Running, Projects, Stats/OKR, Settings.
- Focus timer on one task at a time; parked thoughts (`#park`) and waiting tasks (`#waiting`) live in
  TODO.md as tags and carry no urgency.
- UI is a single file (`src/dopa/web/index.html`), offline: fonts and icons are bundled.
- Vault format keeps the earlier name (`.workboard/`, `%% workboard %%` blocks).
- Undecided: version numbering (only a rolling `dev` build so far); public repository launch.

## Brand Commitments

- Name **Dopa**. Mascot: the yellow hexagon buddy shared with the serverclaim family; logo and app
  icon in `packaging/` stay as they are.
- Every screen works in both Korean and English; the language is chosen at first run and changed in
  Settings.
- Calm first: the audience has ADHD, so the interface lowers stimulation. Motion is minimal, alerts
  are rare, and strong colour such as red is kept for what truly needs attention.

## Evidence on Hand

- Screenshots and GIF from fictional demo data: `docs/today.png`, `docs/demo.gif`,
  `docs/social-preview.png` (rendered by `tools/render_docs.py` from `tools/demo_data.py`).
- Architecture diagram: `docs/architecture.svg`.
- No users other than the author, no testimonials, no benchmarks: do not invent any.

## Product Principles

1. One clear next step beats a complete overview; the full lists stay one click away.
2. The user's Markdown is the record; the app never holds data the vault cannot show.
3. Nothing is sent or changed on the user's behalf.
4. The user decides when new work comes in (sync on demand).
5. Calm by default: quiet chrome, few interruptions, emphasis only where it earns it.

## Accessibility & Inclusion

Designed for ADHD: low visual noise, a single obvious starting point, keyboard-first operation
(`j`/`k`, `x`, `e`, `/`, `?`), and `u` to undo the last action.
