# Kentucky AI account in the local app

The local app
(`OTP_LOCAL=1`) signs a person in to their Kentucky AI account. Their company's extensions, models and the Assistant
then work with no API key.

## How sign-in works

- **Flow.** OAuth 2.1 / OIDC with RFC 8252 loopback and PKCE S256. The public client is `opentakeoff`, with scopes
  `openid profile org marketplace api`.
  - `POST /api/account/start` returns the authorize URL, and the frontend opens it in the system browser. In the Tauri
    shell this goes through `window.__TAURI__.opener` or `shell`; in a browser it opens a new tab. `GET /auth/start` is
    the redirect form of the same step.
  - The platform redirects to `http://127.0.0.1:<port>/auth/callback`. The server checks the one-time `state`,
    exchanges the code with the verifier and stores the tokens.
  - "Create an account" sends `prompt=create`.
- **Storage** (`backend/ka_account.py`).
  - Tokens and the last profile are kept in `workspace/secrets/ka_account.enc`. The file is sealed with Fernet using a
    key derived from `OTP_SECRET_KEY`. That derivation is separate from the one `sealed_store.py` uses for a pasted key.
  - Tokens never reach the browser or any API response.
  - `set_token_store()` is the seam for the shell's OS keychain. Any object with `load`, `save` and `clear` will do.
- **Refresh.**
  - A token is refreshed 60 s before it expires.
  - All refreshes go through one lock, and the rotated pair is saved before it is used. This matters because reusing an
    old refresh token kills the whole token family on the platform.
  - A refused refresh (`invalid_grant`, a family that was killed, or 90 days unused) signs the app out with the reason
    and the name to sign back in as.
- **Beta allowlist.** Any refusal (`access_denied` or a 403) shows as "Your account can't use this app yet", with the
  platform's message.
- **Offline.** When the platform is unreachable, the state is `offline`. The app keeps the last profile and the last
  extensions answer for as long as the outage lasts.
- **Sign out.** Revokes the refresh token (RFC 7009, best effort) and forgets the local copy.

## Extensions and refresh

`kentucky_link.py` picks its credential in this order:

1. the account token,
2. `KENTUCKY_AI_API_KEY`,
3. a key pasted in Settings.

The five-minute cache is gone. Answers are kept for 60 s at most, and the app asks again in two cases:

- when the window regains focus, through `POST /api/kentucky/refresh`;
- every 5 s for 3 minutes after a Marketplace or sign-in link opens.

## Every in-app AI task runs through Kentucky AI

The local app takes no AI key: no Anthropic key, no OpenAI-compatible or local endpoint, and no Cerebras key. Every
in-app AI task runs through Kentucky AI and is billed to the company. That includes the Assistant, extraction, page
reads, parsing and summaries: everything in `llm.py` and every `claude.get_client()` caller. The credential is either:

- the signed-in account; or
- for a machine that cannot sign in, a pasted Kentucky AI (`ka_…`) Marketplace API key, or `KENTUCKY_AI_API_KEY`.

The one setting is which of the company's Marketplace LLMs to use (Account & AI → AI).

- **Seam.** `claude.account_choice()` returns "kentucky" in the local app. `get_client()` then returns the Kentucky AI
  Chat Completions client (`/api/ka/v1`). Each call keeps its own model, inline images go as data URLs, and the
  credential is read per request.
- **Signed out.** Every AI feature says "Sign in to Kentucky AI to use AI features."
- **Keys from older versions.** AI keys an older version saved (Anthropic, Cerebras), and an old provider choice, are
  ignored and removed when the app starts (`provider_settings.clear_legacy_ai_keys`).
- **Refused routes.** There is no `/api/settings/ai-key`; every non-Kentucky provider (or any key) on
  `/api/settings/assistant-provider` answer 409. The own-endpoint probe and key routes are gone.
- **Your own AI agent** is not an app setting. People connect Claude Code, Codex, Cursor or ChatGPT to the opentakeoff
  MCP server; the "Connect your own AI agent" panel explains it, and we charge nothing for that LLM.

The Kentucky AI platform contract, as the app uses it:

