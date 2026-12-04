# Security

## Reporting a vulnerability

Please report it privately through GitHub: **Security → Report a vulnerability** on this repository.
Do not open a public issue. You will get an answer within a week.

Supported: the latest `dev` build only.

## What Dopa does on your machine

- **Runs a local web server** on `127.0.0.1` (random port) for its own window. Every API call needs a
  token that is created at each start and passed only to the window it opens. The server stops 90 s
  after the window closes.
- **Runs the `claude` CLI headless** (`claude -p`) to call the claude.ai connectors you enabled
  (Gmail, Calendar, Slack, Jira). Each run may call only the listed read tools; built-in tools
  (files, shell, web) are disallowed and your own Claude settings are not loaded. Dopa keeps the raw
  tool results, never the model's text, as data.
- **Runs `gh`** with your own GitHub login to list pull requests. It never writes to GitHub.
- **Reads and writes your Obsidian vault**: its own board note, `TODO.md`, the daily / weekly notes'
  marked blocks, and `.workboard/state.json`. Nothing else in the vault is changed.
- **Reads Claude Code session logs** (`~/.claude/projects/*/*.jsonl`) to estimate time per project.
  Only timestamps and the text of your own prompts are used; they stay on the machine.
- **Installs a git merge driver** in the vault's `.git/config` and `.gitattributes` when you run
  `dopa setup`, so two PCs syncing one vault merge Dopa's files automatically.

Dopa never sends mail or Slack messages, never changes Jira tickets or pull requests, and has no
telemetry. Sync runs only when you press the button (or once when the window opens, if enabled).

## Trust boundaries

- The config file is trusted: `claude_bin`, `vault` and the queries in it decide what runs.
- Mail subjects, Slack text, PR titles and ticket summaries come from other people. The UI escapes
  them as text, and they are never passed to a shell.
- Home mode keeps personal data in a separate folder and adds deny rules so the work Claude login
  cannot read it. This is a convenience, not a sandbox.
