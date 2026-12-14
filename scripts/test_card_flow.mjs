// lib/cardFlow.js: "Add a card" opens the card form directly, the person comes back to where they were, and the card events mean
// what they say (card_added once per card, card_form_abandoned only when the form was closed without a card).
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const F = await import(pathToFileURL(path.join(root, "frontend/src/lib/cardFlow.js")).href);
const P = await import(pathToFileURL(path.join(root, "frontend/src/lib/portal.js")).href);

// the card form itself, not Billing with a second "Add card" button; still a valid portal page for the pane
assert.equal(F.ADD_CARD_PAGE, "/ka/billing/?add_card=1");
assert.equal(P.validNext(F.ADD_CARD_PAGE), true);
assert.equal(P.portalNext({ next: F.ADD_CARD_PAGE }), F.ADD_CARD_PAGE);
assert.equal(P.portalHref(F.ADD_CARD_PAGE), `/marketplace?next=${encodeURIComponent(F.ADD_CARD_PAGE)}`);
// the pane's address keeps add_card=1 next to the app-mode parameters
assert.match(P.paneUrl("https://portal.example.test", F.ADD_CARD_PAGE, { theme: "dark" }), /^https:\/\/portal\.example\.test\/ka\/billing\/\?add_card=1&app=opentakeoff&shelf=off&theme=dark$/);

// where to come back to
assert.equal(F.returnPath({ pathname: "/projects/p1/canvas", search: "?sheet=A1.pdf", hash: "#estimate" }), "/projects/p1/canvas?sheet=A1.pdf#estimate");
assert.equal(F.returnPath({ pathname: "/marketplace", search: "?next=/ka/" }), "", "never back into the pane itself");
assert.equal(F.returnPath({ pathname: "/marketplace/x" }), "");
assert.equal(F.returnPath({ pathname: "//evil.test/x" }), "", "no protocol-relative address");
assert.equal(F.returnPath({ pathname: "https://evil.test/" }), "");
assert.equal(F.returnPath(null), "");
assert.equal(F.placeOf("hvac_model"), "hvac_model");
assert.equal(F.placeOf({ type: "click" }), "other");

// opened, then saved: card_form_opened, card_added (once), the return path, the retry and the resume
{
  const sent = [];
  const flow = F.createCardFlow((n, p) => sent.push([n, p]));
  const retry = () => "retried";
  const resume = { label: "Run HVAC now", run: () => {} };
  assert.equal(flow.open("hvac_model", { returnTo: "/projects/p1/canvas", retry, resume }), true);
  assert.equal(flow.open("other_place"), false, "a second open keeps the first place");
  assert.equal(flow.isOpen(), true);
  const back = flow.cardSaved();
  assert.equal(back.returnTo, "/projects/p1/canvas");
  assert.equal(back.retry, retry);
  assert.equal(back.resume, resume);
  assert.deepEqual(sent, [["card_form_opened", { from: "hvac_model" }], ["card_added", { from: "hvac_model" }]]);
  assert.equal(flow.closed(), false, "nothing to abandon once the card is saved");
  flow.cardSaved();
  assert.equal(sent.filter(([n]) => n === "card_added").length, 1, "card_added once per card");
}

// opened, then the pane is left with no card: abandoned once, no card_added
{
  const sent = [];
  const flow = F.createCardFlow((n, p) => sent.push([n, p]));
  flow.open("add_card_card", { returnTo: "/projects/p1" });
  assert.equal(flow.closed(), true);
  assert.equal(flow.closed(), false);
  assert.deepEqual(sent, [["card_form_opened", { from: "add_card_card" }], ["card_form_abandoned", { from: "add_card_card" }]]);
}

// a card saved without the form opened from here (the platform in a browser, a teammate's link): still card_added
{
  const sent = [];
  const flow = F.createCardFlow((n, p) => sent.push([n, p]));
  const back = flow.cardSaved();
  assert.equal(back.returnTo, "");
  assert.deepEqual(sent, [["card_added", { from: "elsewhere" }]]);
}

