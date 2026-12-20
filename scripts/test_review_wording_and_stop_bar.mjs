// Pass 2, novice lane (2026-11-21):
//  1. The review button says one thing at every width: "Keep 2 on this sheet". A narrow bar hides the tail (.rv-word); it
//     never rewrites it to "Keep 2 here".
//  2. Stop indexing / Index again / Keep reading in the dark canvas status bar take the bar's colours (the ghost button was
//     dark grey on near-black; the confirm's red sat on a white chip) and the confirm question replaces the progress words.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "frontend", "src");
const read = (p) => readFileSync(join(root, p), "utf8");

const bar = read("components/Suggestions.jsx");
assert.ok(!/"here"/.test(bar), 'Suggestions.jsx must not build a second "Keep N here" wording');
assert.ok(/className="rv-word"> \{hereTail\}/.test(bar), "the tail of the keep/review label is the droppable .rv-word span");
assert.ok(/on these sheets/.test(bar) && /on this sheet/.test(bar));

const css = read("styles/intake.css");
const rule = (sel) => { const i = css.indexOf(sel); assert.ok(i >= 0, `intake.css lacks ${sel}`); return css.slice(i, css.indexOf("}", i)); };
assert.match(rule(".ot-readprog.is-compact .ot-readprog-actions .ot-btn {"), /color:\s*#E8EEF8/);
assert.match(rule(".ot-readprog.is-compact .ot-readprog-actions .ot-btn-danger {"), /color:\s*#FF9E8A/);
assert.match(rule(".ot-readprog.is-compact .ot-readprog-actions .ot-help {"), /color:\s*#C9D3E3/);
assert.match(css, /\.ot-readprog\.is-compact:has\(\[data-index-action="confirm"\]\) > button/);
console.log("review wording and stop-indexing bar: ok");

// ── coordinator decisions on the novice report (2026-11-21) ──
const src = (p) => read(p);
// 2. the same words on the overview, the header and the Send tab
// (the project page's header went, canvas first 2026-12-09: the project panel behind the project's name says the count)
for (const f of ["pages/project/HomeTab.jsx", "components/ReadinessPanel.jsx", "pages/project/ProjectPanel.jsx"]) assert.match(src(f), /checksDoneText/, `${f} says the count with the shared words`);
// 3. Send / Record with ticked-but-open problems asks in the page, and offers Review
const panel = src("components/SendProposalPanel.jsx");
assert.match(panel, /openProblems > 0 \? setAskAnyway\(true\) : send\(\)/);
assert.match(panel, /data-send-anyway/);
assert.match(panel, />\{tx\("Send anyway"\)\}<\/button>/); assert.match(panel, />\{tx\("Review"\)\}<\/button>/);
assert.match(src("pages/project/BidTab.jsx"), /sendAnywayText\(problems\)/);
// 5. the condition editor opens with name and price; colours, hatch, pitch, finish, subfloor sit behind More settings
const canvasSrc = readFileSync(join(root, "pages/TakeoffCanvas.jsx"), "latin1");
const at = (needle) => { const i = canvasSrc.indexOf(needle); assert.ok(i > 0, `TakeoffCanvas lacks ${needle}`); return i; };
assert.ok(at("<ConditionTagInput") < at("<ConditionAssemblyPicker") && at("<ConditionAssemblyPicker") < at("data-cond-more"), "name, then price, then More settings");
assert.ok(at("data-cond-more") < at('aria-label={tx("Finish type")}') && at("data-cond-more") < at("Choose a hatch pattern"), "finish and hatch are inside More settings");
assert.match(canvasSrc, /<summary>\{tx\("More settings"\)\}<\/summary>/);
// 7. the welcome card no longer advertises the Plan Indexer while the Marketplace is closed (owner 2026-11-21);
//    it says the account is free and the takeoff work is free
assert.doesNotMatch(src("components/FirstRunAccount.jsx"), /Plan Indexer reads your sheets/);
// (founder 2026-11-30: creating the free account leads, and the free work needs none)
assert.match(src("components/FirstRunAccount.jsx"), /Create a free Kentucky AI account, or sign in\. The same account connects your own AI agent/);
assert.match(src("components/FirstRunAccount.jsx"), /Takeoff, estimating and bids work without an account\./);
console.log("novice decisions: ok");
