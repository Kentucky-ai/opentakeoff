// Node tests for lib/sheetLocks.js — sheet claims and hard sheet locks, the pure half (collab coordination).
// Run: node scripts/test_sheet_locks.mjs — exits non-zero on failure.
import {
  sheetKey, lockFor, claimsFor, lockedByOther, myLocks, initials, firstName, heldFor, heldSeconds, lockLine, sheetBadge,
  claimWarning, lockedSheetsTouched, conditionLockedSheets, changedConditionIds, lockedMessage, lockToastUpdate, adoptState, needsHeartbeat,
  heartbeatDelayMs, claimLabel, EMPTY_SHEET_STATE, claimable, lockedKeysChanged, freeOfLocks,
} from "../frontend/src/lib/sheetLocks.js";
import { isLockedError } from "../frontend/src/lib/bidLock.js";

let failed = 0;
const ok = (cond, name, detail = "") => { if (cond) console.log(`  ✓ ${name}`); else { failed++; console.error(`  ✗ ${name} ${detail}`); } };
const eq = (a, b, name) => ok(JSON.stringify(a) === JSON.stringify(b), name, `\n    got  ${JSON.stringify(a)}\n    want ${JSON.stringify(b)}`);

const TERRY = "terry@x", DANA = "dana@x";
const state = {
  enabled: true, me: DANA, heartbeat_seconds: 45,
  locks: [{ sheet_id: "set.pdf#13", holder_id: TERRY, holder_name: "Terry Jordan", held_seconds: 742, requests: [] }],
  claims: [
    { id: "c1", sheet_id: "set.pdf#14", package_id: "wp-dw", package_label: "Drywall", holder_id: TERRY, holder_name: "Terry Jordan" },
    { id: "c2", sheet_id: "set.pdf#14", package_id: "wp-pt", package_label: "Paint", holder_id: DANA, holder_name: "Dana Estimator" },
    { id: "c3", sheet_id: "single.pdf", package_id: "", package_label: "", holder_id: TERRY, holder_name: "Terry Jordan" },
  ],
};

console.log("1. one sheet however it is spelled");
eq(sheetKey("plan.pdf#1"), "plan.pdf", "#1 folds to the file");
eq(sheetKey("plan.pdf#12"), "plan.pdf#12", "#12 stays");
eq(sheetKey(" a.pdf "), "a.pdf", "trimmed");
eq(sheetKey(null), "", "null is empty");
ok(claimsFor(state, "single.pdf#1").length === 1, "a claim on 'single.pdf' answers for 'single.pdf#1'");

console.log("2. who holds what");
ok(lockFor(state, "set.pdf#13")?.holder_name === "Terry Jordan", "the lock is found");
ok(lockFor(state, "set.pdf#99") === null, "no lock elsewhere");
ok(lockedByOther(state, "set.pdf#13"), "locked by Terry is locked for Dana");
ok(!lockedByOther({ ...state, me: TERRY }, "set.pdf#13"), "not for Terry himself");
ok(!lockedByOther(state, "set.pdf#14"), "a claim is not a lock");
eq(myLocks({ ...state, me: TERRY }).map((l) => l.sheet_id), ["set.pdf#13"], "my locks");
ok(needsHeartbeat({ ...state, me: TERRY }) && !needsHeartbeat(state), "only the holder beats");
ok(!needsHeartbeat({ ...state, me: TERRY, enabled: false }), "files mode never beats");
eq(heartbeatDelayMs({ heartbeat_seconds: 45 }), 45000, "server's heartbeat interval");
eq(heartbeatDelayMs({ heartbeat_seconds: 1 }), 10000, "never faster than 10 s");

console.log("3. words");
eq(initials("Terry Jordan"), "TJ", "initials");
eq(initials("cher"), "C", "one name");
eq(initials(""), "?", "nobody");
eq(firstName("  Terry Jordan "), "Terry", "first name");
eq(heldFor(30), "just now", "under a minute");
eq(heldFor(742), "12 min", "minutes");
eq(heldFor(3900), "1 h 05 min", "hours");
eq(lockLine(state.locks[0], DANA), "Locked by Terry · 12 min", "the read-only line");
eq(lockLine(state.locks[0], TERRY), "You have this sheet locked", "the holder's line");
ok(Math.round(heldSeconds(state.locks[0], 10_000 + 60_000, 10_000)) === 802, "the clock runs from the fetch");
eq(claimLabel(state.claims[0]), "Terry — Drywall", "claim label");
eq(claimLabel(state.claims[2]), "Terry", "whole-sheet claim");

console.log("4. badges");
eq(sheetBadge(state, "set.pdf#13").text, "Locked · Terry", "a lock badge");
eq(sheetBadge({ ...state, me: TERRY }, "set.pdf#13").tone, "mine", "my lock is mine");
const both = sheetBadge(state, "set.pdf#14");
eq([both.kind, both.text, both.tone], ["claim", "Terry · Drywall +1", "other"], "another's claim leads; count the rest");
ok(both.title.includes("You are taking off Paint") && both.title.includes("Terry Jordan is taking off Drywall"), "title lists every claim");
eq(sheetBadge({ ...state, me: TERRY }, "single.pdf").text, "You", "my whole-sheet claim");
eq(sheetBadge(state, "nothing.pdf"), null, "no badge");
eq(sheetBadge({ ...state, enabled: false }, "set.pdf#13"), null, "files mode: no badges");

