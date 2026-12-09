# Working on OpenTakeoff

Notes for people and coding agents contributing to this repository.

## Layout

- `backend/` — FastAPI app (`main.py` and routers), Python 3.12. Tests in `backend/tests/` (pytest).
- `frontend/` — React + Vite app; `npm run build` writes into `backend/static/`.
- `mcp/` — the MCP server and the Node engines the backend runs (`mcp/scripts/engine_cli.mjs`).
- `e2e/` — browser scripts (Playwright) against a running app.
- `scripts/` — developer tools and the Node unit suites (`scripts/test_*.mjs`).

## Free and paid

This repository is the free, locally run app. Paid features run on Kentucky AI's servers and are reached only
through the signed-in Kentucky AI account (`backend/kentucky_ai.py`, OAuth). Keep that line where it is:

- The app loses nothing the open-source OpenTakeoff app reads for free (owner, 2026-11-24). Opening, rendering, page
  counts and sizes, uploads, exports and the manual tools (snapping to linework, Symbol Sweep, line trace, One-click's
  flood, counts, areas, markups) are free, and so is what the open-source app reads: page text, search, sheet numbers,
  the printed scale, the sheet graph with find_schedule and resolve_tag, room-finish schedules, room numbers and drawn
  door swings, the Doors Suite's door schedule and door hardware sets (spec 08 71 00), read in the browser by the open-source
  `frontend/src/lib/os/doorSuite.ts` as the open-source app does (owner 2026-12-01: doors only; window schedules, wall-type
  legends, floor finishes, other trades' schedules and the rest of the spec books stay paid), the on-device text reader (Read page text / Read picture text: `frontend/src/lib/os/ocr` in the browser,
  models from `backend/os_models`) and Find more doors (the door model on this computer, `backend/door_detect.py`). Without the Plan Indexer those come from `backend/os_reading.py`, which runs the open-source code itself
  (`frontend/src/lib/os`, verbatim, through `mcp/scripts/os_read_cli.mjs`); never add Plan Indexer or private reader code
  to that path. Everything beyond it (the index pass, sheet titles, every trade's schedules, legends, drawn-run reads,
  the server's OCR, placed doors and walls, the project record, spec books, the hosted door model) goes through
  `backend/plan_reading.py` (`require()`). Route new paid readers through `pdfdoc` or that gate.
- The sheet graph, the project record and spec books come from the Plan Indexer client
  (`backend/plan_indexer_client.py`); Kentucky AI models and Teams go through
  `kentucky_ai.call(...)`.
- The Plan Indexer's own code (its page readers, the former test stand-in, the reading engines) does not live in this
  repository: the app calls it through its API only, and the tests replay its recorded answers
  (`backend/tests/served_answers.py`). `scripts/paid_code_removed.txt` lists what was removed and
  `scripts/check_paid_code.py` (CI, `backend/tests/test_paid_code_removed.py`) fails if any of it comes back.
- The MCP server serves every tool of the open-source server with its own arguments (`mcp/app/oscompat.js`, pinned list
  `mcp/app/os_tools.json`); `docs/MCP_PARITY.md` is the comparison (`npm run parity --prefix mcp -- --os <checkout>`) and
  `mcp/test/os_parity.e2e.test.mjs` fails when one is missing or refuses on a free account.
- Free plan reading is the open-source app's own readers (`backend/os_reading.py` over `frontend/src/lib/os`, copied
  verbatim from the pre-1.0 open-source app, commit `bcabadca`); keep them verbatim and Premium's adaptations outside `lib/os`.
- No AI provider keys in the app: in-app AI runs on Kentucky AI models with the sign-in token only (no pasted key). A
  person's own AI subscription works through the MCP server.
- A paid feature without access raises `kentucky_ai.PaidFeatureLocked`; the API answers 402
  `paid_feature_locked` and the UI shows `PaidFeatureLocked`. Never degrade silently to a smaller answer.
- Never add API keys, service tokens or private hostnames to the app.

## Docs and pictures

- `docs/README.md` is the index; keep it current when you add or remove a doc.
- The agent wiki lives in `mcp/app/wiki.js`; after editing it run `node scripts/export_wiki.mjs` to refresh
  `docs/AGENT_WIKI.md`.
- README pictures are captures of the real app on public bid sets (`docs/img/workflow/`, `docs/img/app/`), never drawn
  or generated illustrations. Say how a capture was made (sped up, demo patches, placeholder prices) next to it, as
  `docs/demo/mt-orab-1129.md` does.

## Checks

```bash
(cd frontend && npm ci) && (cd mcp && npm ci)   # once per fresh clone or worktree
node scripts/check_node_packages.mjs           # names any `npm ci` still missing
cd backend && python -m pytest -q -n auto
(cd frontend && npm run build)
for f in scripts/test_*.mjs; do node "$f"; done
```

A fresh clone or `git worktree add` has no JavaScript packages: without them the Node suites stop on
`ERR_MODULE_NOT_FOUND` and a backend save of measured geometry refuses (the quantity ruler is Node). Install them first.

Run the checks that cover your change before opening a pull request, and follow
`.github/pull_request_template.md`. Do not weaken a test to make it pass.

For the PR's evidence (before/after screenshots, a recording, a test that fails without the fix, and a note on how
each was gathered), follow `.claude/skills/pr-evidence/SKILL.md`. Claude Code loads it as the `pr-evidence` skill;
other agents can read it as plain instructions.

## Data

Use fictional fixtures. No customer drawings, vendor prices, real company or person names, credentials or keys in
code, tests, fixtures or documentation.
