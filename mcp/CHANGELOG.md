# opentakeoff-mcp changelog

## Unreleased

- The local connector verifies the running app's TLS certificate, read from the private discovery file, before it
  sends a credential, and port probes carry no token. A hosted workspace takes an explicit HTTPS `OPENTAKEOFF_URL` with
  its own `OPENTAKEOFF_AGENT_TOKEN`. Choose **Connect** once for each workspace, and once after upgrading from a
  connector that stored only a port and token (#734).

## 1.0.2 (2026-12-05)

- Same as 1.0.1 (its publish run stopped at a test needing frontend packages; nothing reached npm).

## 1.0.1 (2026-12-05, not published)

- Tool schemas valid for Claude clients: `set_scale`, `stitch_sheets` and `view_sheet` load again (tuple `items` rewritten; every listed schema checked against JSON Schema 2020-12).

- `export_takeoff`, `export_bidsheet`, `export_condition_report`, `export_proposal`, `estimate_summary` and `build_estimate`
  work on a takeoff nobody indexed: with no estimate model, it is seeded from the canvas takeoff (conditions and accepted
  shapes, in the company's units and currency) instead of "no model — run parse first". Indexing stays the Plan Indexer's.
- `set_scale` takes `confirm: true`: the agent confirms the scale itself (the quantities and `send_takeoff_to_estimate`
  then see a confirmed scale). It is recorded as the agent's — origin actor `agent`, via `mcp/agent`, the time and who it
  acts for — and the canvas says "The agent confirmed this scale, not a person". A scale a person confirmed is never
  replaced by an agent (the answer says `kept`); the person's own click overrides an agent's confirmation any time. No
  automatic floor takeoff starts from an agent's confirmation, and it does not carry to other sheets.
- `derive_base` makes the base condition when it is missing (a linear condition by its tag, add_condition's defaults,
  `condition_created` in the answer), as the open-source server does; it refused "no condition 'RB-2'" when called with
  the app's own arguments (`propose`, `boundary_only`). A refused call leaves no condition behind. A missing source
  condition is still a refusal. Reading door openings off the plan stays the Plan Indexer's.
- `count_marks` is the open-source census: with no marks it reads them off the schedule tables (it answered 0 and "no
  equipment schedule read" before), counts on plan sheets only, never counts a tag inside a schedule table or a note's
  mention, and counts a tag by the value drawn under it (or, for an equipment mark, by its drawn device). A read that fails
  is named in `read_failures` and `complete: false`, never a silent zero.
- `load_plan` is fast on a big set (9 sheets: 21 s before, 2 s now; open-source in-process 0.8 s): one light read of the
  set gives every sheet's size, number and printed scale (no per-sheet vector calls), and anything still asked per sheet
  is asked six at a time.
- `one_click` and `detect_rooms` (the flood fill) are not listed and a call is refused, with the tools that work
  (`trace_room`, `floor_takeoff`, `measure_polygon`): the open-source server gates them the same way. The in-app agent
  does not get them either, and the person's own One-Click tool is untouched. `OPENTAKEOFF_ONE_CLICK=1` lifts the gate
  for the bench and lab use, the same switch the open-source server has.

## 1.0.0

- Works with the OpenTakeoff desktop app (projects, pencil proposals, the person's review) instead of a browser session.
- The 0.9 tool names keep working: each runs its 1.0 tool with the arguments translated (sheet → sheet_id, image px →
  verts_norm, finish tag → condition, path → save_to) or answers with the 1.0 tool to use. MIGRATION.md has the table.
  `OPENTAKEOFF_LEGACY_TOOLS=0` hides them. Voice (assistant_listen) is gone.

## 0.10.0

- The server is the app's own agent: it lists the in-app Assistant's tools (`GET /api/mcp/tools`) and runs each one
  through the Assistant's tool runner, with the same guards, staged tools, Kentucky AI catalogue tools and
  `takeoff://` resources. Follows the open-source `opentakeoff-mcp` 0.9.113.
- Removed the legacy direct-REST server (`mcp/server.js`, `OPENTAKEOFF_MCP_LEGACY=1`, `npm run start:legacy`,
  `test:legacy` and `smoke`). Its checks that still apply (schema-invalid arguments are refused naming the field;
  a backend that stops mid-session is a clean error, and the session recovers) now run against the app server in
  `test/unit/server.test.mjs` and `backend/tests/test_mcp_api.py`.