console.log("5. the claim warning is once, and kind about other trades");
const warned = new Set();
ok(/Terry is taking off Drywall here/.test(claimWarning(state, "set.pdf#14", DANA, "wp-dw", warned)), "same trade: warn");
eq(claimWarning(state, "set.pdf#14", DANA, "wp-dw", warned), null, "only once per sheet and claim");
ok(/Your trade is different/.test(claimWarning(state, "set.pdf#14", DANA, "wp-floor", new Set())), "different trade: soft note");
ok(/taking off this sheet/.test(claimWarning(state, "single.pdf#1", DANA, "wp-floor", new Set())), "whole-sheet claim covers every trade");
eq(claimWarning(state, "set.pdf#14", TERRY, "wp-pt", new Set()) !== null, true, "Terry sees Dana's paint claim");
eq(claimWarning({ ...state, claims: [state.claims[1]] }, "set.pdf#14", DANA, "wp-pt", new Set()), null, "my own claim never warns me");

console.log("6. what an edit touches");
const locked = (k) => sheetKey(k) === "set.pdf#13";
const before = [{ id: "a", sheet_id: "set.pdf#13", v: 1 }, { id: "b", sheet_id: "set.pdf#14", v: 1 }];
eq(lockedSheetsTouched(before, before, locked), [], "nothing changed");
eq(lockedSheetsTouched(before, [{ ...before[0], v: 2 }, before[1]], locked), ["set.pdf#13"], "a change on the locked sheet");
eq(lockedSheetsTouched(before, [before[0], { ...before[1], v: 2 }], locked), [], "a change elsewhere");
eq(lockedSheetsTouched(before, [before[1]], locked), ["set.pdf#13"], "a delete on it");
eq(lockedSheetsTouched(before, [...before, { id: "c", sheet_id: "set.pdf#13" }], locked), ["set.pdf#13"], "an add on it");
eq(lockedSheetsTouched(before, [before[0], { ...before[1], sheet_id: "set.pdf#13" }], locked), ["set.pdf#13"], "moving work onto it");
eq(conditionLockedSheets(["c1"], [{ condition_id: "c1", sheet_id: "set.pdf#13" }, { condition_id: "c2", sheet_id: "set.pdf#13" }], locked), ["set.pdf#13"], "a condition used there");
eq(conditionLockedSheets(["c9"], [{ condition_id: "c1", sheet_id: "set.pdf#13" }], locked), [], "a condition not used there");
// per-sheet maps (scales, calibrations, levels): the keys whose value changed
eq(lockedKeysChanged({ "set.pdf#13": 0.05, "set.pdf#14": 0.05 }, { "set.pdf#13": 0.05, "set.pdf#14": 0.1 }, locked), [], "another sheet's scale");
eq(lockedKeysChanged({ "set.pdf#13": 0.05 }, { "set.pdf#13": 0.1 }, locked), ["set.pdf#13"], "the locked sheet's scale");
eq(lockedKeysChanged({}, { "set.pdf#13": { calibration_regions: [] } }, locked), ["set.pdf#13"], "a calibration added on it");
eq(lockedKeysChanged({ "set.pdf#13": "L2" }, {}, locked), ["set.pdf#13"], "its level cleared");
const same = { "set.pdf#13": { a: 1 } };
eq(lockedKeysChanged(same, { "set.pdf#13": { a: 1 } }, locked), [], "an equal value is no change");
// a derived recompute (rescale, heal) leaves a teammate's locked sheet to its holder
const recomputed = freeOfLocks(before, before.map((s) => ({ ...s, v: 9 })), locked);
eq(recomputed.map((s) => s.v), [1, 9], "the locked sheet's shape is left as it was");
ok(recomputed[0] === before[0], "the very same object: no write for it");
eq(lockedSheetsTouched(before, recomputed, locked), [], "so the derived write never reaches the lock");
const c1 = { id: "c1", w: 1 }, c2 = { id: "c2", w: 1 };
eq(changedConditionIds([c1, c2], [c1, { ...c2, w: 2 }]), ["c2"], "changed condition");
eq(changedConditionIds([c1, c2], [c1]), ["c2"], "deleted condition");
eq(changedConditionIds([c1], [c1, { id: "c3" }]), [], "a new condition reaches no sheet");
ok(lockedMessage(state, ["set.pdf#13"], () => "A-201").startsWith("A-201 is locked by Terry Jordan"), "the refusal names the sheet and holder");
// FINAL2 B10: the refusal on screen follows the lock — a new holder is named, a release or a lock that is now yours dismisses it
{
  const shown = { text: lockedMessage(state, ["set.pdf#13"], () => "A-201"), keys: ["set.pdf#13"] };
  eq(lockToastUpdate(shown, state, () => "A-201"), null, "unchanged lock: the toast stands");
  const handed = { ...state, locks: [{ ...state.locks[0], holder_id: "u-sam", holder_name: "Sam Rivera" }] };
  ok(lockToastUpdate(shown, handed, () => "A-201").text.startsWith("A-201 is locked by Sam Rivera"), "a new holder is named");
  eq(lockToastUpdate(shown, { ...state, locks: [] }, () => "A-201"), { text: "" }, "released: dismissed");
  const mine = { ...state, locks: [{ ...state.locks[0], holder_id: DANA, holder_name: "Dana Estimator" }] };
  eq(lockToastUpdate(shown, mine, () => "A-201"), { text: "" }, "now yours: dismissed (never 'locked by you')");
  eq(lockedMessage(mine, ["set.pdf#13"]), "", "your own lock refuses nothing");
  eq(lockToastUpdate(null, state), null, "nothing shown: nothing to do");
}

