// Company setup sheets — the pure model (frontend/src/lib/setupModel.js): sheet order and ids, the index marks from
// the server view, region presets, the loaded labor rate (the backend's formula), margin ↔ markup, markup checks and
// the saved patch, the checklist links, exclusion suggestions and the trade an imported item belongs to.
import assert from "node:assert/strict";
import {
  SHEETS, SHEET_IDS, nextSheet, prevSheet, sheetIndexItems, indexIdFor, REGIONS, regionPatch, loadedRate, marginToMarkup, markupToMargin,
  markupErrors, markupPatch, marginAsMarkup, pctDiffers, pctLabel, exampleStepLabel, savedMarkupValue, STACK, checklistItems, AI_STEPS, CHECKLIST_LABELS, CHECKLIST_SHEET, exclusionSuggestions, guessTrades, toLines,
  canonicalTrade, savedCondition, splitSaved, setupProgress, savedMarkupBasis, hiddenSheets, sheetShown,
} from "../frontend/src/lib/setupModel.js";

// ten sheets, G-001…G-010, in the spec's order
assert.deepEqual(SHEET_IDS, ["company", "trades", "cost_data", "import", "conditions", "labor", "markups", "proposal", "team", "first_bid"]);
assert.deepEqual(SHEETS.map((s) => s.number), Array.from({ length: 10 }, (_, i) => `G-${String(i + 1).padStart(3, "0")}`));
for (const s of SHEETS) assert.ok(s.title && s.lead && s.label, s.id);
assert.ok(!SHEETS.some((s) => /flooring|carpet|floor/i.test(`${s.title} ${s.lead}`)), "no flooring-only words in setup");
assert.equal(nextSheet("company"), "trades");
assert.equal(nextSheet("cost_data", ["import"]), "conditions");
assert.equal(nextSheet("first_bid"), null);
assert.equal(prevSheet("company"), null);
assert.equal(prevSheet("conditions", ["import"]), "cost_data");

// index marks come from the server; a count rides with "needs"
const view = { hosted_workspace: true, sheets: [{ id: "company", status: "done" }, { id: "cost_data", status: "needs", count: 23 }, { id: "team", status: "none", skipped: true }] };
const idx = sheetIndexItems(view);
assert.equal(idx.length, 9, "one row per counted step: Cost data and Import are one");
assert.deepEqual(idx[0], { id: "company", number: "01", label: "Company", status: "done", count: undefined });
assert.equal(idx[2].status, "needs"); assert.equal(idx[2].count, 23); assert.equal(idx[2].label, "Cost data & import");
assert.deepEqual(idx.map((x) => x.number), ["01", "02", "03", "04", "05", "06", "07", "08", "09"]);
// the Team sheet is a hosted workspace's only (backend hosted_workspace.py): the desktop app's view, or no view yet, has no Team row
// and the flow steps over it; a saved team answer in the view is ignored there, not an error
const local = sheetIndexItems({ ...view, hosted_workspace: false });
assert.equal(local.length, 8); assert.ok(!local.some((x) => x.id === "team"));
assert.deepEqual(local.map((x) => x.number), ["01", "02", "03", "04", "05", "06", "07", "08"]);
assert.ok(!sheetIndexItems(null).some((x) => x.id === "team"));
assert.deepEqual(hiddenSheets(null), ["team"]); assert.deepEqual(hiddenSheets({ hosted_workspace: true }), []);
assert.equal(nextSheet("proposal", hiddenSheets({})), "first_bid"); assert.equal(prevSheet("first_bid", hiddenSheets({})), "proposal");
assert.equal(nextSheet("proposal", hiddenSheets(view)), "team");
assert.equal(sheetShown("team", {}), false); assert.equal(sheetShown("team", view), true); assert.equal(sheetShown("labor", {}), true);
assert.equal(indexIdFor("import"), "cost_data"); assert.equal(indexIdFor("labor"), "labor");
// an import that is done marks the merged row done
assert.equal(sheetIndexItems({ sheets: [{ id: "cost_data", status: "none" }, { id: "import", status: "done" }] })[2].status, "done");
assert.equal(idx[1].status, "none");
assert.equal(sheetIndexItems(null, { hrefFor: (id) => `/setup/${id}` })[2].href, "/setup/cost_data");

