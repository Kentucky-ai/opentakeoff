# Capturing evidence

How to run `main` and a PR branch side by side, drive them with one script, and get screenshots, recordings and test
output a reviewer can trust.

## Contents
- Set up once
- Start main and the branch
- Write the capture script
- Recordings: WebM to MP4 and GIF
- Plans to use
- Tests that fail without the fix
- Running CI's checks
- Stop and clean up

## Set up once

Follow `CONTRIBUTING.md`, "Set up the app from source": a Python 3.12 venv at `backend/.venv` with the requirements,
`npm ci` in `frontend/` and `mcp/`. The capture helpers load Playwright from `frontend/node_modules`. If its browser is
not downloaded yet:

```bash
(cd frontend && npx playwright install chromium ffmpeg)
```

Two overrides help on machines that already have a Playwright and browser installed elsewhere:
`OTP_PLAYWRIGHT_MODULE=/path/to/node_modules/playwright/index.js` picks that Playwright (it must match the browser), and
`OTP_CHROMIUM=/path/to/chrome` picks the browser binary. Recording video needs Playwright's own ffmpeg, so if recording
fails with "Video rendering requires ffmpeg binary", use the Playwright that came with the browser.

`ffmpeg` on the PATH converts recordings (`brew install ffmpeg`, `apt-get install ffmpeg`).

## Start main and the branch

```bash
S=.claude/skills/pr-evidence/scripts
E=/tmp/pr-evidence/pr-736            # or the scratchpad; never inside the repo
git fetch origin main
$S/start_app.sh origin/main 8765 $E  # main, in a worktree under $E/worktrees, built fresh
$S/start_app.sh .           8766 $E  # the branch as checked out (or pass the PR's head SHA)
```

Each run writes `$E/app-<port>.env` (URL, token, commit) for the capture script and prints the commit it is serving.
Write those commits into the "How this evidence was gathered" note.

The server runs in local mode with no sign-in required and a fresh, empty workspace, so both sides start identical.
Each needs about 20 seconds the first time (the frontend build); later starts are a few seconds.

If the PR changes `backend/requirements*.txt`, the shared venv may not match one side. Make a venv in that worktree
and start it by hand with the same environment variables `start_app.sh` sets.

## Write the capture script

Write one script, in `$E`, that takes the `.env` file and an output folder and does the whole flow. Run it once per
side and color scheme. Using `scripts/capture_lib.mjs`:

```js
// $E/capture.mjs  —  node $E/capture.mjs <app.env> <out-dir> <light|dark>
import { openApp, newProject, skipFirstRun, shot, finish } from "<repo>/.claude/skills/pr-evidence/scripts/capture_lib.mjs";

const [env, out, scheme] = process.argv.slice(2);
const app = await openApp({ env, out, scheme, record: scheme === "light" });   // one recording is enough
const pid = await newProject(app, "Evidence", "<repo>/backend/data/sample_project/Porterville ADU Plan 3 - Public Set.pdf");
await app.page.goto(`${app.url}/projects/${pid}`);
await skipFirstRun(app);

await app.page.getByRole("tab", { name: "Documents" }).click();
await app.page.getByText("M-102").waitFor();
await shot(app, "01-documents-before-rename", "M-102 under Mechanical before the rename");
// … the steps of the change, each followed by a shot …

await finish(app);   // writes capture-<scheme>.json: commit, browser, viewport, every shot's caption, /api requests, page errors
```

```bash
for side in main:8765 branch:8766; do for scheme in light dark; do
  node $E/capture.mjs $E/app-${side#*:}.env $E/${side%:*} $scheme
done; done
```

Things that keep it honest and readable:

- **Wait for the thing, not for time.** `getByText("M-102").waitFor()` beats `waitForTimeout(3000)`: a timed wait
  captures a spinner on a slow machine. Avoid `waitForLoadState("networkidle")`; the app keeps polling, so it can hang.
- **Find elements the way a person does**: `getByRole`, `getByText`, `getByTestId`, as the scripts in `e2e/` do.
  `e2e/` has working flows for most surfaces (canvas, estimate, imports, sheets); borrow from the nearest one.