console.log("7. adopting server state");
const adopted = adoptState(EMPTY_SHEET_STATE, { enabled: true, locks: [{ sheet_id: "x" }], claims: null, me: "m" }, 5);
eq([adopted.enabled, adopted.locks.length, adopted.claims, adopted.me, adopted.fetchedAt], [true, 1, [], "m", 5], "fills gaps, timestamps");
eq(adoptState(adopted, null), adopted, "a bad packet changes nothing");

console.log("8. every trade can be claimed — nothing assumes flooring");
const pkgs = [{ id: "flooring", label: "Flooring", trade: "flooring" }, { id: "general", label: "General", trade: "general" },
  { id: "pkg-roof", label: "Roofing", trade: "roofing" }, { id: "pkg-el", label: "Electrical", trade: "electrical" },
  { id: "pkg-hvac", label: "HVAC", trade: "mechanical" }, { id: "pkg-pl", label: "Plumbing", trade: "plumbing" }];
eq(claimable(pkgs, "pkg-el", []).map((p) => p.label), ["Electrical", "Flooring", "Roofing", "HVAC", "Plumbing"], "all five trades, mine first, no General");
eq(claimable(pkgs, "pkg-el", [{ package_id: "pkg-el" }]).map((p) => p.label), ["Flooring", "Roofing", "HVAC", "Plumbing"], "a trade I claimed here is not offered twice");
const roof = { enabled: true, me: "dana", locks: [], claims: ["Roofing", "Electrical", "HVAC", "Plumbing"].map((label, i) => ({ id: `r${i}`, sheet_id: "set.pdf#15", package_id: `p${i}`, package_label: label, holder_id: i % 2 ? "dana" : "terry", holder_name: i % 2 ? "Dana Estimator" : "Terry Jordan" })) };
ok(sheetBadge(roof, "set.pdf#15").text === "Terry · Roofing +3", "four trades on one roof plan, one badge");
ok(["Roofing", "Electrical", "HVAC", "Plumbing"].every((t) => sheetBadge(roof, "set.pdf#15").title.includes(t)), "the badge title names every trade");
ok(/Terry is taking off HVAC here/.test(claimWarning(roof, "set.pdf#15", "dana", "p2", new Set())), "an HVAC estimator is warned about the HVAC claim");
ok(/Terry has claimed Roofing on this sheet\. Your trade is different/.test(claimWarning(roof, "set.pdf#15", "dana", "p-other", new Set())), "another trade gets the soft note");

console.log("9. a sheet lock is not a locked bid");
ok(!isLockedError({ status: 423, detail: { error: "sheet_locked" } }), "423 sheet_locked is not bid_locked");
ok(isLockedError({ status: 423, detail: { code: "bid_locked" } }), "a real bid lock still is");

console.log("take-over reason on the previous holder's canvas");
{
  // the server stamps the lock with who it was taken from and why (backend collab/team/claims.py _lock_row); adopting the
  // state keeps it, and the banner reads it for the person it was taken from
  const adopted = adoptState(EMPTY_SHEET_STATE, { enabled: true, me: DANA, locks: [{ sheet_id: "set.pdf#15", holder_id: TERRY, holder_name: "Terry Jordan",
    held_seconds: 3, requests: [], taken_over: { from_id: DANA, from_name: "Dana Estimator", reason: "Bid due at 2pm" } }], claims: [] }, 1000);
  eq(lockFor(adopted, "set.pdf#15").taken_over?.reason, "Bid due at 2pm", "the take-over travels with the lock");
  const { readFileSync } = await import("node:fs");
  const src = readFileSync(new URL("../frontend/src/components/SheetCoordination.jsx", import.meta.url), "utf8");
  ok(/lock\.taken_over\?\.from_id && lock\.taken_over\.from_id === me/.test(src) && /"took <0\/> over from you"\} c=\{\[sheetName\]\}/.test(src),
    "the banner tells the previous holder who took the sheet over and why");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nsheet locks ok");
