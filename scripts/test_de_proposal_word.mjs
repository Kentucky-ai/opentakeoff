// German: a bid proposal is an "Angebot". "Vorschlag" means a suggestion (Keep/Dismiss suggestions keep it).
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

const de = JSON.parse(readFileSync(new URL("../frontend/src/locales/de.json", import.meta.url), "utf8"));
const bad = Object.entries(de).filter(([k, v]) => /propos(al|als)\b/i.test(k) && !/requirement proposal/i.test(k) && /vorschlag/i.test(v));
assert.deepEqual(bad, [], `proposal keys still say Vorschlag:\n${bad.map(([k, v]) => `${k} => ${v}`).join("\n")}`);
assert.equal(de["Proposal"], "Angebot");
assert.match(de["1 suggestion"], /Vorschlag/, "a suggestion stays a Vorschlag");
console.log("de proposal word: ok");