// regions set currency, units and the tax words; "other" takes a typed code
assert.deepEqual(regionPatch("us"), { company_region: "us", units_system: "imperial", currency: "USD" });
assert.deepEqual(regionPatch("uk"), { company_region: "uk", units_system: "metric", currency: "GBP" });
assert.deepEqual(regionPatch("other", "chf"), { company_region: "other", units_system: "metric", currency: "CHF" });
assert.deepEqual(regionPatch("other"), { company_region: "other", units_system: "metric" });
assert.deepEqual(regionPatch("mars"), {});
assert.ok(REGIONS.every((r) => r.tax && r.taxNote));

// loaded rate = wage × (1 + burden) × overtime + fringe (backend costbook.loaded_rate)
assert.equal(loadedRate({ base_wage: 34, burden_pct: 32, fringe: 4.5 }), 49.38);
assert.equal(loadedRate({ base_wage: "40", burden_pct: "", fringe: "" }), 40);
assert.equal(loadedRate({ base_wage: 30, burden_pct: 10, overtime_multiplier: 1.5 }), 49.5);
assert.equal(loadedRate({}), 0);

// margin ↔ markup: 30 % margin = 42.86 % markup; 30 % markup = 23.08 % margin
assert.equal(marginToMarkup(30), 42.86);
assert.equal(markupToMargin(30), 23.08);
assert.equal(marginToMarkup(100), Infinity);

// markups: checked, converted when typed as a markup, blanks left alone
const keys = STACK.filter((r) => r.key).map((r) => r.key);
assert.ok(keys.includes("default_profit_pct") && keys.includes("default_tax_rate_pct") && keys.includes("default_round_to"), "profit, tax and rounding live in the one stack");
assert.deepEqual(markupErrors({ default_labor_margin_pct: "30" }), {});
assert.ok(markupErrors({ default_labor_margin_pct: "97" }).default_labor_margin_pct);
assert.deepEqual(markupErrors({ default_labor_margin_pct: "900" }, "markup"), {});        // a 900 % markup is a 90 % margin
assert.ok(markupErrors({ default_overhead_pct: "-1" }).default_overhead_pct);
assert.ok(markupErrors({ default_tax_rate_pct: "101" }).default_tax_rate_pct);
assert.deepEqual(markupErrors({ default_round_to: "500" }), {});
assert.ok(markupErrors({}, "margin", "99").min_margin_pct);
assert.deepEqual(markupPatch({ default_labor_margin_pct: "30", default_material_margin_pct: "", default_profit_pct: "8" }, "markup"),
  { default_labor_margin_pct: 3000 / 130, default_profit_pct: 8, markup_basis: "markup" });
