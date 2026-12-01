# MCP workflow bench

A scripted conformance benchmark of `opentakeoff-mcp` against a **real local OpenTakeoff app** (`OTP_LOCAL=1`, its
own temp workspace): known-answer plan sets driven over stdio through the MCP server, the person's half included.
It is **not** an agent-performance claim: the rooms' rings come from the references; no model traces anything.

Ported from the open-source repository's `evals/mcp-workflow-bench` (same plan sets, same references and hashes;
see `plan-set/SOURCE.md` for provenance — every sheet is a public government record or the synthetic control).

| Set | Sheet | Scale (set by the person) | Exercises |
|---|---|---|---|
| `control` | synthetic four-room plan | 1/4" = 1'-0" | the analytic baseline, single-line 3 pt walls |
| `stcloud` | VA St. Cloud AF101 finish plan, page 1 | 1/8" = 1'-0" | a two-page file, double-line walls, hatch |
| `roseburg` | VA Roseburg A-03a | custom (NTS; from a 3'-0" door leaf) | page rotation 270, a non-standard scale |
| `porterville` | Porterville ADU A1-101 | 1/4" = 1'-0" | door-jamb notches, small closets |

Per set, in both **staged** and **flat** tool exposure:

1. the person connects the agent (`POST /api/mcp/connect`, the Settings button);
2. the agent: `create_project` → `upload_documents` (the PDF from disk, hash pinned) → `open_sheet`;
3. the person confirms the scale (an agent cannot);
4. the agent: in staged mode a measure tool is refused until `open_tool_stage`; `add_condition` per finish →
   `propose_takeoff` (pencil) → `get_sheet_image` overlay (saved as evidence) → `verify_takeoff`;
5. `propose_shape_review keep` answers `awaiting_approval` with a review link — nothing ran; the person approves;
   the shapes are no longer pending;
6. `export_dxf` and `export_marked_set` saved with `save_to`; a foreign file at the path is refused and untouched.

**Gating** (exit 1 on failure): every step above; the sheet frame equals the reference's; the app's ruler agrees with
the ring it stored; each measured SF equals the known answer **plus exactly the change the app disclosed** (its
floor-edge cleanup straightens agent rings and reports each change in `straightened`); staged and flat measure the
same.

**Accuracy** (gating by default): measured SF against the estimator-traced reference within the reference's 0.75%
tolerance. All 19 rooms measure exactly: an agent ring already on the drawing is left as drawn (floor_edges
`on_linework`), and when the cleanup does run it snaps to the room-side face of a stroke and keeps jamb notches.
`--report-accuracy-only` reports accuracy without failing on it.

```sh
npm ci --prefix mcp && npm ci --prefix frontend      # the app's JS engines
pip install -r backend/requirements.txt              # or OTP_PYTHON=<a venv python with them>
node evals/mcp-workflow-bench/run.mjs --out /tmp/otp-mcp-bench [--sets control,porterville] [--report-accuracy-only]
node --test evals/mcp-workflow-bench/score.test.mjs
```

The output directory must be new. It holds `summary.json` (per mode and set: scores, the app's straightening report,
the approval state, export sizes, expected refusals, call counts) and the overlay PNGs, DXFs and marked PDFs.
CI runs it only on a ready pull request that touches `mcp/` or the agent tools (`.github/workflows/mcp-bench.yml`).
