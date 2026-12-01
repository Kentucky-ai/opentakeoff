// Node tests for lib/docSources.js — the build-up's source chips, the chip's
// click-through focus, the doc-buildup row mapping and the rebuild-as-pencil apply.
// Run: node scripts/test_docsources.mjs   — exits non-zero on any failure.
import { sourceChip, focusForSource, docRowsToBuildup, applyDocPlan, planCounts, scopeCiteSheet, focusForScope, scopeCiteHref, scopeCiteLabel } from "../frontend/src/lib/docSources.js";
import { acceptBuildupRow, pendingBuildupKeys } from "../frontend/src/lib/buildupAccept.js";
import { encodeFocus, decodeFocus } from "../frontend/src/lib/decisionFocus.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const SHEET = "2026-014_Krieg-Devault_PERMIT_SET_-_COMPILED_V2.pdf#20";
const schedRow = {
  key: "bld-1", item: "MOHAWK - WILD DYER: CURIOUS CLUSTER GT353", role: "finish", src: "document",
  source: { kind: "schedule", ref: "A801 · CPT1", sheet_label: "A801", sheet_id: SHEET,
            bbox_norm: [0.44, 0.076, 0.625, 0.089], highlights: [[0.444, 0.08, 0.452, 0.085]], text: "CPT1 · MOHAWK" },
};

console.log("1. sourceChip — one chip per origin");
{
  const c = sourceChip(schedRow);
  ok(c.kind === "schedule" && c.label === "Sched A801" && c.clickable, "schedule row → Sched A801, clickable", JSON.stringify(c));
  const sp = sourceChip({ src: "document", source: { kind: "spec", section: "09 30 00", paragraph: "2.3.B", ref: "09 30 00" } });
  ok(sp.label === "Spec 09 30 00 §2.3.B" && !sp.clickable, "spec paragraph without a region → labelled, not clickable", sp.label);
  ok(sourceChip({ src: "labor" }).label === "Labor · rate table", "labor → rate table");
  ok(sourceChip({ src: "decision", source: { kind: "decision", ref: "CPT1: adhesive" } }).kind === "decision", "placeholder → Decision chip");
  ok(sourceChip({ src: "play", source: { kind: "playbook", ref: "playbook: Mike's LVT" } }).label === "Playbook · Mike's LVT", "play → Playbook · name");
  ok(sourceChip({ src: "manual" }).label === "Typed" && sourceChip({ src: "edited" }).label === "Typed", "manual / edited → Typed");
  ok(sourceChip({ src: "recipe" }).label === "Assembly (legacy)", "old template row is named as such");
  ok(sourceChip({ src: "document", source: { kind: "none", ref: "no schedule row" } }).label === "No document", "no document → says so");
}

console.log("2. focusForSource — the chip opens the canvas at the citation");
{
  const f = focusForSource(schedRow, { tag: "CPT1" });
  ok(f && f.spots.length === 1 && f.spots[0].sheet_id === SHEET, "one spot on the cited sheet");
  ok(f.kind === "Source" && f.title.startsWith("CPT1 · MOHAWK"), "bar says Source + tag + item", f.title);
  ok(JSON.stringify(f.spots[0].hl) === JSON.stringify(schedRow.source.highlights), "the cited cells are the highlights");
  const back = decodeFocus(encodeFocus(f));
  ok(back && back.spots[0].sheet_id === SHEET, "round-trips through the ?focus= URL contract");
  ok(focusForSource({ source: { kind: "spec", ref: "09 30 00" } }) === null, "no region → null (nothing to open)");
}

console.log("3. docRowsToBuildup — keys, provenance and pencil survive");
{
  let n = 0;
  const rows = docRowsToBuildup([
    { key: "bld-a", item: "X", role: "finish", src: "document", source: { kind: "schedule" }, coverage: null },
    { item: "Adhesive — not named in the documents", role: "adhesive", src: "decision", basis: "manual", needs_product: true, need: "adhesive",
      origin: { reviewed: false, op: "patch", method: "documents_v1", patch: { item: "Mapei ECO 399", src: "play" } } },
  ], () => `k${++n}`);
  ok(rows[0].key === "bld-a" && rows[1].key === "k1", "server key kept, missing key minted");
  ok(!("coverage" in rows[0]) && rows[0].waste_pct === 0 && rows[0].spec === "", "nulls dropped, waste 0, spec ''");
  ok(rows[1].origin.patch.item === "Mapei ECO 399" && rows[1].needs_product, "the carried play stays pencil on the placeholder");
}

