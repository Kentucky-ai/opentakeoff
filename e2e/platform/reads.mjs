// the paid reads through the app's MCP tools (what an outside agent calls); prints one line per call
import { tool, short, step } from "./lib.mjs";
import { readFileSync, writeFileSync } from "node:fs";
const pid = readFileSync(new URL("./pid", import.meta.url), "utf8").trim();
const SPEC = process.env.SPEC_SHA || "dd3ca217098d4cdaab7af5725b8f2bc17d96241eee422d656d970fc215807c04";
const calls = JSON.parse(process.argv[2] || "null") || [
  ["get_plan_index", { sheets: true, limit: 50 }],
  ["name_sheets", { limit: 50 }],
  ["sheet_facts", { query: "ME-4" }],
  ["find_schedule", { kind: "door" }],
  ["find_schedule", { sheet_id: "X2534-01-plans.pdf#35" }],
  ["schedule_facts", { query: "door schedule", want: "count" }],
  ["schedule_facts", { query: "mechanical equipment schedule ME-4", want: "rows" }],
  ["get_sheet_graph", { part: "summary" }],
  ["get_sheet_graph", { part: "rooms", limit: 20 }],
  ["room_facts", { room: "101", topic: "finish" }],
  ["door_facts", { door: "101" }],
  ["read_drawn_doors", { sheet_id: "X2534-01-plans.pdf#5" }],
  ["search_drawings", { q: "fire extinguisher cabinet", limit: 5 }],
  ["read_printed_scale", { sheet_id: "X2534-01-plans.pdf#5" }],
  ["get_spec_index", { limit: 20 }],
  ["get_spec_sections", { source_sha256: SPEC, limit: 10 }],
  ["search_specifications", { source_sha256: SPEC, q: "resilient base", limit: 5 }],
  ["read_spec_section", { source_sha256: SPEC, section_id: "09 65 13", limit: 5 }],
  ["project_facts", { topic: "summary" }],
  ["search_record", { text: "door" }],
  ["get_record", { entity: "room:101" }],
];
const out = [];
for (const [name, args] of calls) {
  const t0 = Date.now(); let r;
  try { r = await tool(name, pid, args); } catch (e) { r = { status: 0, body: String(e) }; }
  const b = r.body || {};
  const ok = r.status === 200 && !b.is_error;
  step(`${ok ? "OK " : "ERR"} ${name} ${JSON.stringify(args).slice(0, 80)} [${r.status}, ${((Date.now() - t0) / 1000).toFixed(1)}s] ${short(b.error || b.json || b.text || b, 500)}`);
  out.push({ name, args, status: r.status, ok, body: b });
}
writeFileSync(process.env.OUT || new URL("./reads_out.json", import.meta.url), JSON.stringify(out, null, 1));