// a markup is saved as the margin it EQUALS, not that margin rounded: 685.00 at a 15 % markup sells for 787.75 to the cent
// (the 13.04 % it once saved sold it for 787.72; trade check, electrical, 2026-11-21)
{
  const m = markupPatch({ default_material_margin_pct: "15" }, "markup").default_material_margin_pct;
  assert.equal(Math.round(685 / (1 - m / 100) * 100) / 100, 787.75);
  assert.equal(Math.round(2451.43 / (1 - m / 100) * 100) / 100, Math.round(2451.43 * 1.15 * 100) / 100);
  assert.equal(marginToMarkup(m), 15, "and it reads back as the 15 % typed");
  assert.equal(pctLabel(m), "13.04", "shown to two decimals where it is only read");
  assert.equal(pctLabel(8), "8"); assert.equal(pctLabel(null), null);
  assert.equal(pctDiffers(13.04, m), false, "a project seeded before the exact save is not 'Overridden' at 13.04 / 13.04");
  assert.equal(pctDiffers(20, m), true); assert.equal(pctDiffers(null, m), false);
  // an estimate stored at 13.04 reads "= 15.00% markup" with a one-click exact 15 %; a margin typed as a margin does not
  const old = marginAsMarkup(13.04);
  assert.equal(old.markup, 15); assert.equal(old.exactFor, 15); assert.equal(old.exact, m);
  assert.equal(marginAsMarkup(m).exactFor, undefined, "already exact");
  assert.equal(marginAsMarkup(30).exactFor, undefined, "30 % margin is 42.86 % markup, not near a round markup");
  assert.equal(marginAsMarkup(30).markup, 42.86);
  assert.equal(marginAsMarkup(9.09).exactFor, 10);
  assert.equal(marginAsMarkup(0), null);
}
// a markup is saved as the exact margin it equals, never the 2-place figure shown (plumbing trade check 2026-11-21:
// 15 % on $4,000 of labor priced $4,599.82 and 20 % on $6,000 of material $7,200.29 from 13.04 % and 16.67 %)
{
  const m = markupPatch({ default_labor_margin_pct: "15", default_material_margin_pct: "20" }, "markup");
  const sell = (cost, pct) => Math.round(cost / (1 - pct / 100) * 100) / 100;
  assert.equal(sell(4000, m.default_labor_margin_pct), 4600);
  assert.equal(sell(6000, m.default_material_margin_pct), 7200);
  assert.equal(sell(1000000, m.default_material_margin_pct), 1200000);
}
// a typed markup is saved as its exact margin: 15 % on $6,000 of material sells for $6,900.00 to the cent (concrete trade
// check 2026-11-21: the 2-decimal 13.04 % sold it for $6,899.72)
const m15 = markupPatch({ default_material_margin_pct: "15" }, "markup").default_material_margin_pct;
assert.equal(Math.round(6000 / (1 - m15 / 100) * 100) / 100, 6900);
assert.equal(markupToMargin(15), 13.04);   // shown rounded
// ... and the sheet reopens it as the 15 % markup it was typed as, not as 13.043478260869565
// (saved before markup_basis was stored: read from the exact margin)
assert.equal(savedMarkupBasis({ default_labor_margin_pct: 20, default_material_margin_pct: m15 }), "markup");
assert.equal(savedMarkupValue("default_labor_margin_pct", 20, "markup"), "25");
assert.equal(savedMarkupValue("default_material_margin_pct", m15, "markup"), "15");
assert.equal(savedMarkupBasis({ default_labor_margin_pct: 30, default_material_margin_pct: 13.04 }), "margin");
// a 20 % markup is saved precisely enough that 6,000 of cost sells for 7,200.00, not 7,200.29 (16.67 % margin)
{ const m = markupPatch({ default_material_margin_pct: "20" }, "markup").default_material_margin_pct;
  assert.equal(Math.round(6000 / (1 - m / 100) * 100) / 100, 7200);
  assert.equal(marginToMarkup(m), 20); }
assert.deepEqual(markupPatch({ default_labor_margin_pct: "30" }, "margin"), { default_labor_margin_pct: 30, markup_basis: "margin" });
// a markup typed is saved as its exact margin: 20 % markup on $4,000 of cost bids $4,800.00, not $4,800.19 (roofing)
{ const m = markupPatch({ default_labor_margin_pct: "20" }, "markup").default_labor_margin_pct;
  assert.equal(Math.round(4000 / (1 - m / 100) * 100) / 100, 4800); }
// doors: 15 % markup on $4,000.00 of labor sells for $4,600.00, and the sheet reopens showing the 15 % typed (its
// savedBasis was a copy of the one API: savedMarkupBasis + savedMarkupValue)
{ const m = markupPatch({ default_labor_margin_pct: "15" }, "markup").default_labor_margin_pct;
  assert.equal(Math.round(100 * 4000 / (1 - m / 100)) / 100, 4600);
  const saved = { default_labor_margin_pct: String(m), default_material_margin_pct: String(1000 / 110), default_profit_pct: "5" };
  assert.equal(savedMarkupBasis(saved), "markup");
  assert.deepEqual(["default_labor_margin_pct", "default_material_margin_pct", "default_profit_pct"].map((k) => savedMarkupValue(k, saved[k], "markup")),
    ["15", "10", "5"]);
  assert.equal(savedMarkupBasis({ default_labor_margin_pct: "30", default_material_margin_pct: "25" }), "margin"); }
// the sheet reopens in the basis the markups were typed in: a 20 % markup reads 20 % markup, not "16.67 % margin"
assert.equal(savedMarkupBasis({ markup_basis: "markup" }), "markup");
assert.equal(savedMarkupBasis({}), "margin");
assert.equal(savedMarkupValue("default_material_margin_pct", "16.666667", "markup"), "20");
assert.equal(savedMarkupValue("default_material_margin_pct", "16.666667", "margin"), "16.666667");
assert.equal(savedMarkupValue("default_profit_pct", "5", "markup"), "5");          // profit is not a margin row
assert.equal(savedMarkupValue("default_labor_margin_pct", "", "markup"), "");

