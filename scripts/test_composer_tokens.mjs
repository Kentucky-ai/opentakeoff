// Node tests for lib/composerTokens.js — the assistant composer's @ mentions and / commands.
// Run: node scripts/test_composer_tokens.mjs — exits non-zero on any failure.
import { tokenAt, commandOptions, mentionOptions, applyPick, mentionsFor, COMMANDS } from "../frontend/src/lib/composerTokens.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

console.log("tokens");
ok(J(tokenAt("/cou")) === J({ kind: "/", query: "cou", start: 0, end: 4 }), "a slash at the start is a command");
ok(tokenAt("what is 1/2") === null, "a slash mid-sentence is not");
ok(J(tokenAt("check @A-2")) === J({ kind: "@", query: "a-2", start: 6, end: 10 }), "an @ word is a mention");
ok(tokenAt("mail me@example.com") === null, "an email address is not a mention");
ok(tokenAt("check @A-2 now", 10)?.query === "a-2", "the caret decides the token");

console.log("options");
ok(commandOptions("rfi")[0].name === "draft-rfi", "commands match by name or title");
ok(commandOptions("").length === Math.min(8, COMMANDS.length), "an empty query lists them");
const sources = { sheets: [{ key: "a.pdf#2", sheet_no: "A-201", title: "First floor plan" }, { key: "a.pdf#3", sheet_no: "E-101", title: "Lighting plan" }],
  schedules: [{ title: "DOOR SCHEDULE", sheet: "a.pdf#4" }], conditions: [{ id: "c1", tag: "CPT-1" }] };
ok(mentionOptions(sources, "a-2")[0].label === "A-201", "sheet number first");
ok(mentionOptions(sources, "door")[0].kind === "schedule", "schedules by title");
ok(mentionOptions(sources, "light")[0].label === "E-101", "sheets by title too");
ok(mentionOptions(sources, "cpt")[0].kind === "condition", "conditions by tag");
ok(mentionOptions(sources, "zzz").length === 0, "no match, no options");

console.log("picking");
{
  const tok = tokenAt("check @a-2", 10);
  const r = applyPick("check @a-2", tok, { label: "A-201" });
  ok(r.text === "check @A-201 " && r.caret === 13, "a mention becomes @label", J(r));
  const s = applyPick("/rfi", tokenAt("/rfi"), COMMANDS.find((c) => c.name === "draft-rfi"));
  ok(s.text.startsWith("Draft an RFI") && s.caret === s.text.length, "a command expands to editable words");
  const sched = applyPick("look at @do", tokenAt("look at @do"), { label: "DOOR SCHEDULE" });
  ok(sched.text === "look at @DOOR-SCHEDULE ", "spaces become dashes so the mention stays one word");
}

console.log("what rides with the message");
{
  const picked = [{ kind: "sheet", id: "a.pdf#2", label: "A-201" }, { kind: "schedule", id: "a.pdf#4|DOOR SCHEDULE", label: "DOOR SCHEDULE", sheet: "a.pdf#4" },
    { kind: "sheet", id: "a.pdf#2", label: "A-201" }, { kind: "condition", id: "c1", label: "CPT-1" }];
  const m = mentionsFor("compare @A-201 with @DOOR-SCHEDULE", picked);
  ok(J(m.map((x) => x.kind)) === J(["sheet", "schedule"]), "only mentions still in the text, once each", J(m));
  ok(m[1].sheet_id === "a.pdf#4", "a schedule carries its sheet");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall composer token checks passed");
