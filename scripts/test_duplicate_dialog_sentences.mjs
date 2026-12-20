// The Duplicate dialog said what the twin carries in pieces ("Carries" + "the 3 build-up row" + "s" + " and its type" +
// ". No regions — …"), so English read "Carries no supporting materials yet and its type" and every other language read
// garbled (tester W14). Each line is now one whole sentence a translator sees whole.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../frontend/src/components/DuplicateConditionDialog.jsx", import.meta.url), "utf8");
for (const piece of ['tx("Carries")', 'tx("and its type")', 'tx(", the finish type and the subfloor")', '"the <0/> build-up row"',
  '". No regions', '{rows === 1 ? "" : "s"}']) assert.ok(!src.includes(piece), `no sentence fragment: ${piece}`);
const keys = [...src.matchAll(/\b(?:tx\(|k=\{)"([^"]*?)"/g)].map((m) => m[1]).filter((k) => /carries|takeoffs/i.test(k));
assert.equal(keys.length, 7, keys.join("\n"));
for (const k of keys) assert.match(k, /^[A-Z].*\.$|<\/1> until you edit them here\.$/, `a whole sentence: ${k}`);
console.log("duplicate dialog sentences: ok");