// checklist: server items, done ones keep no detail, sample prices go to Library once setup is finished
const cl = checklistItems({ checklist: [
  { id: "company", label: "Company and region", done: true, detail: "x", sheet: "company" },
  { id: "samples", label: "Replace 23 sample prices", done: false, count: 23, detail: "y", sheet: "cost_data" }] });
assert.deepEqual(cl[0], { id: "company", label: "Company and region", done: true, count: undefined, detail: undefined, href: "/setup/company" });
assert.equal(cl[1].href, "/library?tab=cost_items"); assert.equal(cl[1].count, 23);
assert.equal(checklistItems({ checklist: [{ id: "samples", sheet: "cost_data" }] }, { firstRun: true })[0].href, "/setup/cost_data");
assert.deepEqual(Object.keys(CHECKLIST_LABELS).filter((k) => !AI_STEPS.includes(k)).sort(), Object.keys(CHECKLIST_SHEET).sort());
// the AI steps link where they are done (server link), "Add a card" says its action; a done one carries no action
const ai = checklistItems({ checklist: [
  { id: "ai_signin", sheet: "", link: "/marketplace", done: true }, { id: "ai_card", sheet: "", link: "/marketplace", action: "add_card" },
  { id: "ai_index", sheet: "", link: "/projects/p1" }, { id: "ai_models", sheet: "", link: "/projects/p1/canvas" }] });
assert.deepEqual(ai.map((x) => x.href), ["/marketplace", "/marketplace", "/projects/p1", "/projects/p1/canvas"]);
assert.deepEqual(ai.map((x) => x.action), [undefined, "add_card", undefined, undefined]);
for (const sheet of Object.values(CHECKLIST_SHEET)) assert.ok(SHEET_IDS.includes(sheet), sheet);

// exclusions offered for the company's own trades, never one already listed
const ex = exclusionSuggestions(["paint"], ["Exterior painting unless listed"]);
assert.ok(ex.some((x) => x.trade === "paint") && !ex.some((x) => x.text === "Exterior painting unless listed"));
assert.ok(!exclusionSuggestions(["electrical"]).some((x) => x.trade === "flooring"), "no other trade's language");

// the trade an imported item belongs to
const catalog = [{ id: "paint", label: "Paint", aliases: ["painting", "coatings"] }, { id: "drywall", label: "Drywall & framing", aliases: ["gypsum board", "metal studs"] },
  { id: "flooring", label: "Flooring", aliases: ["carpet"] }];
const rows = [
  { item_id: "a", tag: "PT-1", name: "Wall paint eggshell" }, { item_id: "b", tag: "PT-3", name: "Door and frame enamel" },
  { item_id: "c", tag: "GWB-1", name: "Gypsum board 5/8" }, { item_id: "d", tag: "X-1", name: "Carpet tile" },
  { item_id: "e", tag: "PNT-1", name: "Anything" }, { item_id: "f", tag: "Q", name: "Q", trade: "roofing" }];
const g = guessTrades(rows, { company: ["paint", "drywall"], catalog, kitCodes: { PNT: "paint" } });
assert.deepEqual(g.a, { trade: "paint", how: "name" });
assert.deepEqual(g.b, { trade: "paint", how: "prefix" });       // goes with PT-1
assert.deepEqual(g.c, { trade: "drywall", how: "name" });
assert.deepEqual(g.d, { trade: "", how: "" });                   // carpet is not one of this company's trades
assert.deepEqual(g.e, { trade: "paint", how: "sample" });
assert.deepEqual(g.f, { trade: "roofing", how: "code" });
assert.equal(guessTrades([{ item_id: "z", tag: "Z", name: "z" }], { company: ["paint"], catalog }).z.trade, "paint");

