# Privacy policy

*Dopa, desktop app and Android app. Last updated: 2026-12-05.*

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
- **AI breakdown (잘게 쪼개기), only when you tap it:** the task's title, its project, due date, estimate,
  open sub-task titles and your answers to the follow-up questions go to the one AI service you connected in
  Settings > AI, and nowhere else. Nothing is sent until you tap the action, and nothing is sent if you
  connect no AI.
  - *ChatGPT* (Sign in with ChatGPT, preview, needs a ChatGPT Plus or Pro plan): sent to OpenAI
    (`api.openai.com`) with `store: false`. The sign-in tokens are kept in the app's private storage,
    sent only to OpenAI, and removed by *Disconnect*. OpenAI's
    [privacy policy](https://openai.com/policies/privacy-policy/) applies.
  - *Gemini* (your own free Google AI Studio key): sent to Google (`generativelanguage.googleapis.com`).
    On the free tier Google may use what you send to improve its products. The key is kept in the app's
    private storage and removed by *Disconnect*. Google's
    [Gemini API terms](https://aistudio.google.com/docs/terms) apply.
  - *Claude on your PC*: the phone has no Claude login of its own. It writes the request as a small job into
    the board state in your own vault repository; Dopa on your PC picks it up, runs it through the `claude`
    command-line tool you are logged in to there (so it goes to Anthropic under your account), and writes the
    answer back to the same repository. Jobs are deleted when you add or discard the steps, and after a day
    at the latest.

## The desktop app

The desktop app runs on your computer and writes to your own Obsidian vault folder. Sources (GitHub, Jira,
Gmail, Calendar, Slack) are read with tools you log in to yourself (`gh`, Claude Code with your connectors);
Dopa reads from them and never sends mail or messages, or changes tickets, pull requests or events.
The AI breakdown works as on the phone: only when you tap it, to the one service you connected (ChatGPT,
Gemini, or the `claude` CLI on that PC). API keys and sign-in tokens are stored in Dopa's local state folder
with owner-only permissions, never in the vault (which may sync to GitHub). While a phone job is waiting,
the open desktop app checks your vault's git remote at most once a minute (`git ls-remote`, and a `git fetch`
of that branch when it moved) to find it; it never changes your working tree.

## Children

Dopa is a work tool and is not directed at children.

## Changes and contact

Changes to this policy are made in this file, in the public repository, with their history.
Questions: open an issue at <https://github.com/chaereepark/dopa/issues>, or a private report through
the repository's *Security* tab.
