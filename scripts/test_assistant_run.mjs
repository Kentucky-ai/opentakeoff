// Node tests for the AI takeoff run's pure half (lib/assistantRun.js), the panel's memory (lib/assistantMemory.js) and
// the chat's plain words (lib/assistantTurns.js, lib/assistantMarkdown.js): progress in plain stages and per sheet,
// unfinished steps never ticked, the quantity table with live kept / suggested, the launcher's sheet scope, next steps
// as app actions, one question counter, errors without raw exception text, answered questions remembered.
// Run: node scripts/test_assistant_run.mjs — exits non-zero on any failure.
import {
  conditionRows, finishNote, fmtQty, launchScope, launcherRequest, nextAction, openLauncher, openItems, plainError, questionTally, runProgress,
} from "../frontend/src/lib/assistantRun.js";
import { answeredChoice, displayLabel, preparedLabel, rememberAnswer, rememberLabel } from "../frontend/src/lib/assistantMemory.js";
import { applyEvent, cleanQuestion, errorView, fromStored, newTurn, plainSummary, sheetLine, STEP } from "../frontend/src/lib/assistantTurns.js";
import { splitSheetRefs } from "../frontend/src/lib/assistantMarkdown.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

const STAGES = ["sheets", "scale", "scope", "measure", "assign", "quantities", "reconcile", "propose"];
const run = (state, stages, sheet_states, extra = {}) => ({
  id: "ait_000000000001", label: "Floor finishes", state, sheets: [{ sheet_id: "set.pdf#2", label: "A101" }, { sheet_id: "set.pdf#3", label: "A102" }],
  stages: STAGES.map((name, i) => ({ name, label: name, state: stages[i] || "pending" })), sheet_states, ...extra });

console.log("progress");
{
  const p = runProgress(run("running", ["done", "done", "done", "active"], { "set.pdf#2": "measured", "set.pdf#3": "queued" }));
  ok(p.line === "A101 measured · A102 queued", "a state per sheet, in words", p.line);
  ok(!p.finished && p.title === "measure" && p.tone === "run", "the active stage titles the card");
  const s = runProgress(run("stopped", ["done", "done", "done", "unknown", "unknown"], { "set.pdf#2": "unknown", "set.pdf#3": "unknown" }));
  ok(s.finished && s.stages[3].word === "not confirmed" && s.tone === "bad", "a stage the run never confirmed reads not confirmed");
  ok(runProgress(run("needs_scale", ["done", "waiting"], { "set.pdf#2": "needs scale" })).sheets[0].word === "needs a scale", "a sheet without scale says so");
  ok(runProgress(null) === null, "no run, no progress");
}

console.log("a step whose finish never arrived is not ✓");
{
  const t = [{ kind: "tool", tool: "run_takeoff" }, { kind: "final", reply: "done" }].reduce(applyEvent, newTurn({ ask: "x" }));
  ok(t.steps[0].state === "unknown", "final marks it unknown, not ok", t.steps[0].state);
  ok(fromStored({ reply: "x", steps: [{ tool: "run_takeoff", state: "run" }] }).steps[0].state === "unknown", "a reloaded turn too");
  const r = [{ kind: "tool", tool: "x" }, { kind: "reconnecting" }].reduce(applyEvent, newTurn());
  ok(r.reconnecting === true && applyEvent(r, { kind: "recovered_run" }).reconnecting === false, "reconnecting shows until the run answers");
  ok(STEP.run_takeoff === "Running the AI takeoff" && !/\b(procedure|pencil|record|candidate)s?\b/i.test(Object.values(STEP).join(" ")), "step labels in plain words");
}