console.log("4. applyDocPlan — rebuild writes pencil only; Accept makes it real");
{
  const cond = { id: "c1", finish_tag: "CPT1", buildup: [
    { key: "k-fin", item: "Carpet tile field material", role: "finish", src: "recipe" },
    { key: "k-glue", item: "Ultrabond ECO 399", role: "adhesive", src: "recipe", coverage: 1000 },
    { key: "k-prep", item: "Substrate prep / skim", role: "prep", src: "recipe" },
    { key: "k-busy", item: "Agent row", role: "sundry", src: "agent", origin: { reviewed: false, op: "add" } },
  ] };
  const plan = {
    patch: [{ key: "k-fin", fields: { item: "MOHAWK - GT353", src: "document", source: schedRow.source } },
            { key: "k-busy", fields: { item: "never" } }],
    remove: ["k-prep"],
    add: [{ key: "k-new", item: "Laticrete 254", role: "sundry", src: "document" }],
  };
  const out = applyDocPlan(cond, plan, { now: "2026-09-27T00:00:00Z" });
  const by = Object.fromEntries(out.buildup.map((r) => [r.key, r]));
  ok(by["k-fin"].item === "Carpet tile field material" && by["k-fin"].origin.op === "patch", "patch: live fields untouched, proposal in origin");
  ok(by["k-prep"].origin.op === "remove" && by["k-new"].origin.op === "add", "remove marked, add pending");
  ok(by["k-busy"].origin.op === "add" && !by["k-busy"].origin.patch, "a row already pending is left alone");
  ok(by["k-glue"].origin === undefined, "rows not in the plan untouched");
  ok(JSON.stringify(planCounts(plan)) === '{"add":1,"patch":2,"remove":1}', "planCounts");
  ok(pendingBuildupKeys(out).length === 4, "four pencils waiting");
  const acc = acceptBuildupRow([out], "c1", "k-fin", { mintKey: () => "x", now: "t" });
  const fin = acc.conds[0].buildup.find((r) => r.key === "k-fin");
  ok(acc.accepted && fin.item === "MOHAWK - GT353" && fin.src === "document" && fin.source.kind === "schedule",
     "Accept applies the documents' name AND its citation");
  const rem = acceptBuildupRow(acc.conds, "c1", "k-prep", { mintKey: () => "x", now: "t" });
  ok(!rem.conds[0].buildup.some((r) => r.key === "k-prep") && rem.tombstones.length === 1, "Accept on a remove drops + tombstones it");
}

console.log("5. Scope citation — opens the canvas boxed where the tag is defined");
{
  const si = { id: "SI-LVT-1", finish_tag: "LVT-1", source_file: "demo-arch.pdf", source_page: 17 };
  const loc = { sheet_id: "demo-arch.pdf#17", kind: "schedule", bbox_norm: [0.07, 0.14, 0.74, 0.17],
                highlights: [[0.075, 0.147, 0.107, 0.168], [0.53, 0.147, 0.63, 0.168]] };
  ok(scopeCiteSheet(si) === "demo-arch.pdf#17", "cited sheet key file#page");
  ok(scopeCiteSheet({ ...si, source_page: 1 }) === "demo-arch.pdf" && scopeCiteSheet({ ...si, source_page: null }) === "demo-arch.pdf",
     "page 1 / no page = the bare file name");
  ok(scopeCiteSheet({ ...si, source_file: "Div9-set.pdf (p1-8)" }) === "Div9-set.pdf#17", "a page-range suffix is not part of the file");
  ok(scopeCiteSheet({ ...si, source_file: "a.pdf, b.pdf" }) === "" && scopeCiteSheet({ ...si, source_file: "" }) === "",
     "several plansets / none → nothing to open");
  ok(scopeCiteLabel(si) === "Open demo-arch.pdf page 17 at LVT-1", "accessible name", scopeCiteLabel(si));
  const f = focusForScope(si, loc);
  ok(f && f.kind === "Scope" && f.spots.length === 1 && f.spots[0].sheet_id === "demo-arch.pdf#17", "one Scope spot on the located sheet");
  ok(JSON.stringify(f.spots[0].box) === JSON.stringify(loc.bbox_norm) && f.spots[0].hl.length === 2, "the row is the box, its cells the highlights");
  ok(f.title === "LVT-1 · Finish schedule row", "bar names the tag and what was found", f.title);
  const href = scopeCiteHref("p-demo", si, loc);
  const back = decodeFocus(new URL(`http://x${href}`).searchParams.get("focus"));
  ok(href.startsWith("/projects/p-demo/canvas?focus=") && back.kind === "Scope" && back.spots[0].sheet_id === "demo-arch.pdf#17",
     "the Scope kind survives the ?focus= link (a reload keeps the cobalt box)");
  ok(decodeFocus(encodeFocus({ ...f, kind: "Source" })).kind === undefined, "other kinds still reopen from a link as before");
  ok(scopeCiteHref("p-demo", si, { sheet_id: "demo-arch.pdf#17", kind: "sheet" }) === "/projects/p-demo/canvas?sheet=demo-arch.pdf%2317",
     "located page, no box → opens the sheet");
  ok(scopeCiteHref("p-demo", si, null) === "/projects/p-demo/canvas?sheet=demo-arch.pdf%2317", "not located → the cited page");
  ok(scopeCiteHref("p-demo", { ...si, source_file: "" }, null) === "", "no planset → stays plain text");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
