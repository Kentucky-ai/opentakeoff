// Polish and Portuguese leftovers from the live check on 7cb01c5b9. The Bids rows read "No bid date" and "No GC yet…" in
// English (DateCell's default and the row's subtitle were plain strings, and so were "today", "tomorrow" and "sent" beside a
// due date); the Setup sheets' index ("SETUP SHEETS") and the default preview caption were English; and the free allowance
// read "20 Pytania do asystenta": the counted nouns were asked for with no count, so Polish could not pick its genitive
// plural ("20 pytań do asystenta") the way lib/vocabulary.js plural() lets it. The setup sheets' previews printed English
// beside Polish captions: the Company sheet's title block ("Your company's name", "From your region"), the Markups sheet's
// live example ("Materials handling 2 %", "Labor margin 30 %"), the Proposal sheet's "Drukowałoby się bez a logo, an
// address, a phone", and the Cost data sheet's badges and button.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import i18n from "../frontend/src/i18n/index.js";
import { freebiesRows } from "../frontend/src/lib/takeoffPrice.js";
import { freeRuleWords } from "../frontend/src/lib/stacks.js";
import { countdownWords } from "../frontend/src/components/set/setModel.js";
import { exampleStepLabel } from "../frontend/src/lib/setupModel.js";

const loc = (code) => JSON.parse(readFileSync(new URL(`../frontend/src/locales/${code}.json`, import.meta.url), "utf8"));
for (const code of ["pl", "ru", "pt-BR"]) i18n.addResourceBundle(code, "translation", loc(code), true, true);
const billing = (questions) => ({ card_on_file: false, starter: { pages: { left: 500 }, model_sheets: { left: 2 }, questions: { left: questions } } });

await i18n.changeLanguage("pl");
const row = (counts) => freebiesRows(counts).map((r) => [`${r[0]} ${r[1]}`, `${r[0]} ${r[3]}`]);
assert.deepEqual(row({ questions: 20 }), [["20 pytań do asystenta", "20 pytań"]]);
assert.deepEqual(row({ questions: 22 }), [["22 pytania do asystenta", "22 pytania"]]);
assert.deepEqual(row({ pages: 500 }), [["500 stron Plan Indexer", "500 stron"]]);
assert.deepEqual(row({ runs: 5 }), [["5 przebiegów przedmiaru AI", "5 przedmiarów AI"]]);
assert.deepEqual(row({ runs: 2 }), [["2 przebiegi przedmiaru AI", "2 przedmiary AI"]]);
assert.match(freeRuleWords(billing(20)), /500 stron Plan Indexer, 2 przebiegi przedmiaru AI i 20 pytań do asystenta/);
assert.notEqual(countdownWords(0), "today");
assert.notEqual(countdownWords(1), "tomorrow");
assert.equal(exampleStepLabel({ id: "freight", name: "Materials handling", rate_pct: 2 }), `${loc("pl")["Materials handling"]} 2 %`);
assert.equal(exampleStepLabel({ id: "labor_margin", name: "Labor margin", rate_pct: 30 }), `${loc("pl")["Labor margin"]} 30 %`);
assert.equal(exampleStepLabel({ id: "labor_margin", name: "Labor margin", rate_pct: 20 }, "markup"), `${loc("pl")["Labor markup"]} 25 %`);
assert.equal(exampleStepLabel({ id: "x", name: "Our own step", rate_pct: 1 }), "Our own step 1 %", "a step the company named prints as written");
await i18n.changeLanguage("ru");
assert.deepEqual(row({ questions: 21 }), [["21 вопрос ассистенту", "21 вопрос"]]);
assert.deepEqual(row({ questions: 20 }), [["20 вопросов ассистенту", "20 вопросов"]]);
await i18n.changeLanguage("pt-BR");
assert.notEqual(countdownWords(0), "today");
await i18n.changeLanguage("en");
assert.deepEqual(row({ questions: 20, pages: 500 }), [["500 Plan Indexer pages", "500 pages"], ["20 Assistant questions", "20 questions"]]);
assert.equal(countdownWords(0), "today");

// the plain English strings are asked through tx()
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const bids = src("pages/Bids.jsx");
assert.doesNotMatch(bids, /: "No GC yet"/, "the Bids row's subtitle");
assert.doesNotMatch(bids, /date: "No bid date"/);
assert.doesNotMatch(bids, /\? "sent" :/);
assert.doesNotMatch(src("components/set/ListParts.jsx"), /empty = "No bid date"/, "DateCell's own empty words");
assert.match(src("pages/Setup/SetupFlow.jsx"), /indexLabel: tx\("Setup sheets"\)/);
assert.match(src("pages/Setup/CompanyArea.jsx"), /indexLabel: tx\("Company"\)/);
assert.match(src("pages/Setup/parts.jsx"), /previewLabel = tx\("What this sets up"\)/);
const company = src("pages/Setup/CompanySheet.jsx");
for (const words of ["Your company's name", "Choose where you work", "From your region", "Type it below", "Enter your company name."])
  assert.ok(!company.includes(`"${words}"`) || company.includes(`tx("${words}")`), `Company sheet: ${words}`);
assert.doesNotMatch(company, /: "From your region"|"Metric \(m, m²\)" :/);
const cost = src("pages/Setup/CostDataSheet.jsx");
assert.doesNotMatch(cost, /badge: "|\? "Continue to your files"/);
assert.doesNotMatch(src("pages/Setup/ProposalSheet.jsx"), /gaps\.map\(withArticle\)/);
assert.doesNotMatch(src("lib/setupModel.js"), /tax: "Sales tax on materials"|tax: "Tax"/);
const added = ["No bid date", "No GC yet", "Setup sheets", "What this sets up", "today", "tomorrow", "sent", "Your company's name",
  "Choose where you work", "From your region", "Type it below", "Enter your company name.", "Continue to your files",
  "Continue without prices", "a logo", "an address", "a phone", "Labor markup", "Material markup"];
for (const code of ["pl", "pt-BR"]) for (const key of added)
  assert.ok(loc(code)[key] && loc(code)[key] !== key, `${code}: ${key}`);
console.log("i18n bids, setup and counted allowance: ok");
