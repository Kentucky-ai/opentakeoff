// The Bids board's and the Inbox's summary strips (W22): their figures' words were English in every language ("Nothing
// due", "No priced bids yet", "None", "$X sent", "No decided bids yet", "All read", "3 unread", "On"): the cells' values
// were plain strings, not tx(). Every word in those cells goes through tx() now (a number or an amount alone may stay).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const cellsOf = (text, start, end) => text.slice(text.indexOf(start), text.indexOf(end, text.indexOf(start)));
const bare = (code) => [
  ...[...code.matchAll(/\b(value|note): "([^"]*[A-Za-z][^"]*)"/g)].map((m) => `${m[1]}: "${m[2]}"`),
  ...[...code.matchAll(/\b(value|note): [^,{}]*?`([^`]*)`/g)].filter((m) => /[A-Za-z]{2,}/.test(m[2].replace(/\$\{[^}]*\}/g, ""))).map((m) => `${m[1]}: \`${m[2]}\``),
  ...[...code.matchAll(/\? "([A-Z][^"]*)"\s*:/g)].map((m) => `"${m[1]}"`),
  ...[...code.matchAll(/: "([A-Z][a-z][^"]*)"\s*[,)}]/g)].filter((m) => !/^(default|muted|accent|needs)$/.test(m[1])).map((m) => `"${m[1]}"`),
];
const bids = cellsOf(src("pages/Bids.jsx"), "const cells = loading", "];\n");
assert.deepEqual(bare(bids), [], "Bids strip");
const inbox = cellsOf(src("pages/Inbox.jsx"), "const mailCell = canConnect", "];\n");
assert.deepEqual(bare(inbox), [], "Inbox strip");
const auto = cellsOf(src("lib/mailAutoImport.js"), "export function autoImportCell", "\n}\n");
assert.deepEqual(bare(auto), [], "Auto-import cell");
console.log("summary strips translated: ok");
