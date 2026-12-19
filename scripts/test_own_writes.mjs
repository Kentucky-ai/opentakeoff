// Live test 2026-12-15 (item 10d): the HVAC card's Add to sheet writes the sheet on the server for the person who pressed
// it; the canvas called those writes "another session" ("Synced the latest changes from another session" with only one
// session open) and announced them as work that arrived from elsewhere. Every request carries the tab's session
// (authToken.js), the server stamps each rev with it (backend writer_sessions.py) and the canvas reads it back
// (lib/ownWrites.js).
import assert from "node:assert/strict";
import fs from "node:fs";
import { ownWritesOnly, parseWriters } from "../frontend/src/lib/ownWrites.js";

const me = "3f2c1a9e-0b7d-4c55-9a51-2f1d6c0e8b11", other = "8a7b6c5d-1111-4222-8333-444455556666";
const log = parseWriters(`10:${other},11:${me},12:${me},13:${me},14:`);
assert.deepEqual(log[1], [11, me]);
assert.deepEqual(log[4], [14, ""], "a write with no session");
assert.deepEqual(parseWriters(""), []);
assert.deepEqual(parseWriters("x:y,,7"), [], "nothing unreadable is taken");
assert.equal(ownWritesOnly(log, 10, 13, me), true, "revs 11-13 were all this tab's");
assert.equal(ownWritesOnly(log, 9, 13, me), false, "rev 10 was another session's");
assert.equal(ownWritesOnly(log, 13, 14, me), false, "a write with no session is not this tab's");
assert.equal(ownWritesOnly(log, 13, 15, me), false, "a rev the log does not hold is never own");
assert.equal(ownWritesOnly(log, 13, 13, me), false, "nothing written: nothing to call own");
assert.equal(ownWritesOnly(log, 10, 13, ""), false);
assert.equal(ownWritesOnly(undefined, 10, 13, me), false, "an older server sends no log");

const auth = fs.readFileSync(new URL("../frontend/src/authToken.js", import.meta.url), "utf8");
assert.match(auth, /"X-OTP-Session-Id": TAB_SESSION, \.\.\.\(init\.headers \|\| \{\}\)/, "every request carries the tab's session; a caller's own wins");
const api = fs.readFileSync(new URL("../frontend/src/api.js", import.meta.url), "utf8");
assert.match(api, /defineProperty\(body, "_writers", \{ value: parseWriters\(writers\) \}\)/, "the log rides off the document's own keys");
const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.match(canvas, /const own = ownWritesOnly\(server\._writers, payload\.base_rev, server\.rev, tabSession\(\)\);\s*const theirWork = !own &&/,
  "a 409 over this tab's own writes does not say another session");
assert.match(canvas, /if \(total && !ownWrites\) setArrived\(/, "this tab's own writes are not announced as arrivals");
console.log("own writes ok");
