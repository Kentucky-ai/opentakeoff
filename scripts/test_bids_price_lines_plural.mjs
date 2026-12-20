// The Bids row's next action read "Wyceń 1 line" in Polish and "Precificar 2 lines" in Portuguese (live check on
// 87dbe7050): lib/projectNext.js built "N line(s)" in English. It counts through lib/vocabulary.js plural(), so the noun is
// the language's and Polish and Russian pick their form ("5 pozycji", "5 строк").
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import i18n from "../frontend/src/i18n/index.js";
import { nextAction } from "../frontend/src/lib/projectNext.js";

const loc = (code) => JSON.parse(readFileSync(new URL(`../frontend/src/locales/${code}.json`, import.meta.url), "utf8"));
for (const code of ["pl", "pt-BR", "ru"]) i18n.addResourceBundle(code, "translation", loc(code), true, true);
const bid = (k, state = "incomplete") => nextAction({ id: "fictional", summary: { state, lines: 9, unpriced_lines: k, placeholder_lines: k } }, "working");

await i18n.changeLanguage("pl");
assert.equal(bid(1).label, "Wyceń 1 pozycja");
assert.equal(bid(2).label, "Wyceń 2 pozycje");
assert.equal(bid(5).label, "Wyceń 5 pozycji");
assert.doesNotMatch(bid(5, "placeholder").why, /lines/);
await i18n.changeLanguage("pt-BR");
assert.equal(bid(2).label, `${loc("pt-BR")["Price {{lines}}"].replace("{{lines}}", `2 ${loc("pt-BR").lines}`)}`);
assert.doesNotMatch(bid(2).label, /lines/);
await i18n.changeLanguage("ru");
assert.match(bid(5).label, /5 строк$/);
await i18n.changeLanguage("en");
assert.equal(bid(1).label, "Price 1 line");
assert.equal(bid(5).label, "Price 5 lines");
console.log("bids price lines plural: ok");
