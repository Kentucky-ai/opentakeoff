# End to end: the stripped premium app through the paid platform

Run 2026-11-24 on the worktree at `908e82116` (branch `claude/e2e-platform`). The app ran in local mode from this checkout
and was signed in to a Kentucky AI platform. Every paid read went through that platform. The platform called the
**production** Plan Indexer (`indexer-production-614e2083.up.railway.app`, the 20-worker front desk).

Drivers, launchers and helpers are in [`e2e/platform/`](../e2e/platform/) (see "How to run it again" at the end).
Screenshots are in [`docs/screenshots/e2e-platform/`](screenshots/e2e-platform/).

## Results

| # | Check | Local platform (prod Plan Indexer) | Live (app.kentucky-ai.com) |
|---|---|---|---|
| 0 | Sign in from the app's first run (OAuth on the platform's page) | PASS | PASS up to the platform's login page. Blocked after that: no verified test account (see Blocked) |
| 1.1 | Add Plan Indexer in the Marketplace pane → app and MCP unlock with no restart | PASS (0.5 s app, 0.06 s MCP) | blocked |
| 1.2 | Upload X2534 plans + spec book in the UI → sent to the hosted Indexer | PASS (two jobs: `auto` 39 pages, `specs` 597 pages) | blocked |
| 1.3 | Progress shown while it reads | **FAIL → fixed** (`2d20b2434`). Before the fix it showed "0 of 39 pages read" for the whole job. Now it shows "0 of 4 Plan Indexer steps" and moves | blocked |
| 1.4 | Sheet numbers and titles (UI + `name_sheets`, `sheet_facts`) | PASS (39 sheets; ME-1/3/4/5, A-1, L-2 have no printed title read) | blocked |
| 1.5 | Schedules/tables in the UI (Schedules panel, 28 schedules) and over MCP (`find_schedule`, `query_table`, `schedule_facts`), including the scanned ME-4 ones | PASS after fixes (`d9705451c`, `0e06cd011`, `49811c18c`). ME-4's FAN / UNIT HEATER / LOUVER schedules come from OCR (`source: ocr_picture`) with all cells | blocked |
| 1.6 | Rooms (`get_sheet_graph rooms`, `room_facts`, `resolve_tag`) | PASS after `d9705451c`. Before it: "Room 104 is not in the project record" | blocked |
| 1.7 | Doors via the door model (Door detector added in the Marketplace) | PASS. `find_doors` on A-2 placed 7 door suggestions under DR-CHECK. `doors_windows_takeoff` read the 4-row DOOR SCHEDULE. The detector needs the sheet's scale set first | blocked |
| 1.8 | Spec sections and search (`get_spec_sections`, `search_specifications`, `read_spec_section`) | **FAIL → fixed** (`d9705451c`). The spec book never published ("9 validation errors for Generation"). After the fix: 75 sections, lexical search, 09 29 00 clauses | blocked |
| 1.9 | Project record (`get_record`, `search_record`, `project_facts`) | PASS after `d9705451c`. Before it the record read `failed`, with the spec part only | blocked |
| 1.10 | Cited answers in the Assistant (UI) | PASS: room 104 finishes from A-8, the 09 29 00 articles, the door schedule. **Partly fixed** (`49811c18c`): it said ME-4's schedule cells "came back empty" | blocked |
| 1.11 | Remove Plan Indexer → free open-source readers, no errors | PASS after `0a9ab3145`. Before it `read_sheet_text` and `find_text` answered 402. Now 13/14 free tools answer. `read_room_finish_schedule` gives a clean 402 "Add Plan Indexer" | blocked |
| 2.1 | Teams: buy seats in the pane → app/account on, share a project, live; turn off → link closed | **FAIL → fixed on the platform** (relay, `kentuck-ai-train` `58325f4`). After the fix: shared and live, 72 MB uploaded; Teams off closed it within 60 s (`teams_required`) | blocked |
| 2.2 | Bid inbox (Mail ingestion): add → paid triage works, billed $0.02 once; remove → 402 again | PASS (added through the platform API: platform `main` has no button, see Open bugs) | blocked |
| 2.3 | Cloud Backup: add → app active, backup uploaded, `cloud_backup_list` over MCP; remove → read-only for 30 days | PASS (same caveat as 2.2; "Add Cloud Backup" in the app opened a 404 → fixed `c6a7a95b4`) | blocked |
| 2.4 | LLM Claude Sonnet 5.5: remove/add in the pane → app stack, Settings model list and MCP `list_models` follow in ≤ 0.5 s; the Assistant runs on it (ledger: "Claude Sonnet 5.5") | PASS (locally the slug is answered by DeepSeek, the dev seed's stand-in) | blocked |
| 2.5 | A model the app has never seen, published at runtime (`e2e-novel-reader-1`): add/remove/add → stack, Settings, MCP; the Assistant answers on it, billed under its name | PASS | blocked |
| 3 | ai.kentucky-ai.com | not the platform: it is the hosted OpenTakeoff landing page (Clerk sign-up → Stripe Checkout card for a 7-day trial). **Stopped**: it needs payment details | — |

## Setup

- **Platform.** `kentuck-ai-train` main + 1 (`9bab6dd`), SQLite. Web and worker were started by
  [`e2e/platform/platform_up.sh`](../e2e/platform/platform_up.sh), with the same settings as `full_stack_local.sh`
  except for these:
  - `KA_INDEXER_URL=https://indexer-production-614e2083.up.railway.app`, with `KA_INDEXER_SECRET` read from the secret
    file (it was never printed);
  - `KA_BACKUP_ENABLED=1` and `KA_MAIL_INGESTION_MESSAGE_USD=0.02`, so the two extensions are offered;
  - after the first X2534 job, `KA_INDEXER_*_PAGE_USD=0`, plus `DEEPSEEK_API_KEY` for the AI.
- **LLMs.** `platform_manage.sh ka_dev_seed --llm deepseek` points the company's LLM slugs (claude-sonnet-5-5 …) at
  DeepSeek. Every "Claude Sonnet 5.5" answer below is therefore DeepSeek. The spend cap was raised to $80 after the
  first X2534 job (see bug O7).
- **App.** `OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=1 OTP_MARKETPLACE_OPEN=1 KENTUCKY_AI_URL=http://127.0.0.1:8080`, on port
  8766 ([`app_up.sh`](../e2e/platform/app_up.sh)), with a fresh frontend build of this branch.
- **Teams relay.** The platform repository's own `relay/relay.py`, run on port 8792 against the local platform
  (`KENTUCKY_TEAMS_RELAY=ws://127.0.0.1:8792`).
- **Test account.** `tester@kentucky-ai.com`, the company owner (`can_add_paid`). It signed in through the app's first
  run on the platform's own login page.

```
[14:53:10] sign-in page http://127.0.0.1:8080/user/login/?next=/oauth/authorize/%3Fresponse_type%3Dcode%26client_i
[14:53:11] after submit http://127.0.0.1:8766/auth/callback?code=…&state=…
[14:53:11] account {"state":"signed_in","profile":{"email":"tester@kentucky-ai.com","company":"Local test company","role":"owner","can_add_paid":true}}
```

## 1. Paid parts through the platform

### Add the Plan Indexer, upload X2534

`node p1_reset_add.mjs`: removes the Plan Indexer, the Door detector and Sonnet in the pane, then adds the Plan Indexer.

```
[14:55:54] stack after reset: {"ext":[],"models":[],"mcp":["list_models","usage"]}
[14:56:01] Plan Indexer added in the pane; app plan_indexer=true after 0.527s (no restart)
[14:56:01] MCP KA tools after add (0.06s): ["list_models","usage","plan_indexer_submit","plan_indexer_status","plan_indexer_result"]
```

`node p1_upload.mjs` is the New project page: the name, then X2534-01-plans.pdf in the plan drop and
X2534-01-specs.pdf in the spec drop. The app sent two jobs through the platform to the production Indexer:

```
ix_f695cbd6ff984e59 auto  running {'stage': 'drawings', 'done': 21, 'total': 22}  pages_counted 39   (done ~15:02, 6 min)
ix_e5cb9da01eef480a specs running {'stage': 'staging'}                           pages_counted 597  (done 15:00:14)
```

![project opened while indexing](screenshots/e2e-platform/p1-12-project-opened.webp)

**Progress (bug, fixed `2d20b2434`).** While the platform reported `drawings 21/26`, the app showed
"Reading sheets · 0 of 39 pages read" with an empty bar for the whole job. It never forwarded the job's `progress`.
The poll now saves `{stage: indexer, done, total, step}` in the index state, and the progress element says
"N of M Plan Indexer steps". Re-run on R2509 after the fix (`p1_progress.mjs`):

```
{"state":"indexing","progress":{"stage":"indexer","done":0,"total":0,"step":"queued"},"ui":"Reading sheets Stop indexing"}
{"state":"indexing","progress":{"stage":"indexer","done":0,"total":4,"step":"drawings"},"ui":"Reading sheets · 0 of 4 Plan Indexer steps Stop indexing"}
{"state":"indexing","progress":{"stage":"indexer","done":0,"total":0,"step":"record"},"ui":"Reading sheets Stop indexing"}
{"state":"ready", ...}
```

Final index: 39/39 pages, 28 tables, schedules by type: room-finish, door ×2, mechanical-equipment ×8, plumbing,
lighting, panel, drawing index and more. 10 rooms, 213 tags, 31 callouts.

### Two contract bugs against the hosted Indexer (fixed `d9705451c`)

1. **The spec book never published.** The specs job sends each generation the way its store keeps it,
   `{"sha256": …, "generation": {…}}`. The app passed that wrapper to `Generation.model_validate`, and the intake read:
   `RuntimeError: 9 validation errors for Generation / id Field required`. Every spec tool then answered 409, "This
   source has no specification index yet". Fix: `_unwrap_generation`.
2. **The spec book's record replaced the drawings' record.** The specs job's `record` has the spec part only:
   `state: failed`, `plans: {"failed": "no plan graph"}`. The app stored it after the drawings' ready record, so
   `room_facts 101`, `door_facts`, `schedule_facts "door schedule"` and `sheet_facts ME-4` all answered "not in the
   project record". Fix: `project_record.storage.keep_other_parts`. A part the new record leaves empty keeps the stored
   one while its files are still uploaded. This works in both directions and covers refreshes.

After the fix, from the spec job re-fetched by its uid (nothing re-read or billed):
`record state ready; entities row 356, abbreviation 252, note 232, window_placed 114, spec 73, wall_run 66, …`.

### Every paid read over the app's MCP tools

`node reads.mjs '[…]'` calls `POST /api/mcp/tools/<name>` with the agent token and the `opentakeoff-mcp` connector
header, exactly as the MCP server does. The output is in `reads_paid.json`. All 23 calls returned OK:

| Tool | Result (excerpt) |
|---|---|
| `name_sheets` | 39 sheets: G-1 COVER SHEET … A-8 SCHEDULES & DETAILS … M-4 RESTROOM HVAC AND PLUMBING PLAN … E-4 ELECTRICAL SCHEDULES AND DETAILS |
| `sheet_facts ME-4` | `X2534-01-plans.pdf#30`, schedules FAN SCHEDULE (24 rows), LOUVER SCHEDULE (1), UNIT HEATER SCHEDULE - ELEC. (18) |
| `find_schedule sheet=#30` | 3 schedules, `source: ocr_picture` (the scanned ME-4) |
| `query_table FAN SCHEDULE include_cells` | `SERVICE / EF-1: BATHROOM EXHAUST`, `MANUFACTURER: GREENHECK`, `FAN TYPE: INLINE`, `MODEL: SQ-98-VG` |
| `schedule_facts door schedule` | DOOR SCHEDULE A-8, 4 rows: 101–103 3'-0"×7'-0" H.M. type 1, 104 2'-6"×6'-8" type 2 |
| `room_facts 104 finish` | CLOSET: wall FINISHED PLYWOOD, base WOOD, floor EXISTING, ceiling M.M.R. GYP./P-1 (A-8 row 104, with boxes) |
| `get_sheet_graph rooms` | 10 rooms (101 FAMILY, 102 CHASE, …) with corroboration |
| `read_drawn_doors #16` | door swings with widths and confidence |
| `search_drawings water heater` | M-4: "2 3/4" CW, 3/4" HW DOWN TO WATER HEATER." |
| `read_printed_scale #16` | `3/16" = 1'-0"`, `1/2" = 1'-0"` |
| `get_spec_sections q=gypsum` / `search_specifications` / `read_spec_section` | 09 29 00 GYPSUM BOARD, its clauses with page cites |
| `get_record spec:09 29 00` | products CertainTeed, Georgia-Pacific, … with clause ids |
| `project_facts design criteria` | risk category II (S-1) and live, snow, wind and seismic loads … |
| `lookup_mark EF-1` | panel LP1 on E-4, circuit row |

Two ranking and projection bugs showed up through the Assistant:

- **`0e06cd011`.** `schedule_facts "fan schedule"` matched by kind, and the AIR HANDLING UNIT SCHEDULE came first. The
  FAN SCHEDULE came fifth of six. Of several schedules of one kind, a schedule whose title carries the ask's words now
  leads.
- **`49811c18c`.** `schedule_facts "unit heater schedule on ME-4"` returned 16.9k characters against a 16k budget. The
  generic `bounded_json` cut at depth 5: it kept the rows and emptied every `cells` map. The Assistant then told the
  person twice that the ME-4 cells "came back empty". Schedule answers now drop rows, never cells: each schedule lists
  `rows_shown`, `rows_omitted` and the omitted keys, with a pointer to `query_table`.

### In the app UI

The canvas on ME-4: the sheet header reads "ME-4 MECHANICAL", and the Schedules panel lists 28 schedules across 8
sheets.

![canvas ME-4 schedules](screenshots/e2e-platform/p1-canvas-me4.webp)

The Documents tab lists 39 drawings by discipline, with titles and "No scale printed" notes, plus 1 specification.

![documents](screenshots/e2e-platform/p1-documents.webp)

**Assistant, cited** (`p1_assistant.mjs`, the UI's composer). Ledger rows on the platform show each call.

- *What finish does room 104 get?* "Room 104 – CLOSET (from the ROOM SCHEDULE on sheet A-8, row 104): Wall FINISHED
  PLYWOOD, Base WOOD, Floor EXISTING, Ceiling M.M.R. GYP./P-1 … Source: ROOM SCHEDULE, sheet A-8 (X2534-01-plans.pdf
  page 22), row 104".
- *What does the spec say about gypsum board?* "… Core: 5/8 inch, Type X … Source: SECTION 09 29 00 GYPSUM BOARD,
  articles 1.1, 2.2, 2.5, 3.1 (spec book pages 200–202)".
- *Unit heater EUH-1 on ME-4* (after `49811c18c`, new chat): "UNIT HEATER SCHEDULE - ELEC.: HEATER TYPE: WALL …
  LOCATION: RESTROOM …". It still said the remaining rows "returned without cell values". See open bug O3.

![assistant room 104](screenshots/e2e-platform/p1-assistant-1.webp)
![assistant gypsum](screenshots/e2e-platform/p1-assistant-3.webp)

### Doors with the door model

The Door detector was added in the pane (`p1_door.mjs`). The app's stack showed it ("powers: Find more doors") after
2.0 s. Locally the detector runs on this computer (`door_detect.py`, local first), so no Kentucky AI tool appears for it.
The platform's own row points at `door-detector.invalid` in the dev seed.

```
doors_windows_takeoff #16 → DOOR SCHEDULE 4 rows (A-8), 0 tags located on the plans; door_model ran: "Set this sheet's scale first"
set_scale #16 3/16" = 1'-0"
find_doors #16 (96 s) → door_model {"ran":true,"found":7,"placed":7}: 7 pencil suggestions under DR-CHECK, booked to Doors & windows
```

The first `doors_windows_takeoff` call on this set ran about 20 minutes (open bug O1).

### Remove the Plan Indexer → free readers

`p1_remove.mjs`: Remove in the pane.

```
[15:50:22] app plan_indexer=false after 0.026s; MCP KA tools: ["list_models","usage","cloud_backup_list"]
plan-index: {"state":"ready","locked":{"code":"paid_feature_locked",…},"free_reading":{"source":"open_source_reader","state":"ready","reads":["page text","search","sheet numbers","printed scales","sheet graph","room-finish schedules","room labels","door swings"]}}
canvas dock (free): ["Conditions","Assistant"]   page errors on the canvas: []
```

The free MCP tools (`reads_free.json`):

- answered: `get_plan_index`, `name_sheets` (open-source reader, 21 s the first time), `search_drawings`,
  `find_schedule`, `get_sheet_graph`, `resolve_tag 101`, `read_printed_scale`, `read_drawn_doors`;
- **402** `read_sheet_text` and `find_text`. The open-source app reads these for free. Fixed `0a9ab3145`
  (`reads_free2.json`: both OK from `open_source_reader`). The locked test had passed only because the suite's
  served-answers stand-in answered them.
- 402 with the "Add Plan Indexer" card: `read_room_finish_schedule`. That is clean, and room-finish rows still come
  through `resolve_tag` and `find_schedule`.

The Assistant still answers after the removal: "Room 101 (FAMILY) on the ROOM SCHEDULE, sheet A-8: Wall FRP PANELS,
Base FRP, Floor SEALED CONCRETE …". See O5.

![free canvas](screenshots/e2e-platform/p1-22-canvas-free.webp)

## 2. Marketplace flows

| Flow | How it was added | App (`/api/kentucky/extensions`) | MCP (`/api/mcp/ka/tools`) | Use | Account (platform ledger) | Removed |
|---|---|---|---|---|---|---|
| Teams | pane: Seats 2, "Buy 2 seats" (the local company's test card; nothing charged) | on after 0.007 s, `{"seats":2}` | — (no tool) | share X2534 → relay: `plans.otk`, `state.json` uploaded, `status: live`, 72 MB | seats 2 | "Turn Teams off" → app off at once; the link closed within 60 s with `teams_required` |
| Mail ingestion (bid inbox) | platform API from the pane's signed-in session (no button on main) | on after 2.0 s | `mail_ingestion_record_message` after 0.07 s | a fictional bid invite, put into the inbox as a mailbox sync would: triage returned `bid_invite`, due 2026-12-10 14:00, pre-bid 12-02 10:00, and auto-filed it to a new project | `Mail ingestion: one message` $0.02 (billed once) | gone in 2.0 s; triage → 402 "Add job-mail ingestion" |
| Cloud Backup | same | on after 2.0 s | `cloud_backup_list` after 0.07 s | "Back up now": 92 MB, 653 files, `state: complete`, listed by the MCP tool and `GET /v1/backups` | `Cloud Backup, 2026-11 (50 GB included)` | app `mode: read_only`, the list tool stays (30-day read-only, by design) |
| Claude Sonnet 5.5 | pane: "Remove/Add Claude Sonnet 5.5 to My models" | stack drops it / has it after 0.5 s; Settings → AI model list follows | `list_models` follows | the Assistant on it (`p2sonnet-*`) | `Claude Sonnet 5.5 (language model) · 4,975 in / 281 out` | — |
| e2e-novel-reader-1 (published at runtime with `ka_publish_llm`; the app has never seen the slug) | pane: Add → Remove → Add | same, 0.5 s | same | the Assistant on it: "4 doors on the DOOR SCHEDULE on sheet A-8 …" | `E2E Novel Reader 1 (language model) · 3,247 in / 247 out` | yes |

**Teams relay (fixed on the platform, `kentuck-ai-train` `58325f4` on `claude/e2e-platform`).** The relay refused every
signed-in app with `"A Kentucky AI API key is required (Authorization: Bearer ka_...)"` before it asked the platform.
The app signs in with OAuth and holds no `ka_` key, so share answered 503 "The Teams relay could not be reached". The
relay now sends any well-formed bearer to `GET /v1/models`, which decides the company and its seats as before. New test:
`test_the_apps_sign_in_token_connects_like_a_key`, 20/20 pass. **Production's relay needs this fix too** before Teams
works for anyone signed in to the app.

**Add Cloud Backup and Add job-mail ingestion (fixed `c6a7a95b4`).** The app opened
`/ka/extensions/cloud-backup/` and `/ka/extensions/mail-ingestion/`, both 404 on the platform. They now open
`/ka/#extensions`, the `page_url` the platform names for both. That list still offers only the Plan Indexer and Teams
(O2).

![teams seats](screenshots/e2e-platform/p2-teams-2-0-picker.webp)
![novel model in the pane](screenshots/e2e-platform/p2-novel-0-pane.webp)
![assistant on the novel model](screenshots/e2e-platform/p2novel-assistant-1.webp)

## 3. Live

- `app.kentucky-ai.com` is the **platform** (Construction Intelligence Portal: `/` → `/ka/` → log in).
  `/health/ready/` = ready.
- `ai.kentucky-ai.com` is the **hosted OpenTakeoff landing page**. Its sign-up is Clerk email code → company → Stripe
  Checkout (a card for the 7-day trial), or an early-access waitlist. It requires payment, so this run **stopped there**.
- The app pointed at the live platform (`KENTUCKY_AI_URL=https://app.kentucky-ai.com`, port 8767), signed out:
  - First run → "Sign in with Kentucky AI" opened
    `https://app.kentucky-ai.com/user/login/?next=/oauth/authorize/?response_type=code&client_id=opentakeoff&redirect_uri=http://127.0.0.1:8767/auth/callback…`
    ("Log in · Construction Intelligence Portal"). The live `opentakeoff` OAuth client and loopback redirect are
    accepted.
  - "Create an account" opened `/user/signup/?next=/oauth/authorize/…`.
  - The Marketplace showed the prices (Plan Indexer 3¢ a page, Teams $10 a seat a month) and the sign-in.
- **Stopped (auth).** The live platform has `ACCOUNT_EMAIL_VERIFICATION = 'mandatory'`, and it is invite-only early
  access. A new `@kentucky-ai.com` or `@example.org` account can sign in only after clicking the emailed link, and
  this session has no inbox. No account was created and nothing was submitted. Every live check after sign-in is
  blocked (see "Needed from the owner").

![live sign-in](screenshots/e2e-platform/p3-02-live-sign-in.webp)

## Bugs fixed

| Commit | Bug |
|---|---|
| `d9705451c` (app) | Spec book never published (wrapped generation). The spec job's record replaced the drawings' record, so every room, door and schedule answer was "not in the project record" |
| `2d20b2434` (app) | Progress: "0 of N pages read" for the whole hosted job; the job's own steps are now shown |
| `0e06cd011` (app) | `schedule_facts`: the titled schedule now leads its kind |
| `49811c18c` (app) | Over-budget schedule answers emptied every cell, and the Assistant said the cells were empty |
| `c6a7a95b4` (app) | Add Cloud Backup / Add job-mail ingestion opened 404 pages |
| `0a9ab3145` (app) | No Plan Indexer: `read_sheet_text` and `find_text` answered 402 instead of the open-source reader |
| `99192734e` (app) | The company's Kentucky AI spending limit (402 `spend_limit`) read "the trial has ended … Upgrade"; now in the platform's words |
| `58325f4` (platform, `kentuck-ai-train` `claude/e2e-platform`) | Teams relay refused the app's OAuth sign-in token |

Every fix has a test that fails without it. The related suites pass: plan index / indexer client / project record /
spec API / served reading (200), the record answers (303), the free readers (9), Cloud Backup / account / door detect
(77), the Assistant error and projection tests (63, 50), and the node `test_plan_index_status`, `test_portal_pane` and
`test_plan_indexer_locked`.

## Open bugs

Fixed after the run (branch `claude/pricelist-os-ocr`): **O1** (the caller was `hardware_sets._spec_book_sets`, asking for
every page of the spec book one query at a time to find 08 71 00; it now reads only the pages the book's published spec
generation names for door hardware, several at a time, and `served_reading.page_texts` asks several pages at once;
`tests/test_spec_book_hardware_pages.py`), **O2** (the platform's Extensions list is drawn from its catalogue,
`GET /api/ka/extensions/`, with Add / Remove for Cloud Backup and Mail ingestion; `kentuck-ai-train` `claude/e2e-platform`),
**O8** (the test imported `tests.conftest` a second time, which re-ran its module code and granted plan reading), and
**O9** (no traceback for the expected lock, one `_error_entry`, a manual backup listed by what started it, and
`add_plan_indexer_url` taken from the platform the app signs in to). O3–O7 remain.


- **O1. First `doors_windows_takeoff` on X2534 took about 20 min, and the cause was not found.** During the run the app
  fetched page text for all 597 spec-book pages, one Plan Indexer query at a time, about 1.7 s each
  (`index/served/<spec sha>/pN/page-text…`), although `doors_windows_takeoff.sheet_candidates`, `plan_doors` and
  `_schedule_from_words` skip non-plan PDFs. The caller was not isolated: a thread dump was not allowed here. Suspects
  are the spec intake's retrieval and `project_record.refresh('specs')` after publishing. Any one 597-page sequential
  pass is too slow either way.
- **O2. The platform has no button to add Cloud Backup or Mail ingestion** on `main`. `/ka/extensions/<id>/` is 404, and
  the Extensions list shows 2 extensions. The `claude/marketplace-catalog` branch has Cloud Backup on the billing page
  only. In the app, both show in My stack with an empty `what`/`price`.
- **O3. Transposed schedules** (ME-4: the marks EF-1 and EUH-1…3 are columns): `lookup_mark EUH-1` and
  `schedule_facts EUH-1` do not find the schedule column, only the panel circuit on E-4. The Assistant then says
  "no EUH-1 row" or reads part of the schedule. This is in the record built by the Plan Indexer.
- **O4. Sheet titles missing** for ME-1, ME-3, ME-4, ME-5, A-1 and L-2 (scanned or unusual title blocks), and the
  numbers for #18, #32 and #36. `plan-index.scanned_pages` is `[]` while the record's text coverage says 3 scanned
  sheets.
- **O5. Stored paid results stay readable after the Plan Indexer is removed.** `schedule_facts`, `get_record`,
  `search_specifications` and the Assistant keep answering from the stored record and spec generation. STRIP_REPORT
  lists "the index pass and its stored results … the project record, spec books" as paid. The owner should decide
  whether results already paid for stay or lock.
- **O6. The UI showed "Not signed in" for about 1–2 min** (sidebar chip and first-run modal) while the relay refused
  the token (15:46–15:48). `/api/account` was `signed_in` before and after, and it recovered without a new sign-in. Not
  reproduced after the relay fix; the cause was not isolated (suspect: the relay-401 → `refreshed_token()` path).
- **O7. Local dev seed:** the first X2534 job was charged at list price (`$43.57` used against a `$25` cap) before
  `KA_INDEXER_*_PAGE_USD=0` was set. This matters only for `full_stack_local.sh`-style runs. The script already prices
  indexing at 0, but only with `--llm`.
- **O8. `tests/test_plan_reading_locked.py::test_base_door_openings_reads_the_door_swings_when_the_indexer_is_locked`
  fails on `908e82116` too** (`asked == []`). It is pre-existing and not touched here.
- **O9. Noise and minor issues:**
  - `_indexed_room_graph` logs a full traceback for the expected `PaidFeatureLocked`;
  - `plan_indexer_client._error_entry` is defined four times;
  - a manual Cloud Backup is recorded as `kind: nightly`;
  - `/api/kentucky/extensions` `add_plan_indexer_url` is hardcoded to `app.kentucky-ai.com` even when the app points at
    another platform.

## Needed from the owner

1. **A verified test account on `app.kentucky-ai.com`** to run part 3. For example `e2e@kentucky-ai.com`, created and
   email-verified by someone with that inbox, allowed by the invite-only beta, and the owner of its company
   (`can_add_paid`).
   - Put its password in a 0600 file (like `/home/user/bench/.tester_pw`).
   - Say whether the Marketplace adds may be charged. Live, the Plan Indexer is 3¢ a page, which is about $19 for
     X2534, and Teams is $10 a seat. That company needs a card on file or a test billing state set by the owner,
     because this run will not enter payment details.
2. **Deploy the relay fix** (`kentuck-ai-train` `58325f4`) to `relay.kentucky-ai.com`. Until then, Teams cannot share
   from a signed-in app in production.
3. **Decide O5**: whether stored paid results stay readable after removal.
4. A platform button to add and remove Cloud Backup and Mail ingestion (O2).

## How to run it again

```bash
export OTP_E2E_STATE=$(mktemp -d)       # tokens, browser profile, logs, workspace, screenshots
python3 -c 'import secrets;print(secrets.token_hex(16))' > $OTP_E2E_STATE/local_token
python3 -c 'import secrets;print("agent-"+secrets.token_hex(16))' > $OTP_E2E_STATE/agent_token
e2e/platform/platform_up.sh            # local platform → production Plan Indexer (secret read from its file)
(cd frontend && npm ci && npm run build)
e2e/platform/app_up.sh                 # the app on :8766 signed in to it (KA=, RELAY= to change)
cd e2e/platform && export OTP_PLAYWRIGHT_MODULE=/opt/node-tools/node_modules/playwright/index.mjs
node p0_signin.mjs && node p1_reset_add.mjs && node p1_upload.mjs      # then reads.mjs, p1_ui.mjs, p1_assistant.mjs …
```