// opened, then saved with mount-safe event resume: cardSaved() NEVER auto-runs the paid action; clicking the button dispatches the event
{
  const sent = [];
  const flow = F.createCardFlow((n, p) => sent.push([n, p]));
  const resume = { label: "Run HVAC now", event: "otp:open-hvac-model", detail: { projectId: "p1", sheetId: "M1.pdf", autoRun: true } };
  const dispatched = [];
  const fakeWindow = { CustomEvent, dispatchEvent(ev) { dispatched.push(ev); return true; } };
  assert.equal(F.isResume(resume), true);
  assert.equal(flow.open("hvac_model", { returnTo: "/projects/p1/canvas", resume }), true);
  const back = flow.cardSaved();
  assert.equal(dispatched.length, 0, "saving a card never auto-runs a paid model");
  assert.deepEqual(back.resume, resume);
  assert.equal(F.dispatchResume(back.resume, fakeWindow), true);
  assert.equal(dispatched.length, 1);
  assert.equal(dispatched[0].type, "otp:open-hvac-model");
  assert.deepEqual(dispatched[0].detail, { projectId: "p1", sheetId: "M1.pdf", autoRun: true });
}

// stale leave-and-reopen token guard: an older closed(token) never cancels a newly opened card flow
{
  const sent = [];
  const flow = F.createCardFlow((n, p) => sent.push([n, p]));
  flow.open("hvac_model");
  const t1 = flow.token();
  assert.ok(t1 > 0);
  assert.equal(flow.closed(t1), true);
  flow.open("add_card_card");
  const t2 = flow.token();
  assert.ok(t2 > t1);
  assert.equal(flow.closed(t1), false, "stale token must not close the new flow");
  assert.equal(flow.isOpen(), true);
  assert.equal(flow.from(), "add_card_card");
}

// analytics never break the flow
{
  const flow = F.createCardFlow(() => { throw new Error("boom"); });
  flow.open("setup");
  assert.equal(flow.cardSaved().returnTo, "");
}

// billing.js & panels: openAddCard opens ADD_CARD_PAGE, card_added is not tied to a timer, resume uses mount-safe events (not stale closures)
import fs from "node:fs";
const billing = fs.readFileSync(path.join(root, "frontend/src/lib/billing.js"), "utf8");
assert.match(billing, /openPortal\(ADD_CARD_PAGE\)/);
assert.doesNotMatch(billing, /cardFormEnded\("card_form_abandoned"\)/, "abandoned is not a timer");
assert.match(billing, /dispatchResume\(resume\)/, "resume runs via mount-safe dispatch on explicit button click");
assert.match(billing, /if \(openSeq !== seq \|\| flow\.token\(\) !== token\) return false;/, "cardFormLeft guards against rapid reopen");
const addCard = fs.readFileSync(path.join(root, "frontend/src/components/AddCardCard.jsx"), "utf8");
assert.doesNotMatch(addCard, /retry: \(\) => refreshNow\(\)/, "no duplicate refreshNow on card save");
const hvacPanel = fs.readFileSync(path.join(root, "frontend/src/components/HvacModelPanel.jsx"), "utf8");
assert.match(hvacPanel, /event:\s*"otp:open-hvac-model"/, "HVAC resume dispatches a mount-safe event");
assert.doesNotMatch(hvacPanel, /resume=\{\{[^}]*run:\s*\(\)\s*=>/, "HVAC resume must not capture an unmounted hook closure");
const floorPanel = fs.readFileSync(path.join(root, "frontend/src/components/FloorModelPanel.jsx"), "utf8");
assert.match(floorPanel, /event:\s*"otp:open-floor-model"/, "Floor resume dispatches a mount-safe event");
assert.doesNotMatch(floorPanel, /resume=\{\{[^}]*run:\s*\(\)\s*=>/, "Floor resume must not capture an unmounted hook closure");
const shelf = fs.readFileSync(path.join(root, "frontend/src/components/market/StackShelf.jsx"), "utf8");
assert.doesNotMatch(shelf, /openPortal\("\/ka\/billing\/"\)/, "every Add a card goes through openAddCard");
const market = fs.readFileSync(path.join(root, "frontend/src/pages/Marketplace.jsx"), "utf8");
assert.match(market, /cardFormLeft\(\)/, "leaving the pane ends the card form");
assert.match(market, /clearTimeout\(leftTimer\);\s*return \(\) => \{ clearTimeout\(leftTimer\); leftTimer = setTimeout\(/,
  "deferred and cancelled on remount: StrictMode's mount, unmount, mount does not end the form");
const addCardSrc = fs.readFileSync(path.join(root, "frontend/src/components/AddCardCard.jsx"), "utf8");
assert.match(addCardSrc, /AskOwnerButton kind=\{kind === "model_run" \? "models" : kind\}/, "the owner is asked with a kind the server knows");

console.log("card flow: ok");
