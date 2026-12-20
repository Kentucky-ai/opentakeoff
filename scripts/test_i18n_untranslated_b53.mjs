// Strings a live test found in English under es and de (B53): the Projects list's stage words and sort options, the
// stage marks, the project statuses, the project Settings' reading options and markups, the user guide's body, the
// on-device reader's "Read page text" line, the Library's table headers, the Owner page's title block, and "Creado by
// Local estimator" (an English word glued after a translated one: now one string with a placeholder). Each is a
// catalogue key, translated in every language, and reads in the app's language at runtime.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const locales = ["de", "es", "fr", "hi", "it", "ja", "ko", "ms", "nl", "pl", "pt-BR", "ru", "ta", "vi", "zh-Hans"];
const table = (code) => JSON.parse(read(`locales/${code}.json`));
const en = table("en");

const KEYS = ["Setting up", "Recently updated", "Newest first", "Name A–Z", "none sent yet", "No GC yet", "{{n}}m ago", "{{n}}h ago", "{{n}}d ago",
  "done", "in progress", "needs you", "not started", "New", "In review", "Exported", "Submitted",
  "Draft scope from the drawings", "Read every page", "Labor margin", "Material margin",
  "Start a project", "Take it off on the canvas", "Price and send the bid", "Command palette — jump to any project or action", "{{n}} steps", "User guide",
  "Read page text", "Read picture text", "Text read on this device · {{n}} words · OCR", "Reading tiles {{done}}/{{total}}",
  "Code", "Name", "Unit", "Material", "Labor", "Waste %", "Supplier", "Cost library", "Empty", "Never", "{{n}} to price", "All priced",
  "{{n}} active", "{{n}} due", "No AI use", "Not available", "None yet", "{{n}} days", "Created by {{owner}}"];
for (const k of KEYS) {
  assert.equal(en[k], k, `en.json has ${JSON.stringify(k)}`);
  for (const code of locales) {
    const v = table(code)[k];
    assert.ok(typeof v === "string" && v.trim(), `${code} translates ${JSON.stringify(k)}`);
  }
}
// the glued "Created" + " by {{owner}}" is gone: one sentence the language orders itself
const home = read("pages/project/HomeTab.jsx");
assert.match(home, /tx\("Created by \{\{owner\}\}", \{ owner: project\.owner \}\)/);
assert.doesNotMatch(home, /` by \$\{project\.owner\}`/);
assert.notEqual(table("es")["Created by {{owner}}"], "Creado by {{owner}}");

// at runtime, in German: the shared stage words, the statuses and the reader's progress lines read in German
const { default: i18n } = await import("../frontend/src/i18n/index.js");
const de = table("de");
i18n.addResourceBundle("de", "translation", de, true, true);
await i18n.changeLanguage("de");
const { stageStrip, stageWord } = await import("../frontend/src/lib/projectNext.js");
const { STATUS, statusOf } = await import("../frontend/src/lib/projectStatus.js");
assert.equal(stageWord({ name: "Fictional", status: "parsed" }), de["Setting up"]);
assert.equal(stageWord({ name: "Fictional", status: "intake" }), de["New"]);
assert.equal(stageWord({ status: "won" }), de["Won"]);
assert.deepEqual(stageStrip({ name: "Fictional" }).marks.map((m) => m.label), ["Overview", "Documents", "Takeoff", "Estimate", "Proposal"].map((k) => de[k]));
assert.equal(STATUS.intake[0], de["New"]);
assert.equal(statusOf("in_review")[0], de["In review"]);
await i18n.changeLanguage("en");

// the reader's own English words (lib/os, kept verbatim) are put in the app's language outside lib/os
const ocr = read("components/OcrReadControl.jsx");
assert.match(ocr, /export function ocrWords\(text\)/);
assert.match(ocr, /tx\("Read picture text"\) : tx\("Read page text"\)/);
assert.doesNotMatch(read("lib/os/ocr/pageRead.ts"), /\btx\(/, "the open-source reader stays verbatim");

// the tables whose labels show as they are written carry the translated words
assert.match(read("components/library/ItemsSection.jsx"), /const COLUMNS = \[\["code", tx\("Code"\)\]/);
assert.match(read("pages/project/DocsTab.jsx"), /\["parser", tx\("Draft scope from the drawings"\), tx\(/);
assert.match(read("pages/project/SettingsStage.jsx"), /\["labor_margin_pct", tx\("Labor margin"\), "%"\]/);
assert.match(read("pages/UserGuide.jsx"), /\["folder", tx\("Start a project"\), tx\(/);
assert.match(read("pages/Dashboard.jsx"), /updated: \[tx\("Recently updated"\)/);
assert.match(read("components/set-states/index.jsx"), /labels\.map\(\(label, i\) => \(\{ label: tx\(label\)/);

// clipping is fixed in CSS, never by shortening a translation: the dock's names wrap, the list's buttons give way
const canvasCss = read("styles/canvas.css"), listCss = read("styles/platform.css");
assert.match(canvasCss, /\.cv-dock \.cv-dock-btn > span[^{]*\{[^}]*-webkit-line-clamp: 2;[^}]*hyphens: auto;/);
// …and keep their full words (R13: "Zeichenflä…" cut the German): they wrap onto a second line, hyphenated where allowed
assert.match(listCss, /\.pf-next-label \{ min-width: 0; white-space: normal;[^}]*hyphens: auto; \}/);
assert.doesNotMatch(listCss, /\.pf-next-label \{[^}]*text-overflow: ellipsis/);
assert.match(read("pages/Dashboard.jsx"), /className="ot-btn ot-btn-sm pf-next" to=\{to\} title=\{tx\("Open the canvas"\)\}><span className="pf-next-label">/);
assert.equal(de["Conditions"], "Aufmaßpositionen", "the German word is kept whole");
console.log("B53 strings ok");
