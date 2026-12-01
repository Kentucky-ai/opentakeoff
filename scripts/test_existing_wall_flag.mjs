// A renovation sheet whose marks could not tell new walls from existing ones (pass 2, masonry lane): every framing run
// carries origin.existing_check, the card says so under "Check first", and bulk Keep leaves them for a person.
import assert from "node:assert/strict";
import { proposalFlags } from "../frontend/src/lib/proposalReview.js";
import { existingLookingIds, suggestionFlags, keepHerePlan } from "../frontend/src/lib/suggestions.js";

const origin = { reviewed: false, existing_check: { status: "warn", evidence: { existing_notes_on_sheet: 5, existing_lf_left_out: 0 } } };
const flags = proposalFlags(origin);
assert.equal(flags.length, 1);
assert.match(flags[0], /^Renovation set: these may be existing walls\. Check them before keeping\./);
assert.match(flags[0], /5 existing notes on this sheet; 0 LF read as existing/);
assert.deepEqual(proposalFlags({ existing_check: { status: "legend_honoured" } }), []);
const thick = { ...origin, existing_check: { ...origin.existing_check, likely_existing: "wall 12 in thick" } };
const tf = proposalFlags(thick);
assert.equal(tf.length, 2);
assert.match(tf[0], /^Likely existing \(wall 12 in thick\)/);
assert.match(tf[1], /^Renovation set: these may be existing walls/);   // the caution stays
const shapes = [{ id: "a", sheet_id: "p.pdf#5", origin: thick }, { id: "b", sheet_id: "p.pdf#6", origin: thick },
  { id: "c", sheet_id: "p.pdf#5", origin: { reviewed: false } }, { id: "d", sheet_id: "p.pdf#5", origin: { ...thick, reviewed: true } }, { id: "e", sheet_id: "p.pdf#5", origin }];
assert.deepEqual(existingLookingIds(shapes, new Set(["p.pdf#5"])), ["a"]);
assert.deepEqual(existingLookingIds(shapes, []), ["a", "b"]);
assert.equal(suggestionFlags(shapes[0]).length, 2);
// bulk "Keep here" leaves the flagged runs for a person
const plan = keepHerePlan(shapes, ["p.pdf#5"]);
assert.deepEqual(plan.ids, ["c"]);          // a, e (and the kept d) never; "e" is a caution-only run, still flagged
assert.equal(plan.flagged, 2);
console.log("existing-wall flag checks passed");
