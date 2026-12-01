import assert from "node:assert/strict";
import { flipMentionEmail, mentionToggleState } from "../frontend/src/lib/mentionEmailPref.js";

assert.deepEqual(mentionToggleState(null), { visible: false, on: false });
assert.deepEqual(mentionToggleState({ mention_email: null }), { visible: false, on: false });
assert.deepEqual(mentionToggleState({ mention_email: true }), { visible: true, on: true });
assert.deepEqual(mentionToggleState({ mention_email: false }), { visible: true, on: false });

// one click saves immediately, sends ONLY the mention flag (never touches the waste default)
const calls = [];
const api = { saveMyPrefs: async (body) => { calls.push(body); return { name: "x", mention_email: body.mention_email, default_waste_pct: 7 }; } };
const seen = [];
let r = await flipMentionEmail(api, { mention_email: true, default_waste_pct: 7 }, (p) => seen.push(p.mention_email));
assert.deepEqual(calls, [{ mention_email: false }]);
assert.deepEqual(seen, [false]);
assert.equal(r.prefs.mention_email, false);
r = await flipMentionEmail(api, r.prefs);
assert.deepEqual(calls[1], { mention_email: true });
assert.equal(r.prefs.mention_email, true);

// a failed save restores the previous state and reports the error
const bad = { saveMyPrefs: async () => { throw new Error("offline"); } };
const start = { mention_email: true };
r = await flipMentionEmail(bad, start);
assert.equal(r.prefs, start);
assert.equal(r.error, "offline");

// hidden when unavailable: no request
const none = { saveMyPrefs: async () => { throw new Error("must not be called"); } };
r = await flipMentionEmail(none, { mention_email: null });
assert.equal(r.error, "");
console.log("mention email preference: ok");
