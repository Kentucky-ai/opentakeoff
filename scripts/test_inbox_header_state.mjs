// The Inbox summary reflects what is there: messages listed never read "No mail yet", and an added job-mail ingestion never
// reads "Not set up" (app e2e 2026-11-25: the header said "No mail yet / Not set up" over a list of messages).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { inboxHasMail } from "../frontend/src/lib/mailAutoImport.js";

assert.equal(inboxHasMail({}), false, "nothing connected, nothing listed, nothing added: No mail yet");
assert.equal(inboxHasMail({ connected: true }), true, "a connected mailbox");
assert.equal(inboxHasMail({ messages: 3 }), true, "messages listed without a connected mailbox");
assert.equal(inboxHasMail({ total: 12 }), true, "messages counted (another filter shows none)");
assert.equal(inboxHasMail({ ingestion: true }), true, "job-mail ingestion added");

// the page decides its summary cells with it, not with the mailbox alone
const page = readFileSync(new URL("../frontend/src/pages/Inbox.jsx", import.meta.url), "utf8");
const cells = page.split("\n").find((l) => l.includes("const cells = ") && l.includes("loadingCells("));
assert.ok(cells, "the summary cells line");
const cond = cells.match(/\) : !(\w+) \? \[/)?.[1];
assert.ok(cond, `the "No mail yet" branch's condition: ${cells}`);
const def = page.split("\n").find((l) => new RegExp(`const ${cond} = `).test(l));
assert.ok(def && /inboxHasMail\(\{[^}]*messages: messages\.length[^}]*ingestion:/.test(def), `${cond} counts messages and ingestion: ${def}`);
console.log("ok the Inbox summary says No mail yet / Not set up only when there is no mail and nothing set up");
