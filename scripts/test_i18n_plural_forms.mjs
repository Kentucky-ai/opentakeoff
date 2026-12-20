// Plurals in Polish and Russian (W22): the plural(n, one, many) helper had two forms, so "20 pytania" / "20 вопросы"
// (Polish and Russian need a third: 2-4 and 5+ differ, and Russian 21 is singular again). tx() hands i18next a count, and
// i18next picks the language's own form (Intl.PluralRules): a language file may carry "<plural noun>_one" / "_few" /
// "_many" next to the plural noun; without them the plural noun answers, as before. The catalogue check accepts these
// forms (only the categories the language has), and i18n_sync keeps and imports them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import i18n from "../frontend/src/i18n/index.js";
import { plural } from "../frontend/src/lib/vocabulary.js";
import { checkLocale } from "./i18n_catalog.mjs";

const loc = (code) => JSON.parse(readFileSync(new URL(`../frontend/src/locales/${code}.json`, import.meta.url), "utf8"));
for (const code of ["pl", "ru", "de"]) i18n.addResourceBundle(code, "translation", loc(code), true, true);

await i18n.changeLanguage("pl");
assert.equal(plural(1, "question"), "1 pytanie");
assert.equal(plural(2, "question"), "2 pytania");
assert.equal(plural(20, "question"), "20 pytań");
assert.equal(plural(22, "sheet"), "22 arkusze");
assert.equal(plural(5, "sheet"), "5 arkuszy");
assert.equal(plural(12, "line"), "12 pozycji");
await i18n.changeLanguage("ru");
assert.equal(plural(1, "question"), "1 вопрос");
assert.equal(plural(3, "question"), "3 вопроса");
assert.equal(plural(20, "question"), "20 вопросов");
assert.equal(plural(21, "question"), "21 вопрос");
assert.equal(plural(11, "sheet"), "11 листов");
await i18n.changeLanguage("de");
assert.equal(plural(20, "sheet"), `20 ${loc("de").sheets || "sheets"}`, "a language with two forms: as before");
await i18n.changeLanguage("en");
assert.equal(plural(1, "sheet"), "1 sheet");
assert.equal(plural(3, "entry", "entries"), "3 entries");

// the check accepts a language's own categories next to a key the code has, and nothing else
const keys = ["questions", "Save"];
assert.deepEqual(checkLocale("pl", keys, { questions: "pytania", questions_many: "pytań", questions_few: "pytania", Save: "Zapisz" }).problems, []);
assert.ok(checkLocale("pl", keys, { questions: "pytania", questions_two: "x" }).problems.some((p) => /not in en.json/.test(p)), "Polish has no 'two'");
assert.ok(checkLocale("pl", keys, { Gone_many: "x" }).problems.some((p) => /not in en.json/.test(p)), "only next to a key the code has");
assert.ok(checkLocale("ru", ["{{n}} rows"], { "{{n}} rows_many": "строк" }).problems.some((p) => /placeholders differ/.test(p)), "the same placeholders as its key");
// and the real files pass
for (const code of ["pl", "ru"]) assert.deepEqual(checkLocale(code, Object.keys(loc("en")), loc(code)).problems, [], code);
console.log("i18n plural forms: ok");
