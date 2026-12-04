# Privacy policy

*Dopa, desktop app and Android app. Last updated: 2026-12-04.*

Dopa has no server. The developer receives no data from the app: no account with us, no analytics, no ads,
no crash reports, no tracking.

## What the Android app stores and sends

- **On the phone:** your tasks (`TODO.md`), the board state, the OKR note and recent daily and weekly notes,
  in the app's private storage. Uninstalling the app deletes them.
- **To GitHub, only after you connect a repository:** the app reads and writes those files in the one
  repository you pick, using GitHub's API over HTTPS. That repository is yours; GitHub's
  [privacy statement](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement)
  applies to it.
- **Sign-in:** with *Sign in with GitHub* the app gets a GitHub token limited to the repositories where you
  installed the Dopa Board GitHub App. A token you enter by hand is used the same way. The token is stored in
  the app's private storage and sent only to GitHub. You can revoke it at any time in GitHub's settings
  (Applications).
- Links you tap (GitHub, Jira, mail) open in your browser.

## The desktop app

The desktop app runs on your computer and writes to your own Obsidian vault folder. Sources (GitHub, Jira,
Gmail, Calendar, Slack) are read with tools you log in to yourself (`gh`, Claude Code with your connectors);
Dopa reads from them and never sends mail or messages, or changes tickets, pull requests or events.

## Children

Dopa is a work tool and is not directed at children.

## Changes and contact

Changes to this policy are made in this file, in the public repository, with their history.
Questions: open an issue at <https://github.com/chaereepark/dopa/issues>, or a private report through
the repository's *Security* tab.