- **`POST /api/ka/v1/chat/completions`** (scope `api`), with:
  - `model` set to a slug in My models. A task's own model is sent only when the company has it; otherwise the chosen
    model is sent.
  - `text`, `image_url` (data URL or https) and `file` (PDF data URL) content parts.
  - OpenAI-shape tools.
  - `stream: true`, which returns SSE with usage in the last chunk and then `[DONE]`.
  - Errors come back as `{error: {...}}`.
- **`GET /api/ka/app/me/`** returns `user` and `company {id, name, role, can_add_paid, owner_name}`, plus flat fields.
  `can_add_paid` decides whether the Marketplace offers Add, Remove and Configure; every member may use what was added.
- **Plan Indexer usage** is `usage.pages` on the `plan-indexer` row.
- **`POST /api/ka/app/web-link/`** returns `{url: https://<host>/user/app-sign-in/<token>/, expires_in: 60}`. The app
  opens it only on the platform's own host.
- **Platform pages:**
  - `/ka/extensions/plan-indexer/` and `/ka/extensions/teams/`;
  - `/ka/models/` (My models);
  - `/ka/models/<numeric id>/` for an own model (`model_id` on its row);
  - `/ka/models/hosted/<slug>/` for a ready-made one.
- **Row fields** (platform 8c26651): every `/v1/models` row carries `source` ("own", "hosted" or "extension") and `page_url`. The Marketplace links to `page_url` when it is a `/ka/` path on the platform, and never lists an extension row as a model.

There is no free indexing. Anything that reads plan content automatically (sheet numbers and titles, search, scales,
legends, schedules, specs) is the paid Plan Indexer (`backend/plan_reading.py` gates every read). The setup sheet's Services list shows
the AI row ("Runs on Kentucky AI" or "Sign in to Kentucky AI to use AI features") and a Plan Indexer row (3¢ a page)
that links to the Marketplace.

## UI

- **First run.** "Sign in with Kentucky AI", "Create an account" or "Continue without an account".
- **Sidebar.** An account chip in the footer, and a Marketplace entry under Library.
- **`/marketplace`** shows My stack:
  - Plan Indexer on/off and pages used;
  - Teams seats;
  - My models and which app features each one powers;
  - the Assistant's model.
- **Marketplace buttons.** Add, Remove and Configure open the platform signed in through the one-time web link.
- **Without `can_spend`.** The stack is read-only and says "Ask <owner> to add this."
- **Signed out.** The Marketplace shows prices (Plan Indexer 3¢/page, Teams $10/seat/month) and a sign-in button.
- **Settings → Account & AI** (the first tab):
  - who is signed in and the company;
  - Sign out;
  - "No key needed";
  - the AI model, chosen from the company's Marketplace LLMs (every AI task runs on Kentucky AI);
  - "Connect your own AI agent": the opentakeoff MCP server, at no LLM charge from us;
  - "Can't sign in here? Use a Kentucky AI API key instead" (a pasted Marketplace key, shown only when signed out);
  - a note on using Kentucky AI from other software, which links to `/ka/api-keys/`.
- **Locked features.** Schedules (canvas dock), Find more doors (door review) and the floor model (rooms card) each open
  the Marketplace at the extension that turns them on.

## Tests

- **Backend.** `backend/tests/test_ka_account.py` runs against `backend/tests/fake_ka_platform.py`. It covers PKCE,
  state replay, refresh rotation, concurrent refresh, reuse refusal, the allowlist, sign-out, offline, the token order
  in `kentucky_link`, the Marketplace, the web link, every AI task (the Assistant and all `llm.py` tasks) going to the
  account even with an old Anthropic key saved, the pasted Marketplace key fallback, the refused key and provider
  routes, and "Sign in to Kentucky AI to use AI features" when signed out.
- **Browser.** `node e2e/account-marketplace.mjs` runs first run → Marketplace signed out → sign-in → Marketplace →
  Settings → a sign-in refused by the allowlist → a locked feature. It needs a frontend build first.

Screenshots are in [docs/screenshots/account/](screenshots/account/).
