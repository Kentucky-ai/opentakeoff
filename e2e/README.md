# Local collaboration browser checks

**The local token.** `backend/local_server.py` needs a token on every API call: it makes a random one at start unless
`OTP_LOCAL_TOKEN` is set. Every script below that talks to a local server starts it with one you choose and runs with the
Playwright/fetch preload, which adds the token to every browser context, page and `fetch` toward 127.0.0.1:

```bash
export OTP_LOCAL_TOKEN=$(python3 -c 'import secrets;print(secrets.token_hex(16))')
OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 ... python backend/local_server.py --port 8765 &            # the server reads OTP_LOCAL_TOKEN from the environment
NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 node e2e/<script>.mjs
```

(`account-marketplace.mjs` starts its own server and loads the preload itself.)

`integration-journey.mjs` drives the whole integrated app as a new company would (phase 6 integration): company
setup, a supplier price list imported to the cent, conditions, a project with its plan, scale and calibration,
every manual takeoff tool with snapping and Symbol Sweep (which leaves the fixtures already counted by hand out), the
estimate checked line by line, the client-copy proposal, every export, a deliberate double count the bid gate blocks
(and undo clears), and Send (recorded as sent). Its fictional plan comes from `integration-plan.py`. Part A runs with no account; part B
(`OTP_E2E_SIGNED_IN=1`) signs in to the fake Kentucky AI platform (`backend/tests/fake_ka_platform.py
--scripted-tools`) with the Plan Indexer stand-in on (`OTP_TEST_INDEXER_STANDIN=backend/tests/served_answers.py`),
then checks the index, the schedules and the Assistant's answers from them:

```bash
python e2e/integration-plan.py /tmp/A101.pdf
# part A: a disposable local server, no account
OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 SPLINE_WORKSPACE=$(mktemp -d) SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> \
  python backend/local_server.py --port 8765 &
OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_PDF=/tmp/A101.pdf OTP_E2E_EVIDENCE=/tmp/journey-a node e2e/integration-journey.mjs
# part B: the fake platform, then the app pointed at it with the stand-in indexer
python backend/tests/fake_ka_platform.py --port 8766 --user pat --scripted-tools &
KENTUCKY_AI_URL=http://127.0.0.1:8766 OTP_TEST_INDEXER_STANDIN=$PWD/backend/tests/served_answers.py OTP_STANDIN_MODE=live \
  OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 SPLINE_WORKSPACE=$(mktemp -d) ... python backend/local_server.py --port 8767 &
OTP_E2E_SIGNED_IN=1 OTP_E2E_URL=http://127.0.0.1:8767 OTP_E2E_PDF=/tmp/A101.pdf OTP_E2E_EVIDENCE=/tmp/journey-b \
  node e2e/integration-journey.mjs
```

Each step writes a screenshot and a line of `journey.json` to `OTP_E2E_EVIDENCE`. Part B needs the stand-in, so it runs
in the private repository only.