- **The canvas is ready** when `[data-presence-stage][data-render-status=ready] > canvas` exists (`e2e/geometry-free-tools.mjs`).
- **Screenshot the part that changed.** `shot(app, name, what, { clip: {x, y, width, height} })` or
  `locator.screenshot()` keeps the eye on the change; take a full-page shot too when the surrounding layout matters.
- **Same viewport on both sides.** The defaults (1440×900 at device scale 2) make pictures that stay sharp on a
  reviewer's screen. Use a phone viewport only when the PR is about small screens.
- **Light and dark.** The app follows the browser's color scheme when no look is saved, so `scheme` is enough.
- **Facts from the log, not memory.** `capture-<scheme>.json` holds the `/api` requests and page errors. Quote them
  ("the only request so far is `manifest.json`"); a page error during the flow is a finding, so report it.
- **The first-run dialog and tour are skipped** by default. Pass `firstRun: true` to `openApp` when the PR changes them.

## Recordings: WebM to MP4 and GIF

Playwright records WebM. GitHub plays inline only the videos it hosts itself (files dragged into the PR editor), so
publish an MP4 to link to and a small GIF that plays inline:

```bash
ffmpeg -y -i flow-light.webm -vf "scale=1280:-2" -c:v libx264 -pix_fmt yuv420p -movflags +faststart flow.mp4
ffmpeg -y -i flow-light.webm -vf "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer" flow.gif
```

Cut idle stretches (a long read, an upload) with `-ss`/`-to` per segment and `concat`, or speed them up with
`setpts=0.5*PTS`, and say which in the note ("idle frames cut at 0:12–0:31", "sped up 2×"). Keep the GIF under about
10 MB; lower `fps` or `scale` if it isn't. Delete the WebM before publishing.

A GPU or compositor effect (blur after zoom, a canvas layer) can look fine in headless Chromium and wrong in a real
browser. Record those headed (`chromium.launch({ headless: false })`) or on the author's machine, and say so.

## Plans to use

Real, shareable plans, so the evidence shows real title blocks and real linework:

| Plan | Path | Good for |
|---|---|---|
| Porterville ADU Plan 3 (public set) | `backend/data/sample_project/Porterville ADU Plan 3 - Public Set.pdf` | Most UI flows; the sample project |
| Sample plan / finish plan / MEP set | `backend/tests/fixtures/os/*.pdf` | Readers, schedules, sheet numbers, trades |
| Known-size generated sheets | `python e2e/geometry-plan.py <dir>`, `e2e/scale-geometry-pdfs.py`, `e2e/integration-plan.py` | Exact quantities: every figure checkable by hand |
| Public bid sets | anyone can download them; name the set and its source | Scale and variety |

Never a customer drawing, a vendor price list or a real company or person's name. A generated fixture backs a number;
it does not replace a real plan for a visible change.

## Tests that fail without the fix

```bash
git stash push -- <the fix's files>      # keep the new test, drop the fix
node scripts/test_<suite>.mjs 2>&1 | tee $E/test-before-fix.txt   # or: cd backend && .venv/bin/python -m pytest -q tests/test_<x>.py
git stash pop
node scripts/test_<suite>.mjs 2>&1 | tee $E/test-after-fix.txt
```

Paste the failing assertion (a few lines, not the whole log) into the body. If the test can't fail without the fix,
it doesn't test the fix: say so to the user before going on.

For an engine or reader change, run the same inputs through `main` and the branch and diff the full output. Then make
a few mutants (break the new code in each way a regression could), run the tests, record which test caught each, and
revert every mutant with `git checkout -- <file>`.

## Running CI's checks

The checks in `AGENTS.md` cover most PRs:

```bash
node scripts/check_node_packages.mjs
cd backend && .venv/bin/python -m pytest -q -n auto
(cd frontend && npm run build)
for f in scripts/test_*.mjs; do node "$f"; done
(cd mcp && npm test)      # if mcp/ changed
```

For a draft PR (CI skips the heavy jobs), read `.github/workflows/ci.yml` and run each job's steps, then report a row
per job. When something fails, run the same test on `main` in the worktree `start_app.sh` made. Write "fails the same
way on `main`" only after you've seen it, with the machine ("on this machine, Linux").

## Stop and clean up

```bash
for f in $E/app-*.env; do kill "$(. "$f"; echo "$APP_PID")"; done
git worktree remove --force $E/worktrees/<sha>     # or: git worktree prune after deleting $E
```