console.log("result card");
{
  const card = { conditions: [{ code: "CPT-1", unit: "SF", qty: 1240, condition_id: "c1", items: 4 }, { code: "RB-1", what: "base", unit: "LF", qty: 118 }],
                 open_items: [{ id: "o1", kind: "transition" }, { id: "q1", kind: "question" }] };
  const rows = conditionRows(card, [{ condition_id: "c1", tag: "CPT-1", unit: "SF", kept: 300, suggested: 940, kept_n: 1, suggested_n: 3 },
                                    { condition_id: "c9", tag: "rb-1", unit: "LF", kept: 0, suggested: 118 }]);
  ok(rows[0].qty === 1240 && rows[0].kept === 300 && rows[0].suggested === 940, "the run's number, the canvas's kept / suggested");
  ok(rows[1].code === "RB-1 (base)" && rows[1].suggested === 118, "matched by tag when the condition id differs", J(rows[1]));
  ok(conditionRows(card, null)[0].kept === null, "no tally yet: kept is unknown, not zero");
  ok(J(openItems(card).map((i) => i.id)) === J(["q1", "o1"]), "questions first");
  ok(fmtQty(1239.6, "SF") === "1,240" && fmtQty(3.25, "LF") === "3.3" && fmtQty(2, "EA") === "2", "quantities as the run reports them");
  ok(nextAction({ action: "confirm_scale", button: "Use 1/8\"", sheet_id: "s", scale: "1/8\"" }).kind === "confirm_scale", "a next step is an app action");
  ok(nextAction({ action: "send_chat_message" }) === null, "an unknown action is not a button");
}

console.log("launcher scope");
{
  const trade = { trade: "floors", sheets: [{ sheet_id: "set.pdf#1", label: "A100" }, { sheet_id: "set.pdf#2", label: "A101" }] };
  ok(launchScope(trade, "sheet", { screenSheet: "set.pdf#2" }).sheets[0].label === "A101", "this sheet");
  const off = launchScope(trade, "sheet", { screenSheet: "other.pdf" });
  ok(off.mode === "all" && off.ok && off.count === 2 && off.fellBack && !off.why, "a sheet on screen that is not for the trade falls back to all its sheets (never 0 sheets)", J(off));
  ok(launchScope(trade, "pick", { picked: ["set.pdf#1"] }).count === 1 && !launchScope(trade, "pick", { picked: [] }).ok, "pick sheets");
  ok(launchScope(trade, "all").count === 2, "all of them");
  const job = launchScope({ ...trade, job_wide: true }, "sheet", { screenSheet: "set.pdf#2" });
  ok(job.mode === "all" && J(job.options) === J(["all"]), "a job-wide trade only offers the whole set");
  const many = launchScope({ trade: "x", sheets: Array.from({ length: 15 }, (_, i) => ({ sheet_id: `s${i}` })) }, "all", { max: 12 });
  ok(many.count === 12 && many.over === 3, "one run takes at most 12 sheets and says how many are left");
  ok(J(launcherRequest("?ai_takeoff=1&ai_trade=floors&ai_sheets=a,b&ai_start=1")) === J({ trade: "floors", sheets: ["a", "b"], autostart: true, runId: "", approve: null }), "a canvas link prefills it");
  {
    // the chat card's "Run it: $1.00" with no launcher on screen: the canvas link carries the OK and its cap
    const href = openLauncher({ projectId: "p", trade: "framing", sheets: ["a.pdf#7"], autostart: true, approve: { models_ok: true, max_usd: 1 } });
    const req = launcherRequest(href.split("?")[1]);
    ok(J(req.approve) === J({ models_ok: true, max_usd: 1 }) && req.autostart, "the approval survives the fallback", href);
    ok(launcherRequest(openLauncher({ projectId: "p", trade: "framing", sheets: ["a"], autostart: true }).split("?")[1]).approve === null,
       "no approval, none invented");
  }
  {
    // a run waiting for the paid-read OK is finished (its card offers "Run it: $X"), never a run with a Stop button
    const p = runProgress({ state: "needs_model_ok", stages: [{ name: "match", label: "Matching", state: "active" }], sheets: [] });
    ok(p.finished && p.tone === "warn" && p.title === "Waiting for your OK", "needs_model_ok is waiting, not running", J(p));
  }
  ok(launcherRequest("?sheet=a") === null && launcherRequest("?ai_run=ait_1").runId === "ait_1", "the bell opens a run");
}

console.log("one question counter");
{
  const qs = [{ id: "a", status: "open" }, { id: "b", status: "decided" }, { id: "c", status: "open" }];
  ok(questionTally(qs, ["a", "b"]).open === 1 && questionTally(qs, ["a", "b"]).label === "1 question open · 1 answered", "a run's questions");
  ok(questionTally(qs).open === 2, "the project's");
}