`price-drop-while-reading.mjs` drops a fictional price list from the canvas while the plan set is being read ("Drop your
price list while I read": the reading card, the reading bar and Foreman offer it), reloads half way through the review
and checks it comes back where it was, then finishes and accepts it. It signs in to the fake platform
(`backend/tests/fake_ka_platform.py`), whose Plan Indexer keeps the set being read; the command is in its header.

`reading-live-boxes.mjs` reads three fictional sheets against the fake platform's scripted indexer job
(`POST /__test/indexer`), whose progress carries each page's table boxes (`progress.live`) poll by poll: the reading
screen boxes them and turns their rows read while the set is still being read, then closes within a beat of the read's
end with nothing replayed; with the platform's switch off (no live field) it also closes at the read's end. The command
is in its header.

`geometry-free-tools.mjs` drives the free geometry tools with no account and no Plan Indexer, on the fictional sheets of
`geometry-plan.py` (72 / 28 / a scan; four rooms of known size), and checks every figure against what was drawn: Symbol
sweep on one sheet and on every sheet (hand counts, the already-counted left out, "count them again" and its undo, a scan
saying it was not searched), area / cut / linear with rise and drop legs / wall area with its own height, line trace,
One-click rooms to the square foot, Zone check, live `{{qty}}` in a note, the seven markups across a reload, Copy text.
Every `/api` request is recorded and none may be answered 402:

```bash
python e2e/geometry-plan.py /tmp/geo
OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_DIR=/tmp/geo node e2e/geometry-free-tools.mjs
```


`reload-keeps-edits.mjs` draws a rectangle, places a count, switches the units and sets a scale, each followed by a reload
within 150 ms, and reads the saved document back (the canvas saves 700 ms after the last edit; the wait now ends when the
page hides or goes away). It also reloads while an older save is still in the air, calls the desktop close's page hook
(`window.__otpFlushSaves`), and sets a scale while a send to the estimate waits on its enrichment (the send must not put the
old scale back). Fictional plan from `integration-plan.py`; the command is in its header.

`scale-geometry.mjs` measures runs drawn to a known size (40 ft and 20 ft at 1/4" = 1'-0"; 20 m at 1:100) on plain, turned,
UserUnit 2, mediabox-offset, cropped and cropped + offset + turned pages, through the Scale chip, the Linear tool, the
estimate and the Calibrate card, then changes the scale after takeoff. It reads each length to a hundredth of a foot.
`python e2e/scale-geometry-pdfs.py /tmp/scale-geometry` writes its plans and expected end points; run it against a
local-mode server (`OTP_LOCAL=1`, `OTP_REQUIRE_SIGN_IN=0`) with `OTP_E2E_URL` and `OTP_E2E_PDF_DIR`.

`scale-sheets.mjs` (an app whose account has the Plan Indexer, or none: the open-source scale reader is free) indexes a six-sheet set that prints
a different scale on every sheet (`python e2e/scale-set-pdf.py /tmp/scale-set.pdf`) and checks that four sheets opened
side by side each offer, and keep, their own printed scale (1/8", 1/4", 1" = 20', 1:100), and that the "NOT TO SCALE"
and unlabelled sheets offer none.

`scale-while-reading.mjs` (signed in to the fake platform, `backend/tests/fake_ka_platform.py --user pat --scripted-tools`,
no stand-in) drops a fictional 40-sheet set (`python e2e/reading-set-pdf.py /tmp/set40.pdf`) heavy enough that its read takes minutes and times what a new account sees
while it is read: the sheet on screen, the first scale chip, a scale picked by hand from the Scale menu and a measurement,
then the read finishing; the hand-set scale must stay (the read only offers) and no request may wait on the whole set's
read. `OTP_E2E_MODE=indexer` (default: the Plan Indexer job stays queued, the free readers answer meanwhile) or `free`
(no Plan Indexer). It prints the timings as one JSON line.

`cost-labor-import.mjs` imports the fictional contractor price lists and labor sheets
(`backend/tests/fixtures/cost_imports`) through the Library import wizard of a local-mode server (`OTP_LOCAL=1`, `OTP_REQUIRE_SIGN_IN=0`, a
fresh `SPLINE_WORKSPACE`), uses them in an estimate and checks the totals to the cent. See
[cost and labor imports](../docs/COST_LABOR_IMPORT.md).

`cost-import-formats.mjs` drives the same wizard with the files that once failed (a Windows-1252 CSV, a quote photo taken
upside down or turned, an .ods and .xls with a merged title band, a pasted email quote, a labor sheet headed "Journeyman
Rate") and checks the matched columns, the questions and the dry-run rows on screen. `python
e2e/cost-import-formats-files.py /tmp/ui-files` writes its inputs (OTP_E2E_FILES); the .ods/.xls need LibreOffice.

`ui-project-stability.mjs` checks project/estimate screen jumps, rate-editor focus
and draft preservation through delayed/failed repricing, and drawing-progress
layout at desktop and phone widths. It uses a disposable files-mode fixture;
see [setup, coverage and evidence](../docs/PROJECT_UI_STABILITY.md).

`manual-takeoff-math.mjs` independently verifies manual quantities through actual
PDF drawing, cuts, copy/paste, calibration and scope publication. The companion
`manual-real-plans.mjs` binds two external public plans to the existing reference
keys and exercises manual/explicit-stroke measurements. See
[manual takeoff validation](../docs/MANUAL_TAKEOFF_VALIDATION.md) for local fixture
requirements, completed coverage and restrictions.

`index-progress.mjs` also runs in the files-mode CI tenant. It verifies an actual
owned PDF upload/index and controlled browser progress/readiness/error states,
including a second upload without remounting. See
[uploaded drawing progress](../docs/INDEXING_PROGRESS.md). Set
`OTP_INDEX_SCREENSHOT_DIR` to capture its synthetic processing and ready screens.

`canvas-live.mjs` opens two authenticated Chromium contexts against a disposable local Postgres
tenant. It checks push rendering, undo safety, small-operation saves, local draft/conflict choices,
idle convergence and replay after losing a committed response and reloading the tab. It creates
and deletes its own synthetic project. It refuses non-local URLs.

Install the separate test dependencies with `npm ci --prefix e2e`, then install Chromium with
`cd e2e && npx playwright install chromium`. An installed system Chromium can instead be selected
with `OTP_CHROMIUM_PATH`. The test can import an existing Playwright installation through
`OTP_PLAYWRIGHT_MODULE` (absolute path to its `index.mjs`).

Use a dedicated, disposable Postgres database; do not point these commands at company data.
The environment's Postgres test service is suitable. Bootstrap refuses to reuse an existing
folder and writes generated passwords to a private file:

```bash
backend/.venv/bin/python e2e/bootstrap.py /tmp/otp-browser-tenant
npm --prefix frontend run build
DATABASE_URL="$OTP_TEST_DATABASE_URL" OTP_COLLAB_STORE=postgres \
  SPLINE_PRODUCT=opentakeoff SPLINE_WORKSPACE=/tmp/otp-browser-tenant/workspace \
  backend/.venv/bin/python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8003
```

In another terminal:

```bash
OTP_E2E_URL=http://127.0.0.1:8003 \
  OTP_E2E_SEATS_FILE=/tmp/otp-browser-tenant/seats.json \
  OTP_E2E_PDF=/tmp/otp-browser-tenant/A101.pdf npm --prefix e2e run canvas
```

`canvas-seats.mjs` (`npm --prefix e2e run seats`, same environment) runs the seat matrix. Bootstrap also creates an owner
seat (`olive`), a project viewer (`vic`) and a stranger (`eve`). It checks that reopening a canvas writes nothing for
any seat, that pushed edits reach editor, viewer and owner canvases without a reload or an echo, and that `/ops`
refuses viewer, owner and stranger and 409s a stale financial write.

`canvas-reopen.mjs` (`npm --prefix e2e run reopen`) is the narrow guard behind that rule: one editor reopens an unedited canvas
twice and no non-GET request, annotations rev or live sequence may move. It runs against both a files-mode and a live
(Postgres) server. Server-owned ledgers in the live snapshot (`_agent_receipts`) are not part of what the canvas builds,
so they must never diff into a delete (`frontend/src/lib/canvasOps.js`; unit test in `scripts/test_canvasops.mjs`).

CI runs `canvas-seats`, `canvas-reopen` and `canvas-live` in the `e2e` job of `.github/workflows/ci.yml` via
`scripts/run_e2e.sh`, which starts its own disposable servers (live on `E2E_LIVE_PORT`, files on `E2E_FILES_PORT`) and uses the
system Chrome (`OTP_CHROMIUM_PATH`). Locally: `DATABASE_URL=<disposable pg> PYTHON=backend/.venv/bin/python bash scripts/run_e2e.sh`.

Set `OTP_E2E_SCREENSHOTS` to an existing output directory to save synthetic evidence. Stop the
server and delete the disposable tenant/database after the run. Hosted latency and failure tests
remain separate rollout gates; this browser check does not establish those criteria.

`estimate-live.mjs` checks two estimate browsers: focused draft preservation with an attributed
hint, updates in another row, financial conflict choices, convergence, a late receipt while
another input has an unsaved draft, and lost-response/reload replay preserving a later edit.
It seeds only its own synthetic project through `seed-estimate.py` and deletes it afterward.
Run against the same disposable local database and workspace as the server:

```bash
DATABASE_URL="$OTP_TEST_DATABASE_URL" OTP_COLLAB_STORE=postgres \
  SPLINE_WORKSPACE=/tmp/otp-browser-tenant/workspace \
  OTP_E2E_URL=http://127.0.0.1:8003 \
  OTP_E2E_SEATS_FILE=/tmp/otp-browser-tenant/seats.json npm --prefix e2e run estimate
```

`estimate-live-fields.mjs` (`npm --prefix e2e run estimate-fields`, same environment) races the money fields: one seat holds an
unsaved labor-margin draft while the other saves an add-on cost (the draft survives, the cost lands), then both seats edit the
same add-on cost and the same margin (attributed hint, the 409 dialog with keep-theirs and use-mine, a push arriving while the
dialog is open, convergence), and checks the draft wrapper leaves each field's row layout alone.

The seeder defaults to `backend/.venv/bin/python`; override it with `OTP_E2E_PYTHON` if needed.
Restart the server with `OTP_LIVE=0` and run the same check to exercise polling fallback.

Run `npm --prefix e2e run presence` with the same database, workspace, seat-file and PDF settings
to check editing badges, avatars, cursors, Follow between different viewport sizes and sheets,
and disconnect cleanup. The test uploads two distinct synthetic drawings and seeds only its own
project. Set `OTP_E2E_FORCE_SSE=1` to force one browser through SSE and its HTTP presence publisher.

Run `npm --prefix e2e run comments` with the seat-file and browser settings to exercise two
reviewers on a synthetic project without a model: mention, reply, resolve, reopen, live updates,
reviewer permission boundaries and a late receipt preserving a newer composer draft. The test
creates and deletes its own project and needs no drawing or AI provider.

`project-parity.mjs` / `project-parity-diff.mjs` compare the Project page of two builds (for example main and a
refactor branch) on identical synthetic workspaces: every tab, three seats (admin, estimator, read-only owner) and the
Flooring suite on and off, fingerprinting each visible control (with its disabled state and value), the visible text, the
API calls and console errors. Reset the built-in demo project (`POST /api/demo/reset`) on each server first, run
`node e2e/project-parity.mjs http://127.0.0.1:<port> <label> <out-dir>` against each, then
`node e2e/project-parity-diff.mjs <dirA> <dirB>`; it exits non-zero on any difference.

### Notification bell

With the same disposable local tenant and synthetic seats as the comments check, run
`node e2e/notifications.mjs`. It checks private live delivery outside a project, linked thread
navigation, read count across two tabs, and notification persistence after reload. SMTP is
validated by the backend loopback sink test; no real mail is sent.

### History

`node e2e/history.mjs` uses the same disposable local Postgres tenant and seats. Pass
`DATABASE_URL`, `OTP_COLLAB_STORE=postgres` and `SPLINE_WORKSPACE` for the local estimate seed.
It checks attributed live revert, version preview, stale restore refusal, a fresh confirmed
restore, the estimator/lead restore boundary, and the submitted-bid confirmation (declining changes nothing; confirming reverts). No AI provider is needed.


### PDF session record

`node e2e/session-record.mjs` uses the disposable tenant and synthetic seats. It downloads
an actual PDF through the reviewer Activity view and checks filename/bytes and date validation.
Set `OTP_E2E_EVIDENCE_DIR` to save the synthetic PDF and export-control screenshot.

### Estimating documents and unresolved alternates

`node e2e/estimating-documents.mjs` checks category-specific prices across the
live estimate, proposal, takeoff JSON and accounting CSV, plus missing-quantity
alternate wording in the browser. Run against a disposable local tenant with
`OTP_E2E_URL`, `OTP_E2E_SEATS_FILE`, `SPLINE_WORKSPACE`, the same
`SPLINE_PRODUCT`/`OTP_COLLAB_STORE` as its server, and `OTP_E2E_PYTHON` pointing
to the backend interpreter. Set `OTP_E2E_EVIDENCE` to save fictional screenshots.
The check seeds and deletes only its own project and makes no provider calls.

### Agent estimate pencil

`node e2e/estimate-proposals.mjs` uses the disposable local Postgres tenant, same synthetic
seats and estimate seed variables. It adds a temporary personal agent token and removes only
that token afterward. It checks live pencil, human acceptance, stale/unseen suggestion guards,
rejection and reviewer restrictions. No AI provider call is made.

### High-impact action leases

`node e2e/action-locks.mjs` uses the same disposable local Postgres tenant,
synthetic seats and estimate seed variables. It holds a test-only template lease
and checks the live named notice, disabled bid action, an ordinary live quantity
edit, server refusal of a competing action, and release in both browsers. The
private fixture is created with mode 0600 and removed afterward. No AI provider
call is needed. Set `OTP_E2E_EVIDENCE_DIR` to save a synthetic screenshot.

### Two app servers

`node e2e/replicas.mjs` uses two disposable local app servers with separate cache
directories, the same test-only Postgres database and signing/encryption secrets,
and `OTP_MULTI_REPLICA=1`. Set `OTP_E2E_URL` and `OTP_E2E_SECOND_URL` (defaults 8005
and 8006), plus the same synthetic seat and seed variables. Import the synthetic
seats into the shared workspace first. No production bucket is used.

Run `python e2e/r2-fixture.py --port 9001` for a disposable in-memory S3 byte
fixture. Set both servers' `OTP_R2_ENDPOINT=http://127.0.0.1:9001`,
`OTP_R2_BUCKET=otp-disposable`, and disposable AWS credentials. This exercises
boto3 PUT/GET transport, not hosted R2 availability or signature verification.
The reassess check needs no AI key (the app takes none). Leave `SPLINE_RISK_ENGINE` off so this
deterministic check makes no AI-provider call. Clear any unrelated AWS profile
override in the fixture environment.

The browser check covers a drawing uploaded on one server and read through a
fresh cache on the other, chunks crossing servers, live quantities, shared
durable job status and cross-server logout. The isolated backend process test
also kills a server mid-transaction and retries the same operation on another.
Hosted long-lived sockets, latency, fault runs and 14 clean replay days remain
separate [rollout gates](../docs/MULTIPLE_REPLICAS.md).

### Mention-email unsubscribe

`node e2e/mention-unsubscribe.mjs` opens its own loopback SMTP sink (`E2E_SMTP_PORT`, default 2525; never
real mail), so the tenant must be started with `OTP_MENTION_EMAIL=1`, `OTP_SMTP_HOST=127.0.0.1`,
`OTP_SMTP_PORT`, `OTP_SMTP_SECURITY=plain`, `OTP_SMTP_FROM` and `OTP_PUBLIC_URL` (`scripts/run_e2e.sh` does this).
It flips the profile toggle off and on, checks that an off seat gets the bell but no mail, reads the RFC 8058
headers off a captured mail, follows the link in a signed-out browser, sends the provider-style one-click POST,
re-subscribes from the page, and checks the read-only owner seat can flip its own switch. Set
`OTP_E2E_EVIDENCE_DIR` to save screenshots.

### Revisions and addenda (free, signed out)

The addenda flow is free: these scripts run against a signed-out local app with no account and no Plan Indexer. No CI
job runs them (the private repository spends no Actions minutes); run them by hand before a change to addenda, Compare,
the slip-sheet or the canvas header lands, at **1280 and 1600 px** (below about 1450 px the canvas header hides the word
"Sheets": the button is found by `aria-label="Sheets"` / `data-testid="canvas-sheets"`, never by its text).

```bash
npm --prefix frontend run build                     # the server serves backend/static
export OTP_LOCAL_TOKEN=$(python3 -c 'import secrets;print(secrets.token_hex(16))')
OTP_LOCAL=1 OTP_REQUIRE_SIGN_IN=0 SPLINE_WORKSPACE=$(mktemp -d) SPLINE_SESSION_SECRET=<32+ chars> OTP_SECRET_KEY=<32+ chars> \
  KENTUCKY_AI_URL=http://127.0.0.1:9 python backend/local_server.py --port 8765 &     # a dead platform address: signed out
export OTP_E2E_URL=http://127.0.0.1:8765

# the small two-sheet set (A101/A102/A103): record, pair by hand, Auto-match locked, carry, Compare (4 regions), remove
python e2e/revision-fixtures.py /tmp/rev-fx
for w in 1280 1600; do OTP_REVISION_FIXTURES=/tmp/rev-fx OTP_E2E_WIDTH=$w OTP_REVISION_SHOTS=/tmp/free-addenda-$w node e2e/free-addenda.mjs; done
# the same set, numbers to the cent: C1-C4, the half-size re-plot aligning itself, R2 re-fitted, Keep / Undo / reload
OTP_REVISION_FIXTURES=/tmp/rev-fx OTP_E2E_WIDTH=1280 OTP_E2E_HEIGHT=800 node e2e/revision-known-changes.mjs

# the clinic set and the 60-sheet set (e2e/revision_fixtures.py, made in a temp dir when OTP_REVISION_FX is unset)
python e2e/revision_fixtures.py /tmp/clinic-fx
for w in 1280 1600; do OTP_REVISION_FX=/tmp/clinic-fx OTP_E2E_WIDTH=$w OTP_REVISION_SHOTS=/tmp/rev60 node e2e/revision-60.mjs; done
# carrying takeoff across revisions (plan 0.4-0.8, 1.8, 2.4-2.6, 2.8): re-fit 104/105 to the moved wall, no false
# double counts, Ctrl+Z undoes a carry, the Addendum 2 chain and split (111 proposed), possible new items, the report
for wh in 1280x800 1920x1080; do OTP_REVISION_FX=/tmp/clinic-fx OTP_E2E_WIDTH=${wh%x*} OTP_E2E_HEIGHT=${wh#*x} \
  OTP_REVISION_SHOTS=/tmp/rev-carry-$wh node e2e/revision-carry.mjs; done
# the revisions UI (plan 0.7, 1.4, 1.6, 1.7, 3.3, 3.4, 3.5): Compare from the record / picker / Plan set / Shift+C as a
# modal dialog, a kept two-point alignment and the pre-carry warning, Don't draw on a replaced sheet, the door and
# room-finish schedule changes with the re-tag (other trades' rows locked), the bid-day checklist and the proposal sentence
for wh in 1280x800 1920x1080; do for t in light dark; do OTP_REVISION_FX=/tmp/clinic-fx OTP_VIEWPORT=$wh OTP_THEME=$t \
  OTP_REVISION_SHOTS=/tmp/rev-ui-$wh-$t node e2e/revision-ui.mjs; done; done
```

Playwright is imported as the other scripts do (`OTP_PLAYWRIGHT_MODULE=<…>/playwright/index.mjs` when it is not installed
beside `e2e/`; `OTP_CHROMIUM_PATH` for a system Chrome). Deliberately breaking the Sheets label (or its test id) fails
both scripts at their first canvas step.

`e2e/revision_fixtures.py` writes the fictional "Maple Street Clinic" set (Example Architects) with `ground_truth.json`:
the bid set (A0.1, A1.1, A2.1, A5.1, E1.1, S1.1), Addendum 1 (narrative + A2.1, the 104/105 wall moves 6'-0" east),
Addendum 2 (narrative + A2.1, A1.1, E1.1 and a new A2.2), a full Revision 2 set, two image-only scans, a renumbered
sheet (A2.01), an ASI, and a 60-sheet set with a 15-sheet re-issue. Nothing is committed: the PDFs are made on demand
(about 20 s). Its `clinic_bid_set.pdf` is not the two-sheet set's file of the same name: keep the directories apart.

`e2e/lib/revisionApp.mjs` is the shared helper for these scripts: `connect({viewport, theme})` opens one signed-out
local session (the token exchanged at `/api/local/session` for the cookie, then `/api/account/skip`; a local app has no
`/api/login`), and the app object has `api`/`ok`, `createProject(name, files)`, `upload`, `openDocuments(pid, view)`,
`openAddenda`, `openSheet`, `sheetsButton()`, `recordUI(pid, {number, date, files})`, `pairUI(page, target)`, `scaleAPI`,
`shot(name)` (to `OTP_REVISION_SHOTS`), `clean()` (throws on page errors, console errors, failed requests or 5xx) and
`close()`; `fx(name)`, `groundTruth()`, `sheetId(file, page)` and `until(fn)` are exported beside it.

`e2e/foreman-addendum.mjs` checks the Foreman "Addendum in" mission (record → pair → compare → carry): signed out, the
Addenda screen says in one line that the guide needs a free Kentucky AI account; with `OTP_E2E_SIGNED_IN=1` against
the fake platform (`backend/tests/fake_ka_platform.py`, see `integration-journey.mjs`) it walks the mission on the
clinic fixtures and checks it never ticks the acknowledgement.

`library-and-total-fit.mjs` (any local server; the command is in its header) checks three layouts at deviceScaleFactor 1
on fictional rows it writes: the Library items grid keeps Unit at 1024 px and Supplier from 1280 px, a 200-character labor
class name ends in an ellipsis (whole in its title) inside its pane, and a twelve-digit bid total stays in the Bid total card.