// e2e P1-4: a roofing + electrical company's E- and R- coded list files every item under its trade, not "Trade not known"
const re = [{ id: "roofing", label: "Roofing", aliases: ["roof"] }, { id: "electrical", label: "Electrical", aliases: ["power", "lighting"] }];
const list = [
  { item_id: "e1", tag: "E-100", name: "Fictional duplex receptacle 20A" }, { item_id: "e2", tag: "E-110", name: "GFCI receptacle" },
  { item_id: "e3", tag: "E-200", name: "EMT conduit 3/4 in" }, { item_id: "e4", tag: "E-210", name: "THHN #12 copper" },
  { item_id: "e5", tag: "E-300", name: "2x4 LED troffer" }, { item_id: "e6", tag: "E-400", name: "Panel breaker 20A 1P" },
  { item_id: "e7", tag: "E-900", name: "Fictional misc item" },                       // no words: the E prefix says it
  { item_id: "r1", tag: "R-100", name: "TPO membrane 60 mil" }, { item_id: "r2", tag: "R-110", name: "Drip edge" },
  { item_id: "r3", tag: "R-120", name: "Synthetic underlayment" }, { item_id: "r4", tag: "R-130", name: "Roof drain" },
  { item_id: "r5", tag: "R-140", name: "Shingle starter strip" }, { item_id: "r6", tag: "R-150", name: "Step flashing" },
  { item_id: "c1", tag: "X-1", name: "Thing", cost_code: "26 27 26" },              // a cost code's division names its trade
  { item_id: "c2", tag: "X-2", name: "Thing", cost_code: "07 54 00" },
];
const gr = guessTrades(list, { company: ["roofing", "electrical"], catalog: re });
for (const id of ["e1", "e2", "e3", "e4", "e5", "e6", "e7", "c1"]) assert.equal(gr[id].trade, "electrical", id);
for (const id of ["r1", "r2", "r3", "r4", "r5", "r6", "c2"]) assert.equal(gr[id].trade, "roofing", id);
assert.equal(gr.e7.how, "prefix"); assert.equal(gr.e1.how, "name"); assert.equal(gr.c1.how, "code");
// a prefix or a word never files an item under a trade the company did not pick
assert.equal(guessTrades([{ item_id: "p", tag: "P-1", name: "Lavatory" }], { company: ["roofing", "electrical"], catalog: re }).p.trade, "");

// drywall trade check 2026-11-21: one supplier's prefix (SBS-) over board, studs and ceiling tile filed the studs, joint
// compound and corner bead under Acoustical ceiling (its first match, ACT22, sorted first)
const sbs = [
  { item_id: "t", tag: "SBS-ACT22", name: "2x2 mineral fiber ceiling tile" }, { item_id: "g", tag: "SBS-GWB58X", name: "5/8\" Type X gypsum board" },
  { item_id: "s", tag: "SBS-STD358", name: "3-5/8\" 20 ga steel stud" }, { item_id: "j", tag: "SBS-JCT", name: "Joint compound and tape" },
  { item_id: "b", tag: "SBS-CB", name: "Metal corner bead" }, { item_id: "w", tag: "SBS-WA", name: "Ceiling wall angle" },
  { item_id: "x", tag: "SBS-MISC", name: "Fictional misc item" }];
const gs = guessTrades(sbs, { company: ["drywall", "acoustical ceiling"], catalog: [...catalog, { id: "acoustical ceiling", label: "Acoustical ceiling" }] });
for (const id of ["g", "s", "j", "b"]) assert.equal(gs[id].trade, "drywall", id);
for (const id of ["t", "w"]) assert.equal(gs[id].trade, "acoustical ceiling", id);
assert.equal(gs.x.trade, "");   // a prefix that spans two trades says neither

// F4: ONE group per trade — an item whose cost code names "Roofing" (a label, any case, or an alias) and one matched by
// its name land under the same catalog id, so G-005 never shows two "Roofing" groups
const reAlias = [{ id: "roofing", label: "Roofing", aliases: ["roof", "roofing & sheet metal"] }, ...re.slice(1)];
assert.equal(canonicalTrade("Roofing", reAlias), "roofing");
assert.equal(canonicalTrade(" ROOFING & Sheet Metal ", reAlias), "roofing");
assert.equal(canonicalTrade("Glazing", reAlias), "glazing");          // not in the catalog: itself, lower-cased
assert.equal(canonicalTrade("", reAlias), "");
const one = guessTrades([
  { item_id: "s", tag: "R-100", name: "TPO membrane 60 mil", trade: "Roofing", existing_id: "c1" },
  { item_id: "n", tag: "R-110", name: "Drip edge" }, { item_id: "q", tag: "R-120", name: "Synthetic underlayment", trade: "roofing & sheet metal" },
], { company: ["roofing", "electrical"], catalog: reAlias });
assert.deepEqual(new Set(Object.values(one).map((g) => g.trade)), new Set(["roofing"]));

