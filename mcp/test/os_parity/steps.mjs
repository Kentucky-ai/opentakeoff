// The OS-parity script: one call (or more) per MCP tool OpenTakeoff's open-source server (Kentucky-ai/opentakeoff,
// mcp/) offers, with the OPEN-SOURCE server's own argument shapes — sheet keys, image px at render scale 2, finish tags —
// on the open-source demo plans (demo/sample-plan.pdf: four rooms, 1/4" = 1'-0"; demo/sample-finish-plan.pdf: a floor
// finish plan and its room-finish schedule). Run against this app's server (os_parity.e2e.test.mjs, a free account)
// and against the open-source server (scripts/os_parity.mjs) to compare. `pick` keeps the facts the two answers are
// compared on; `save` remembers ids for later steps.
import { join } from "node:path";

// rooms of demo/sample-plan.pdf in image px (2 px per PDF point, y down): its walls at x 120/610/1100 pt, y 110/400/690 pt
export const ROOMS = {
  "OFFICE 101": [[240, 784], [1220, 784], [1220, 1364], [240, 1364]],
  "OFFICE 102": [[1220, 784], [2200, 784], [2200, 1364], [1220, 1364]],
  "BREAK 103": [[240, 204], [1220, 204], [1220, 784], [240, 784]],
  "CORRIDOR 104": [[1220, 204], [2200, 204], [2200, 784], [1220, 784]],
};
export const PLAN = "sample-plan.pdf";
export const FINISH = "sample-finish-plan.pdf";
export const SCHEDULE = "sample-finish-plan.pdf#2";

const r2 = (n) => (typeof n === "number" ? Math.round(n * 100) / 100 : n);
const first = (v) => (Array.isArray(v) ? v[0] : v);
const idOf = (d, ...keys) => { for (const k of keys) { const v = k.split(".").reduce((o, p) => (o == null ? o : o[p]), d); if (v != null) return first(v); } return null; };

