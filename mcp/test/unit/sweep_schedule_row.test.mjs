// sweep_schedule_row (MCP audit 2026-12-03): the row comes from the free text-layer schedules when the sheet graph has
// none, and the geometry sweep is bounded: one sweep per sheet that draws the tag, never one sweep over the whole set.
import { test } from "node:test";
import assert from "node:assert/strict";
import { runOs, OsState } from "../../app/oscompat.js";

function ctx(hits) {
  const calls = [];
  return {
    calls,
    state: new OsState({}),
    pid: () => "p1",
    raw: async (name, _pid, args) => {
      calls.push({ raw: name, args });
      if (name === "resolve_tag") return { status: "unresolved" };
      if (name === "query_table") return { coverage: { reader: "free_text_layer" }, matches: [{ sheet: "a.pdf", kind: "plumbing",
        title: { text: "PLUMBING FIXTURE SCHEDULE" }, row: { key: "P2", all_cells: { MARK: { text: "P2" }, DESCRIPTION: { text: "WATER CLOSET" } } } }] };
      if (name === "search_drawings") return { hits };
      throw new Error(`unexpected ${name}`);
    },
    call: async (name, _pid, args) => { calls.push({ call: name, args }); return { is_error: false, json: { sheets: [], totals: { matches: 0 } } }; },
    ok: (x) => ({ ok: x }),
    fail: (m) => ({ fail: m }),
  };
}

const hit = (sheet, x) => ({ text: "P2", sheet_id: sheet, bbox_norm: [x, 0.5, x + 0.01, 0.51] });

test("sweep_schedule_row reads the row off the text layer and sweeps sheet by sheet", async () => {
  const sheets = ["a.pdf#2", "a.pdf#3", "a.pdf#4", "a.pdf#5", "a.pdf#6", "a.pdf#7"];
  const c = ctx([hit("a.pdf#2", 0.1), hit("a.pdf#2", 0.2), ...sheets.slice(1).map((s) => hit(s, 0.3))]);
  const out = (await runOs("sweep_schedule_row", { tag: "P2" }, c)).ok;
  assert.equal(out.row.status, "resolved");
  assert.equal(out.row.cells.DESCRIPTION.text, "WATER CLOSET");
  assert.equal(out.row.source, "free_text_layer");
  assert.deepEqual(out.tags_by_sheet["a.pdf#2"], 2);
  const sweeps = c.calls.filter((x) => x.call === "symbol_sweep");
  assert.equal(sweeps.length, 4);                        // bounded: at most four sheets, each its own sweep
  assert.equal(sweeps[0].args.scope, "sheet");
  for (const s of sweeps.slice(1)) assert.equal(s.args.sheet_ids.length, 1);
  assert.ok(sweeps.every((s) => s.args.scope === "sheet" || (s.args.sheet_ids && s.args.max_sheets === 1)));
  assert.deepEqual(out.not_swept, ["a.pdf#6", "a.pdf#7"]);
});

test("sweep_schedule_row with one sheet keeps the single sweep field", async () => {
  const c = ctx([hit("a.pdf", 0.1)]);
  const out = (await runOs("sweep_schedule_row", { tag: "P2" }, c)).ok;
  assert.ok(out.sweep && !out.not_swept);
});