// F4: nothing from a trade the company did not pick — a sample kit's prefix or a cost code's division only names one of
// the company's trades; a cost code's library id is not a CSI code (its digits named random divisions)
const kits = { F: "flooring", CPT: "flooring", E: "electrical" };
const leak = guessTrades([
  { item_id: "f", tag: "F-100", name: "Fictional aluminum fascia" },              // a roofer's fascia, not the flooring kit
  { item_id: "c", tag: "CPT-1", name: "Thing" },
  { item_id: "d", tag: "X-9", name: "Thing", cost_code: "09 65 13" },              // a flooring division
  { item_id: "h", tag: "X-8", name: "Thing", cost_code: "0965ab13c0de" },          // an id, not a code
  { item_id: "e", tag: "E-1", name: "Thing" },
], { company: ["roofing", "electrical"], catalog: re, kitCodes: kits });
for (const id of ["f", "c", "d", "h"]) assert.notEqual(leak[id].trade, "flooring", id);
assert.equal(leak.e.trade, "electrical"); assert.equal(leak.e.how, "sample");
assert.equal(leak.f.trade, "", "F-100 fascia: no company trade in its words or prefix — the sheet asks");
// with no company trades chosen yet, a kit still names its trade (the first-run sample path)
assert.equal(guessTrades([{ item_id: "k", tag: "CPT-1", name: "x" }], { company: [], catalog: re, kitCodes: kits }).k.trade, "flooring");

// F4: an item already in the company's conditions reads Saved in its own trade's group, however it was matched
const conds = [{ id: "cA", trade: "roofing", tag: "R-110" }, { id: "cB", trade: "electrical", tag: "e 100" }];
assert.equal(savedCondition({ tag: "R-110" }, "roofing", conds), "cA");
assert.equal(savedCondition({ tag: "r110" }, "Roofing", conds), "cA");                 // the tag's identity, any case
assert.equal(savedCondition({ tag: "E-100" }, "electrical", conds), "cB");
assert.equal(savedCondition({ tag: "R-110" }, "electrical", conds), "");              // filed under another trade: new there
assert.equal(savedCondition({ tag: "R-100", trade: "roofing", existing_id: "c9" }, "roofing", []), "c9");
assert.equal(savedCondition({ tag: "R-100", trade: "roofing", existing_id: "c9" }, "electrical", []), "");
assert.equal(savedCondition({ tag: "R-100" }, "", conds), "");
const split = splitSaved([{ tag: "R-100" }, { tag: "R-110" }, { tag: "R-120" }], (x) => savedCondition(x, "roofing", conds));
assert.deepEqual(split.fresh.map((x) => x.tag), ["R-100", "R-120"]);
assert.deepEqual(split.saved.map((x) => x.tag), ["R-110"]);

assert.deepEqual(toLines(" a \n\n b"), ["a", "b"]);
// the one setup count says steps, and which sheets share one (e2e: "3 of 9" beside four filled marks on ten sheets)
assert.equal(setupProgress(null), null);
assert.deepEqual(setupProgress({ progress: { done: 3, total: 9 }, checklist: [] }),
  { text: "3 of 9 steps done", note: "Cost data and Import are one step" });
assert.match(setupProgress({ progress: { done: 2, total: 10 }, checklist: [{ id: "samples" }] }).note, /sample prices is another/);
console.log("setup model ok");
// the project settings page shows a markup company's margins as markups too
{ const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../frontend/src/pages/project/SettingsStage.jsx', import.meta.url), 'utf8');
  assert.ok(/company\.markup_basis === "markup"/.test(src) && /% markup\)/.test(src), 'project settings name the markup');
  const sheet = readFileSync(new URL('../frontend/src/pages/Setup/MarkupsSheet.jsx', import.meta.url), 'utf8');
  assert.ok(/basis = savedMarkupBasis\(s\)/.test(sheet), 'the Markups sheet reopens in the saved basis'); }
// the live example names the markup the estimator typed, and leaves other steps alone
assert.equal(exampleStepLabel({ id: "material_margin", name: "Material margin", rate_pct: 16.666667 }, "markup"), "Material markup 20 %");
assert.equal(exampleStepLabel({ id: "labor_margin", name: "Labor margin", rate_pct: 20 }, "markup"), "Labor markup 25 %");
assert.equal(exampleStepLabel({ id: "material_margin", name: "Material margin", rate_pct: 16.666667 }, "margin"), "Material margin 16.67 %");
assert.equal(exampleStepLabel({ id: "profit", name: "Profit", rate_pct: 5 }, "markup"), "Profit 5 %");
console.log("markup basis ok");