/** steps(plans, out): plans = { plan, finish } absolute paths; out = a scratch folder for exports. */
export function steps({ plan, finish }, out) {
  return [
    { tool: "load_plan", args: { path: plan }, save: (d, c) => { c.project = d.project_id; }, pick: (d) => ({ page_count: d.page_count, sheet: d.sheets?.[0]?.sheet, sheet_number: d.sheets?.[0]?.sheet_number }) },
    { tool: "load_plan", args: { path: finish, merge: true }, pick: (d) => ({ page_count: d.page_count, sheets: (d.sheets || []).map((s) => s.sheet) }) },
    { tool: "sheet_info", args: { sheet: PLAN }, pick: (d) => ({ width_px: d.width_px, height_px: d.height_px, detected_scale: d.detected_scale, scale_set: d.scale_set }) },
    { tool: "set_scale", args: { sheet: PLAN, use_detected: true }, pick: (d) => ({ upp: r2(d.upp), label: d.label }) },
    { tool: "set_scale", args: { sheet: FINISH, label: "1/8\" = 1'-0\"" }, pick: (d) => ({ upp: r2(d.upp), label: d.label }) },
    { tool: "set_scale", args: { sheet: SCHEDULE, upp: 0.05555555555555555 }, pick: (d) => ({ upp: r2(d.upp) }) },
    { tool: "sheet_graph", args: {}, pick: (d) => ({ tables: d.tables ?? d.summary?.tables }) },
    { tool: "find_schedule", args: { kind: "room finish" }, pick: (d) => ({ found: (d.matches || d.schedules || []).length > 0 }) },
    { tool: "resolve_tag", args: { tag: "B102" }, pick: (d) => ({ status: d.status }) },
    { tool: "read_sheet_text", args: { sheet: PLAN }, pick: (d) => ({ has_office: JSON.stringify(d).includes("OFFICE 101") }) },
    { tool: "find_text", args: { sheet: PLAN, q: "OFFICE" }, pick: (d) => ({ hits: (d.hits || d.matches || []).length }) },
    { tool: "sheet_context", args: { sheet: PLAN }, pick: (d) => ({ has_text: JSON.stringify(d).includes("OFFICE") }) },
    { tool: "get_sheet_vectors", args: { sheet: PLAN, region: { x0: 200, y0: 700, x1: 1300, y1: 1400 }, limit: 50 }, pick: (d) => ({ some: (d.points || d.segments || d.runs || []).length > 0 }) },
    { tool: "view_sheet", args: { sheet: PLAN, region: { x0: 200, y0: 700, x1: 1300, y1: 1400 }, overlay: true }, image: true },
    { tool: "propose_takeoff", args: { label: "Level 1 rooms", rationale: "Rooms per the plan" }, save: (d, c) => { c.proposal = idOf(d, "proposal_id"); }, pick: (d) => ({ has_id: !!d.proposal_id }) },
    { tool: "measure_polygon", args: { sheet: PLAN, verts: ROOMS["OFFICE 101"], condition: "CPT-1" }, save: (d, c) => { c.office101 = idOf(d, "shape_id", "id", "shape_ids"); }, pick: (d) => ({ area_sf: r2(d.area_sf), perimeter_lf: r2(d.perimeter_lf) }) },
    { tool: "measure_polygon", args: { sheet: PLAN, verts: ROOMS["OFFICE 102"], condition: "VCT-1" }, save: (d, c) => { c.office102 = idOf(d, "shape_id", "id", "shape_ids"); }, pick: (d) => ({ area_sf: r2(d.area_sf) }) },
    { tool: "measure_polygon", args: { sheet: PLAN, verts: ROOMS["BREAK 103"] }, pick: (d) => ({ area_sf: r2(d.area_sf) }) },
    { tool: "measure_line", args: { sheet: PLAN, pts: [[240, 784], [1220, 784]], condition: "WB-1" }, save: (d, c) => { c.line = idOf(d, "shape_id", "id", "shape_ids"); }, pick: (d) => ({ length_lf: r2(d.length_lf) }) },
    { tool: "measure_surface", args: { sheet: PLAN, pts: [[1220, 204], [2200, 204]], condition: "PT-1", height_ft: 9 }, pick: (d) => ({ length_lf: r2(d.length_lf), wall_sf: r2(d.wall_sf ?? d.area_sf) }) },
    { tool: "place_count", args: { sheet: PLAN, points: [[700, 1000], [1700, 1000]], condition: "FD-1" }, save: (d, c) => { c.count = idOf(d, "shape_ids", "shape_id"); }, pick: (d) => ({ ea_total: d.ea_total }) },
    { tool: "list_shapes", args: {}, pick: (d) => ({ shapes: (d.shapes || []).length }) },
    { tool: "takeoff_summary", args: {}, pick: (d) => ({ conditions: (d.conditions || []).length }) },
    { tool: "edit_shape", // OFFICE 102 reshaped 220 px wider to the west, so it overlaps OFFICE 101: the two-conditions-one-floor pair scope_duplicates lists and
    // scope_merge resolves (the One-Click rings this pair used to come from are off the agent surface)
    args: (c) => ({ shape_id: c.office102, verts: [[1000, 784], [2200, 784], [2200, 1364], [1000, 1364]] }), save: (d, c) => { c.office102 = idOf(d, "shape_id", "id", "shape_ids") || c.office102; }, pick: () => ({}) },
    { tool: "cut_out", args: (c) => ({ parent_shape_id: c.office101, verts: [[400, 900], [600, 900], [600, 1100], [400, 1100]] }), save: (d, c) => { c.office101 = idOf(d, "shape_id", "id", "parent_shape_id") || c.office101; }, pick: () => ({}) },
    { tool: "derive_base", args: { source_condition: "CPT-1", condition: "RB-1" }, pick: () => ({}) },
    { tool: "derive_transitions", args: { condition_a: "CPT-1", condition_b: "VCT-1", condition: "TR-1" }, pick: () => ({}) },
    { tool: "one_click", args: { sheet: PLAN, x: 600, y: 464, condition: "CPT-2" }, pick: (d) => ({ area_sf: r2(d.area_sf) }) },
    { tool: "detect_rooms", args: { sheet: PLAN, condition: "CPT-3" }, pick: () => ({}) },
    { tool: "scope_duplicates", args: {}, save: (d, c) => { const p = (d.collisions || [])[0]; if (p) c.dupe = [p.a?.shape_id, p.b?.shape_id]; }, pick: (d) => ({ collisions: (d.collisions || []).length }) },
    { tool: "scope_merge", args: (c) => (c.dupe ? { shape_a: c.dupe[0], shape_b: c.dupe[1], winner: c.dupe[0] } : { shape_a: c.office101, shape_b: c.office102, winner: c.office101 }), pick: () => ({}) },
    { tool: "symbol_sweep", args: { sheet: PLAN, seed_rect: [[230, 774], [250, 794]] }, pick: () => ({}) },
    { tool: "count_marks", args: { marks: ["S1"] }, pick: () => ({}) },
    { tool: "sweep_schedule_row", args: { tag: "RB-1" }, pick: () => ({}) },
    { tool: "edit_condition", args: { condition: "CPT-1", waste_pct: 10 }, pick: () => ({}) },
    { tool: "edit_materials", args: { condition: "CPT-1", add: [{ name: "Adhesive", per: 250, unit: "gal" }] }, pick: () => ({}) },
    { tool: "propose_condition_edit", args: { condition: "CPT-1", waste_pct: 12, rationale: "Pattern carpet" }, save: (d, c) => { c.cedit = idOf(d, "proposal_id"); }, pick: (d) => ({ has_id: !!d.proposal_id }) },
    { tool: "withdraw_condition_edit", args: (c) => ({ proposal_id: c.cedit }), pick: (d) => ({ withdrawn: d.withdrawn }) },
    { tool: "duplicate_condition", args: { condition: "CPT-1", label: "2nd Floor" }, pick: () => ({}) },
    { tool: "split_condition", args: { condition: "VCT-1" }, pick: () => ({}) },
    { tool: "annotate", args: { sheet: PLAN, type: "text", text: "Verify base at doors", at: [700, 1000] }, save: (d, c) => { c.note = idOf(d, "annotation_id", "id", "markup_id"); }, pick: (d) => ({ has_id: !!(d.annotation_id || d.id || d.markup_id) }) },
    { tool: "list_annotations", args: {}, pick: (d) => ({ some: (d.annotations || d.markups || []).length > 0 }) },
    { tool: "edit_annotation", args: (c) => ({ annotation_id: c.note, text: "Verify base at both doors" }), pick: () => ({}) },
    { tool: "link_annotation", args: (c) => ({ annotation_id: c.note, condition: "CPT-1" }), pick: () => ({}) },
    { tool: "mark_verdict", args: { sheet: PLAN, at: [800, 1100], text: "Checked against the plan" }, save: (d, c) => { c.verdict = idOf(d, "verdict_id", "id", "approval_id"); }, pick: () => ({}) },
    { tool: "delete_verdict", args: (c) => ({ verdict_id: c.verdict }), pick: () => ({}) },
    { tool: "create_rfi", args: { title: "Base at corridor", question: "Is rubber base required in Corridor 104?", sheet: PLAN }, save: (d, c) => { c.rfi = idOf(d, "rfi_id", "id", "rfi.id"); }, pick: (d) => ({ has_id: !!(d.rfi_id || d.id) }) },
    { tool: "list_rfis", args: {}, pick: (d) => ({ some: (d.rfis || []).length > 0 }) },
    { tool: "resolve_rfi", args: (c) => ({ rfi_id: c.rfi, answer: "Yes, 4 in rubber base." }), pick: () => ({}) },
    { tool: "delete_rfi", args: (c) => ({ rfi_id: c.rfi }), pick: () => ({}) },
    { tool: "set_pricing", args: { condition: "CPT-1", material: 3.5, labor: 1.25 }, pick: () => ({}) },
    { tool: "set_estimate_settings", args: { tax_pct: 7, overhead_pct: 10, profit_pct: 8 }, pick: () => ({}) },
    { tool: "estimate_summary", args: {}, pick: () => ({}) },
    { tool: "apply_rules", args: {}, pick: () => ({}) },
    { tool: "compare_sheets", args: { sheet_a: FINISH, sheet_b: SCHEDULE }, pick: () => ({}) },
    { tool: "stitch_sheets", args: { sheets: [FINISH, SCHEDULE] }, save: (d, c) => { c.stitch = idOf(d, "stitch", "key", "stitch_id", "id"); }, pick: () => ({}) },
    { tool: "align_stitch", args: (c) => ({ stitch: c.stitch }), pick: () => ({}) },
    { tool: "list_stitches", args: {}, pick: (d) => ({ some: (d.stitches || []).length > 0 }) },
    { tool: "open_suite", args: { suite: "roofing" }, pick: () => ({}) },
    { tool: "ceiling_takeoff", args: { condition: "CPT-2", module: "2x2" }, pick: () => ({}) },
    { tool: "roof_takeoff", args: { pitch: "6/12", field: "CPT-2", eave: "WB-1" }, pick: () => ({}) },
    { tool: "siding_takeoff", args: { walls: "PT-1" }, pick: () => ({}) },
    { tool: "soffit_takeoff", args: { eave: "WB-1", overhang_in: 12 }, pick: () => ({}) },
    { tool: "glazing_takeoff", args: { condition: "CPT-2" }, pick: () => ({}) },
    { tool: "plumbing_rollup", args: { fixtures: [{ condition: "FD-1" }] }, pick: () => ({}) },
    { tool: "electrical_rollup", args: { devices: ["FD-1"] }, pick: () => ({}) },
    { tool: "delete_shape", args: (c) => ({ shape_id: c.count }), pick: () => ({}) },
    { tool: "revise_proposal", args: (c) => ({ proposal_id: c.proposal, shapes: [{ sheet: PLAN, condition: "CPT-1", role: "floor_area", verts: ROOMS["OFFICE 101"] }] }), pick: () => ({}) },
    { tool: "withdraw_proposal", args: (c) => ({ proposal_id: c.proposal }), pick: () => ({}) },
    { tool: "undo_last", args: {}, pick: () => ({}) },
    // the person's half (this app only: the open-source server has no review gate): they keep the agent's pencil work
    { person: "keep_all" },
    { tool: "export_takeoff", args: { path: join(out, "takeoff.json") }, pick: () => ({}) },
    { tool: "export_report", args: { path: join(out, "report.json") }, pick: () => ({}) },
    { tool: "export_estimate", args: { path: join(out, "estimate.xlsx") }, pick: () => ({}) },
    { tool: "export_proposal", args: { path: join(out, "proposal.pdf") }, pick: () => ({}) },
    { tool: "export_marked_pdf", args: { path: join(out, "marked.pdf") }, pick: () => ({}) },
    { tool: "export_dxf", args: { path: join(out, "plan.dxf"), sheet: PLAN }, pick: () => ({}) },
    { tool: "import_takeoff", args: { path: join(out, "takeoff.json") }, pick: () => ({}) },
    { tool: "rotate_page", args: { sheet: PLAN, angle: 90, output_path: join(out, "rotated.pdf") }, pick: () => ({}) },
    { tool: "reorder_pages", args: { file: FINISH, order: [2, 1], output_path: join(out, "reordered.pdf") }, pick: () => ({}) },
    { tool: "extract_pages", args: { file: FINISH, pages: [2], output_path: join(out, "extracted.pdf") }, pick: () => ({}) },
    { tool: "merge_documents", args: { files: [plan, finish], output_path: join(out, "merged.pdf") }, pick: () => ({}) },
    { tool: "assistant_open", args: {}, pick: () => ({}) },
    { tool: "assistant_say", args: { text: "Takeoff ready for review." }, pick: () => ({}) },
    { tool: "assistant_listen", args: { wait_s: 1 }, pick: () => ({}) },
  ];
}
