// lib/activityPages.js: a live reload of the newest activity page keeps the older pages loaded.
import assert from "node:assert/strict";
import { mergeActivityHead } from "../frontend/src/lib/activityPages.js";

const e = (seq, group) => ({ seq_to: seq, ...(group ? { group_id: group } : {}) });
// loaded: newest page (10, 9) + one older page (8, 7), cursor at 7
const loaded = [e(10), e(9, "g"), e(8), e(7)];
// a live change: the newest page is now 11, 10 (9 fell to the next page)
const merged = mergeActivityHead(loaded, 7, { entries: [e(11), e(10)], next_before_seq: 10 });
assert.deepEqual(merged.entries.map((x) => x.seq_to), [11, 10, 9, 8, 7]);
assert.equal(merged.next, 7);   // "Show older" carries on from where it was

// a group that grew is replaced by its fresh copy, not shown twice
const grown = mergeActivityHead(loaded, 7, { entries: [e(12, "g"), e(10)], next_before_seq: 10 });
assert.deepEqual(grown.entries.map((x) => x.seq_to), [12, 10, 8, 7]);

// nothing older loaded yet: the response's cursor applies
assert.deepEqual(mergeActivityHead([], null, { entries: [e(3), e(2)], next_before_seq: 2 }), { entries: [e(3), e(2)], next: 2 });
// the head is the whole history
assert.deepEqual(mergeActivityHead(loaded, 7, { entries: [e(1)], next_before_seq: null }), { entries: [e(1)], next: null });
console.log("activity pages: a live head reload keeps already-loaded older pages and their cursor");
