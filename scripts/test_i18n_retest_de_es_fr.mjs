// Retest I4 (2026-12-16), German, Spanish and French: words still English or wrong.
//   • "Add-ons" (the estimate's group), "1 of 52 Listen über 14 sheets" (the Schedules summary), "Verschnitt: company" (the
//     waste source), "Assistant" in the top bar, "Local estimator", the proposal template names, the Send tab's gate
//     words, "Before first save to estimate" (a snapshot the server banks);
//   • German plurals "4 Form auf diesem Blatt", "3 Linien braucht Sie" (a word glued after the number): whole sentences
//     now, one key for one and one for many;
//   • the German Projects search placeholder cut off; du in three German strings where the app says Sie.
// Run: node scripts/test_i18n_retest_de_es_fr.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const loc = (l) => JSON.parse(readFileSync(new URL(`../frontend/src/locales/${l}.json`, import.meta.url), "utf8"));
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "latin1");
const i18n = (await import("../frontend/src/i18n/index.js")).default;
for (const l of ["de", "es", "fr"]) i18n.addResourceBundle(l, "translation", loc(l), true, true);
const { tx } = await import("../frontend/src/i18n/index.js");
const { templateName, bankedName } = await import("../frontend/src/lib/builtinNames.js");
const { wasteSourceOf } = await import("../frontend/src/lib/waste.js");
const { decide, docLabel } = await import("../frontend/src/lib/clientReadiness.js");
const { gateLabel, checkAction } = await import("../frontend/src/lib/projectWorkspace.js");
const { isLocalStandIn } = await import("../frontend/src/lib/sidebarIdentity.js");

const waste = (src) => ({ flooring_type: "lvt", buildup: [{ role: "finish", waste_pct: 0.1, waste_src: src }] });
const english = /\b(company|mine|sheets?|schedules?|Add-ons|Local estimator|Standard proposal|Before first save|open items? blocks?|Download|Send anyway)\b/;
for (const l of ["de", "es", "fr"]) {
  await i18n.changeLanguage(l);
  const say = [
    tx("Add-ons"), tx("Assistant"), tx("Local estimator"),
    tx("<0><1/> of <2/> schedules</0>"), tx("across {{n}} sheets", { n: 14 }), tx("across 1 sheet"), tx("· {{n}} rows", { n: 3 }),
    wasteSourceOf(waste("company")).label, wasteSourceOf(waste("estimator")).label,
    templateName({ builtin: true, name: "Standard proposal" }), templateName({ builtin: true, name: "Letterhead proposal" }),
    bankedName("Before first save to estimate — 2026-12-16"),
    decide({ blockers: [{ key: "x" }], warnings: [] }, { document: "send" }).headline, decide({ blockers: [{ key: "x" }] }, { document: "send" }).primaryLabel,
    decide({ blockers: [], warnings: [] }, { document: "proposal" }).primaryLabel, docLabel("accounting"),
    gateLabel({ key: "addenda_unacknowledged", label: "Addenda not acknowledged" }), checkAction({ id: "gate:other", label: "Something" }).split(":")[0],
  ];
  for (const s of say) { assert.ok(s, `${l}: every word is there`); assert.doesNotMatch(s, english, `${l}: "${s}" is still English`); }
  if (l !== "fr") assert.notEqual(tx("Assistant"), "Assistant", `${l}: the top bar's Assistant (French says Assistant)`);
  assert.ok(bankedName("Before first save to estimate — 2026-12-16").endsWith(" — 2026-12-16"), "the date stays for the list to say as a day");
}

// German: whole sentences, the number inside them, the verb agreeing
await i18n.changeLanguage("de");
assert.equal(tx("{{n}} shapes on this sheet", { n: 4 }), "4 Formen auf diesem Blatt");
assert.equal(tx("1 shape on this sheet"), "1 Form auf diesem Blatt");
assert.equal(tx("{{n}} lines need you", { n: 3 }), "3 Positionen brauchen Sie");
assert.equal(tx("1 line needs you"), "1 Position braucht Sie");
assert.equal(tx("<0><1/> of <2/> schedules</0>"), "<0><1/> von <2/> Listen</0>");
assert.equal(tx("across {{n}} sheets", { n: 14 }), "auf 14 Blättern");
assert.equal(tx("Add-ons"), "Zusatzposten");
assert.equal(wasteSourceOf(waste("company")).label, "Firma");
assert.ok(tx("Search projects, GCs…").length <= tx("Search…").length + 16, `the Projects search placeholder fits: ${tx("Search projects, GCs…")}`);
// Sie throughout
const de = loc("de");
const du = /\b(du|Du|dein\w*|Dein\w*|dich|dir|Dir)\b/;
const duHits = Object.entries(de).filter(([, v]) => du.test(v.replace(/\{\{\w+\}\}/g, "")));
assert.deepEqual(duHits, [], "German says Sie, never du");
// "needs you" reads for one or many as a status word
assert.equal(de["needs you"], "Handlungsbedarf");
assert.equal(de["Needs you"], "Handlungsbedarf");

// the code: no English glued into a sentence any more
assert.doesNotMatch(src("components/PlanSchedules.jsx"), /`\$\{visible\.length\} of `|'sheet' : 'sheets'/);
assert.doesNotMatch(src("pages/TakeoffCanvas.jsx"), /shape<0\/> on this sheet/);
assert.doesNotMatch(src("components/EstimateWorkbench.jsx"), /need<0\/> you/);
assert.doesNotMatch(src("lib/projectWorkspace.js"), /r\.addon \? "Add-ons"/);
assert.doesNotMatch(src("lib/estimateGrid.js"), /row\.addon \? "Add-ons"/);
assert.match(src("product.jsx"), /p\.assistant === FALLBACK\.assistant \? \{ \.\.\.p, assistant: tx\("Assistant"\) \} : p/);
assert.match(src("components/Shell.jsx"), /isLocalStandIn\(seat\.name\) \? \{ \.\.\.seat, name: tx\("Local estimator"\) \} : seat/);
assert.equal(isLocalStandIn("Local estimator"), true);
assert.equal(isLocalStandIn("Pat Example"), false);
assert.equal(templateName({ builtin: false, name: "Standard proposal" }), "Standard proposal", "a template someone named is theirs");
assert.equal(bankedName("My own snapshot"), "My own snapshot");
await i18n.changeLanguage("en");
console.log("  ✓ German, Spanish and French: the retest's English words and broken plurals are translated");
