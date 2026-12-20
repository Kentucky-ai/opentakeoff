// The Proposal drawer and the New project button read in the app's language (tester 2026-12-15, item 16: the drawer's
// Compose / Send / Track tabs, the Attention and Architect fields, the price detail choices, the sent-history document
// names and the New project button were English under every language). Each is a catalogue key, translated in all 15
// languages, and reads in German at runtime. Fictional data.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const locales = ["de", "es", "fr", "hi", "it", "ja", "ko", "ms", "nl", "pl", "pt-BR", "ru", "ta", "vi", "zh-Hans"];
const table = (code) => JSON.parse(read(`locales/${code}.json`));
const en = table("en");

const KEYS = ["Compose", "Send", "Track", "Proposal", "Estimate spreadsheet", "Bid summary", "Bid sheet", "Attention", "Architect",
  "drafted", "Itemized — each line's quantity and amount, by labor, materials and equipment",
  "Itemized with unit prices — unit prices to the cent, their rounding on its own line",
  "Summary — cost breakdown and quantities, no line items", "Lump sum — the bid amount only",
  "Added {{length}} from the scope, each by its item and rooms; your own lines stay.{{held}}",
  "1 UNASSIGNED FLOOR area left out: assign it a finish on the takeoff (the client copy waits until you do).",
  "{{n}} UNASSIGNED FLOOR areas left out: assign them a finish on the takeoff (the client copy waits until you do).",
  "Create the draft in my mailbox", "Send to the GC", "{{verb}} anyway",
  "Uploading {{pct}}%", "Creating…", "Open the project", "Retry upload", "Continue upload", "Create project and upload", "Create project", "{{n}} files"];
for (const k of KEYS) {
  assert.equal(en[k], k, `en.json has ${JSON.stringify(k)}`);
  for (const code of locales) {
    const v = table(code)[k];
    assert.ok(typeof v === "string" && v.trim(), `${code} translates ${JSON.stringify(k)}`);
  }
}

// the literals are gone from the drawer and the New project page
const bid = read("pages/project/BidTab.jsx");
assert.match(bid, /const STEPS = \[\["compose", tx\("Compose"\)\], \["send", tx\("Send"\)\], \["track", tx\("Track"\)\]\];/);
assert.match(bid, /field\("gc_attn", tx\("Attention"\)\)/);
assert.match(bid, /field\("architect", tx\("Architect"\)\)/);
assert.match(bid, /<option key=\{k\} value=\{k\}>\{tx\(label\)\}<\/option>/, "the server's price detail labels are translated");
assert.doesNotMatch(bid, /UNASSIGNED FLOOR area\$\{/);
assert.doesNotMatch(bid, /" · drafted"/);
assert.doesNotMatch(read("components/SendProposalPanel.jsx"), /" · drafted"|`\$\{verb\} anyway`|\? "Create the draft in my mailbox"/);
const np = read("pages/NewProject.jsx");
assert.ok(!/[?:] "(?:Create project|Create project and upload|Creating…|Retry upload)"|`Uploading \$\{/.test(np), "the New project button is translated");
assert.match(np, /tx\("Create project and upload"\) : tx\("Create project"\)/);

// at runtime, in German
const { default: i18n } = await import("../frontend/src/i18n/index.js");
const de = table("de");
i18n.addResourceBundle("de", "translation", de, true, true);
await i18n.changeLanguage("de");
const { DETAIL_LEVELS } = await import("../frontend/src/lib/proposalBuilder.js");
for (const [k, v] of Object.entries(DETAIL_LEVELS)) assert.notEqual(v, en[v] ?? "", `${k} reads in German`);
assert.equal(DETAIL_LEVELS.itemized, de["Itemized — each line's quantity and amount, by labor, materials and equipment"]);
assert.equal(DETAIL_LEVELS.lump_sum, de["Lump sum — the bid amount only"]);
const { tx } = await import("../frontend/src/i18n/index.js");
assert.equal(tx("Uploading {{pct}}%", { pct: 40 }), "Hochladen 40 %");
assert.equal(tx("{{n}} files", { n: 3 }), "3 Dateien");
await i18n.changeLanguage("en");
console.log("proposal drawer i18n ok");