console.log("errors and copy");
{
  ok(plainError(new TypeError("Cannot read properties of undefined (reading 'count')")) === "Something went wrong.", "no raw TypeError");
  ok(plainError(new Error("Choose at least one sheet.")) === "Choose at least one sheet.", "a sentence for people stays");
  ok(errorView({ code: "error", message: "TypeError: x is not a function" }).body.startsWith("The assistant couldn't finish"), "the friendly body wins over a raw message");
  ok(errorView({ code: "network", message: "the connection dropped" }).body.includes("on the canvas"), "network keeps its reassurance");
  ok(errorView({ code: "run_interrupted" }).review === true && errorView({ code: "run_interrupted" }).retry === undefined, "uncertain work: see what was saved, no blind retry");
  ok(plainSummary("floor_takeoff — 4 proposed as pencil, 31 refused by the server") === "4 suggested, 31 not saved", "a step summary in the product's words");
  ok(plainSummary("run_takeoff — not run: execution deadline spent") === "didn't finish", "engine-speak becomes a plain result");
  ok(sheetLine({ steps: [{ state: "ok", link: { kind: "canvas", sheet_id: "A.pdf#2", count: 3 } }, { state: "run", link: { kind: "open_sheet", sheet_id: "B.pdf" } }] })
     === "A#2 3 suggested · B working", "the sheets a chat run worked on", sheetLine({ steps: [{ state: "ok", link: { kind: "canvas", sheet_id: "A.pdf#2", count: 3 } }, { state: "run", link: { kind: "open_sheet", sheet_id: "B.pdf" } }] }));
  ok(finishNote({ state: "done", label: "Floor finishes", sheets: [{ label: "A101" }], result: { summary: "3 suggestions added for your review" } })
     === "Floor finishes on A101: 3 suggestions added for your review.", "the finish note");
}

console.log("question choices act in the app");
{
  const q = cleanQuestion({ id: "withheld:f:a", text: "2 rooms weren't added.", choices: [{ label: "Show", reply: "r", action: "show_rooms" },
    { label: "Skip", reply: "s", action: "skip" }, { label: "Weird", reply: "w", action: "rm" }], spots: [{ sheet_id: "a", bbox_norm: [0, 0, .1, .1], label: "Room 1" }, { sheet_id: "a" }] });
  ok(J(q.choices.map((c) => c.action || "")) === J(["show_rooms", "skip", ""]), "known actions only");
  ok(q.spots.length === 1 && q.spots[0].label === "Room 1", "spots with a box only");
}

console.log("memory");
{
  const mem = new Map();
  const store = { getItem: (k) => mem.get(k) ?? null, setItem: (k, v) => mem.set(k, v) };
  rememberAnswer(store, "dana", "t1", "q1", "Skip them");
  ok(answeredChoice(store, "dana", "t1", "q1") === "Skip them" && answeredChoice(store, "sam", "t1", "q1") === "", "answered stays answered, per person");
  rememberLabel(store, "dana", "t2", "Review the estimate before bidding");
  ok(displayLabel(store, "dana", "t2") === "Review the estimate before bidding", "a prepared request keeps its label");
  ok(answeredChoice({ getItem: () => { throw new Error("blocked"); } }, "d", "t", "q") === "", "blocked storage is not an error");
  ok(preparedLabel({ context: { record_kind: "estimate_line", record_id: "EL-0004" } }) === "Explain estimate line EL-0004", "label from the context");
  ok(preparedLabel({ context: { library_request_id: "lar_x" } }) === "Help with my library request", "never the internal id");
  ok(preparedLabel({ label: "Mine" }) === "Mine" && preparedLabel({}) === "", "an explicit label wins; none is empty");
}

console.log("sheet numbers open their sheet");
{
  const refs = new Map([["A101", "set.pdf#2"], ["A631", "set.pdf#40"]]);
  const parts = splitSheetRefs("See A631 legend and A101; not A1011 or XA101.", refs);
  ok(J(parts.filter((p) => p.sheet_id).map((p) => p.text)) === J(["A631", "A101"]), "whole tokens only", J(parts));
  ok(parts.map((p) => p.text).join("") === "See A631 legend and A101; not A1011 or XA101.", "the text is unchanged");
  ok(splitSheetRefs("no refs", null).length === 1, "no map, plain text");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nassistant run: all passed");
