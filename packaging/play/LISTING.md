# Google Play listing (draft)

Images in this folder are rendered by `tools/render_play.py` from fictional demo data.

- App id: `io.github.chaereepark.dopa` · Category: Productivity · Free, no ads, no in-app purchases
- Privacy policy URL: https://github.com/chaereepark/dopa/blob/main/docs/PRIVACY.md
- Icon: `icon-512.png` · Feature graphic: `feature-ko.png` / `feature-en.png`
- Phone screenshots (1082×2048): `ko-*.png` / `en-*.png`, in file order

## 한국어 (ko-KR)

**앱 이름 (30자):** Dopa: ADHD를 위한 할 일 보드

**간단한 설명 (80자):** 지금 할 일 하나만 크게. Obsidian 볼트의 TODO.md를 폰에서 보고 고칩니다.

**자세한 설명:**

Dopa는 할 일이 여러 곳에서 쏟아지는 사람을 위한 조용한 할 일 보드입니다. 화면을 열면 "지금 이것부터" 한 가지를
크게 보여 주고, 나머지는 급한 순서대로 아래에 둡니다.

• 지금 이것부터: 마감, 우선순위, 기다린 시간으로 점수를 매겨 한 가지를 골라 줍니다
• 오늘 계획: 급한 일을 오늘의 빈 시간에 나눠 넣습니다
• 집중 타이머: 25분 타이머, 끝나면 완료 / 10분 더 / 쪼개기
• 생각 주차장: 떠오른 생각은 일단 세워 두고, 하루 마무리 때 정리합니다
• 하루 마무리: 남은 일을 옮기고, 오늘 한 줄 회고를 데일리 노트에 남깁니다
• 캘린더 보기, 다크 모드, 한국어 / 영어

데이터는 내 것입니다. 할 일은 Obsidian Tasks 형식의 Markdown(TODO.md)으로, 내 GitHub 저장소에 있는 볼트에
그대로 저장됩니다. Dopa에는 서버가 없고 광고도, 분석 도구도 없습니다.

폰 앱은 데스크톱 Dopa(Linux, Windows)와 같은 볼트를 GitHub로 주고받습니다. GitHub로 로그인하고 볼트 저장소
하나를 고르면 됩니다. 연결하기 전에도 폰 안에서 바로 쓸 수 있습니다. GitHub, Jira, 메일, Slack에서 일을
가져오는 동기화는 데스크톱 앱이 하고, 폰에서는 그 결과를 봅니다.

소스 공개(PolyForm Shield): https://github.com/chaereepark/dopa

## English (en-US)

**App name (30):** Dopa: calm ADHD to-do board

**Short description (80):** One clear next task. Your Obsidian TODO.md on your phone, synced via GitHub.

**Full description:**

Dopa is a quiet task board for people whose work arrives from everywhere. Open it and it shows one thing to
start with, large, and the rest below in order of urgency.

• Start here: one task picked by due date, priority and how long it has waited
• Today's plan: urgent tasks placed into the free time of your day
• Focus timer: 25 minutes, then done / 10 more / split it
• Parked thoughts: park an idea now, sort it out at the wrap-up
• Wrap-up: move what is left, and write a line about the day into your daily note
• Calendar view, dark mode, English and Korean

Your data stays yours: tasks are Markdown (Obsidian Tasks format) in your own vault, in your own GitHub
repository. Dopa has no server, no ads and no analytics.

The phone app shares the vault with Dopa on the desktop (Linux, Windows) through GitHub: sign in with GitHub
and pick your vault repository. It also works on its own before you connect. Fetching work from GitHub, Jira,
mail and Slack happens in the desktop app; the phone shows the result.

Source available (PolyForm Shield): https://github.com/chaereepark/dopa

## Play Console answers (draft, check before submitting)

- **App access:** all features work without signing in (tasks stay on the phone). Sign-in is only for syncing
  with the user's own GitHub repository, so no test account is needed. Note for review: "The app works fully
  offline without an account. 'Sign in with GitHub' only connects the user's own repository for syncing."
- **Ads:** no.
- **Content rating questionnaire:** utility / productivity; no violence, sexual content, gambling, user-to-user
  communication or location sharing → expected rating: Everyone / 전체이용가.
- **Target audience:** 18 and over (a work tool; keeps the app out of the Families program).
- **Data safety:**
  - Data the developer collects: none (no developer server).
  - Data sent off the device: the user's tasks and notes go to the GitHub repository the user picks, at the
    user's request, over HTTPS. If Play counts this as collection, declare *App info and performance: no*;
    *Personal info: no*; *Files and docs / Other user-generated content: collected, not shared, for app
    functionality, required only to sync, encrypted in transit, user can delete it in their repository.*
  - AI breakdown (optional, user-initiated): when the user taps "Break it down", the task text goes to the
    one AI service they connected: OpenAI (Sign in with ChatGPT), Google (their own Gemini API key), or,
    through their vault repository, the `claude` CLI on their own PC (Anthropic). Declare *Other user-generated
    content: shared with a third party at the user's request, for app functionality, optional, encrypted in
    transit*. Sign-in tokens / keys stay on the device (app-private storage, no backup).
  - No data is shared with third parties for ads or analytics.
- **Government / financial / health / news app:** no.
- **Personal account testing rule:** a closed test with at least 12 testers for 14 days before production.

## Automatic uploads

CI (`.github/workflows/build.yml`, job `android`) uploads `Dopa.aab` to Google Play on every push to `main`,
once these exist: repo secrets `DOPA_KEYSTORE_B64` + `DOPA_KEYSTORE_PASSWORD` (upload key) and
`PLAY_SERVICE_ACCOUNT_JSON` (a Google Cloud service account invited in Play Console → Users and permissions,
with release rights for this app). Track: `alpha` (closed testing) unless the repo variable `PLAY_TRACK` says
otherwise (`internal`, `beta`, `production`). The very first AAB must be uploaded in Play Console by hand.
Icons: `tools/render_android_icons.py` (from `packaging/app-icon.svg`).
