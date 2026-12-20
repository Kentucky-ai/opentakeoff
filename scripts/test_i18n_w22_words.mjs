// W22 leftovers in English or broken by a count: "Lendo 1 pranchas" (the reading list for a one-sheet set), "1 tabel z 1
// arkuszy" (the Scope panel), the Settings tab names ("Account & AI"), the built-in proposal formats on the Setup sheet,
// and the dock's one-word labels broken mid-word ("Zestawieni / a").
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import i18n from "../frontend/src/i18n/index.js";
import { templateBlurb, templateName } from "../frontend/src/lib/builtinNames.js";

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const loc = (code) => JSON.parse(src(`locales/${code}.json`));

assert.match(src("components/IndexingStage.jsx"), /n === 1 \? tx\("Parsing 1 sheet"\) : tx\("Parsing \{\{n\}\} sheets", \{ n \}\)/);
assert.match(src("components/IndexingStage.jsx"), /n === 1 \? tx\("\{\{r\}\} of 1 sheet parsed", \{ r: readCount \}\)/);
assert.match(src("components/CanvasScopePanel.jsx"), /tx\("\{\{tables\}\} from \{\{sheets\}\}", \{ tables: plural\(data\?\.tables_read \|\| 0, "table"\), sheets: plural\(data\?\.sheets_read \|\| 0, "sheet"\) \}\)/);
assert.match(src("pages/Settings.jsx"), /\["account-ai", tx\("Account & AI"\), "sparkle"\]/);
assert.match(src("pages/Setup/ProposalSheet.jsx"), /<b>\{templateName\(t\)\}<\/b>\{t\.builtin && templateBlurb\(t\)/);
assert.match(src("styles/canvas.css"), /-webkit-line-clamp: 2;\n {2}max-width: 100%; padding: 0 1px;/, "the dock label keeps 62 px for one word");

for (const code of ["pt-BR", "it", "nl"]) assert.doesNotMatch(loc(code)["Parsing 1 sheet"], /\b1 (pranchas|tavole|bladen)\b/, code);
i18n.addResourceBundle("pt-BR", "translation", loc("pt-BR"), true, true);
await i18n.changeLanguage("pt-BR");
const letterhead = { builtin: true, name: "Letterhead proposal", description: "Included with OpenTakeoff. Letterhead, Base Bid, Alternates, Scope by finish tag (product and rooms), Inclusions, Exclusions and Clarifications. Duplicate it to make your own." };
assert.equal(templateName(letterhead), loc("pt-BR")["Letterhead proposal"]);
assert.match(templateBlurb(letterhead), /^Papel timbrado/);
assert.equal(templateBlurb({ builtin: true, description: "Included with OpenTakeoff. Duplicate it to make your own." }), "");
assert.equal(templateBlurb({ builtin: false, description: "Mine." }), "Mine.");
await i18n.changeLanguage("en");
console.log("i18n W22 words: ok");
