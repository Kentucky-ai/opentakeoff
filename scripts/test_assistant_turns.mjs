// Node tests for lib/assistantTurns.js — how the live feed becomes a turn in the
// Assistant panel: streamed words, the step trace, links, stop and errors.
// Run: node scripts/test_assistant_turns.mjs   — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import {
  newTurn, applyEvent, stopTurn, fromStored, turnLinks, canvasHref, downloadPath, historyFrom, errorView, stepLabel,
  stripNext, cleanChips, groupSteps, currentActivity, isDeferred, pluralLabel, parseView, projectHref, PROJECT_WRITES, STEP, wroteProject,
} from "../frontend/src/lib/assistantTurns.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);
const run = (evs, t = newTurn({ ask: "take off A-101" })) => evs.reduce(applyEvent, t);

console.log("the live feed");
{
  const t = run([
    { kind: "start", turn_id: "t_1" },
    { kind: "thinking", turn: 0 },
    { kind: "delta", text: "Looking at " }, { kind: "delta", text: "the sheet." },
    { kind: "say", text: "Looking at the sheet." },
    { kind: "tool", tool: "detect_rooms" },
  ]);
  ok(t.id === "t_1", "start names the turn");
  ok(t.draft === "" && t.steps[0].said === "Looking at the sheet.", "streamed words between tools become a trace line");
  ok(t.steps[1].state === "run" && t.steps[1].label === "Finding rooms", "a running step in plain words");
  const t2 = run([
    { kind: "done_tool", tool: "detect_rooms", ok: true, summary: "6 proposed", link: { kind: "canvas", count: 6, sheet_id: "A.pdf#2" } },
    { kind: "thinking", turn: 1 }, { kind: "delta", text: "6 rooms **proposed**" },
  ], t);
  ok(t2.steps[1].state === "ok" && t2.steps[1].link.count === 6, "done_tool settles the step with its link");
  ok(t2.draft === "6 rooms **proposed**" && t2.status === "running", "the answer streams as a draft");
  const t3 = applyEvent(t2, { kind: "final", reply: "6 rooms proposed — review them on the canvas." });
  ok(t3.status === "done" && t3.reply.startsWith("6 rooms") && t3.draft === "", "final settles the answer");
  ok(t === run([], t), "unknown/empty events leave the turn alone");
  ok(t2.steps !== t.steps, "events never mutate the previous turn");
}

console.log("stop + errors");
{
  const live = run([{ kind: "tool", tool: "propose_takeoff" }, { kind: "delta", text: "partial" }]);
  const s = stopTurn(live);
  ok(s.status === "stopped" && s.steps[0].state === "stopped", "stop settles running steps");
  const e = applyEvent(live, { kind: "error", code: "rate_limited", message: "slow down" });
  ok(e.status === "error" && e.error.code === "rate_limited" && e.steps[0].state === "fail", "error carries the code");
  ok(errorView(e.error).retry === true && errorView({ code: "key_rejected" }).settings === true, "error views know their action");
  {
    const nk = errorView({ code: "no_key", message: "No AI key configured." });
    ok(nk.addModels === true && nk.title === "Add Kentucky AI models" && !/ai key/i.test(nk.body), "no_key asks for Kentucky AI models, never a key", J(nk));
    const rj = errorView({ code: "key_rejected" }), rl = errorView({ code: "rate_limited" });
    ok(/Kentucky AI/.test(rj.title + rj.body) && /Kentucky AI account/.test(rl.body) && !/ai key|anthropic/i.test(rj.body + rl.body), "refused and rate-limited talk about the Kentucky AI account");
  }
  {
    // full stack 2026-11-21: a 400 from Kentucky AI (a drawing image sent to text-only DeepSeek) read "Couldn't reach"
    const rr = errorView({ code: "request_refused", message: "Kentucky AI refused this request (400). No tools from this response ran; anything done before it is saved. Try asking it differently or with another model." });
    ok(rr.title === "The AI service refused this request" && !/reach/i.test(rr.title + rr.body) && /\(400\)/.test(rr.body), "a refused request says refused, with the server's sentence", J(rr));
    const uc = errorView({ code: "unsupported_capability", message: "The model deepseek-chat reads text only, and this step returned a drawing image; no model request was sent." });
    ok(!/file/i.test(uc.title) && /deepseek-chat reads text only/.test(uc.detail || ""), "a text-only model's image refusal names the model", J(uc));
  }
  ok(errorView({ code: "weird" }).title === "Something went wrong", "unknown codes fall back");
  const fs = applyEvent(live, { kind: "final", reply: "", stopped: true });
  ok(fs.status === "stopped", "a server-confirmed stop");
}

console.log("links");
{
  const handoff={kind:'workflow_review',project_id:'p1',workflow_id:'w1',workflow_revision:1};
  const links=turnLinks({steps:[{link:handoff},{link:handoff},{link:{...handoff,workflow_revision:2}}]});
  ok(links.length===2 && links[1].workflow_revision===2,'workflow reviews dedupe by project, workflow and revision');
  ok(!PROJECT_WRITES.has('review_saved_workflow'),'a workflow handoff is not a project write');
}
{
  const t = { steps: [
    { tool: "propose_takeoff", link: { kind: "canvas", count: 2, sheet_id: "A.pdf" } },
    { tool: "propose_takeoff", link: { kind: "canvas", count: 3, sheet_id: "A.pdf" } },
    { tool: "export_bidsheet", link: { kind: "download", path: "/api/projects/p1/bidsheet", filename: "B.xlsx" } },
  ] };
  const links = turnLinks(t);
  ok(links.length === 2 && links[0].count === 5, "proposals on one sheet add up", J(links));
  ok(canvasHref("p1", "plans.pdf#3") === "/projects/p1/canvas?sheet=plans.pdf%233", "canvas link encodes the sheet key");
  ok(downloadPath("/api/projects/p1/exports/takeoff.xlsx?prices=cost") === "/projects/p1/exports/takeoff.xlsx?prices=cost", "export filename extensions are valid UI download paths");
  for (const path of ["/api/projects/p1/../secrets", "/api/projects/p1/exports/../../secrets", "/api/projects/p1/exports/%2e%2e/secrets", "/api/projects/p1//exports/a.xlsx", "https://evil.test/api/projects/p1/a.xlsx"]) ok(downloadPath(path) === "", "traversal and foreign downloads refused: " + path);
  ok(downloadPath("/api/projects/p1/proposal?format=pdf") === "/projects/p1/proposal?format=pdf", "download path for the authed helper");
  ok(downloadPath("https://evil.test/x") === "" && downloadPath("/api/../secrets") === "", "anything else is refused");
}

console.log("stored conversations");
{
  const indexed = parseView({ mode: "index", state: "done" });
  ok(indexed.title === "Documents indexed" && !indexed.detail.includes("finish schedule"), "indexed source does not claim extracted trade scope");
  const t = fromStored({ id: "t9", ask: "hi", reply: "hello", steps: [{ tool: "list_rfis", state: "ok" }, { said: "x" }] });
  ok(t.status === "done" && t.steps[0].label === "Checking the RFIs" && t.steps[1].said === "x", "stored turn → panel turn");
  ok(fromStored({ ask: "a", error: "e", error_code: "overloaded" }).error.code === "overloaded", "a stored failure keeps its code");
  const h = historyFrom([{ status: "done", ask: "a", reply: "ra" }, { status: "stopped", ask: "b", reply: "partial" }]);
  ok(J(h) === J([{ role: "user", content: "a" }, { role: "assistant", content: "ra" }]), "only finished turns are replayed");
  ok(stepLabel("brand_new_tool") === "brand new tool", "unknown tools read as words");
}

console.log("next-step chips");
{
  const waiting = run([{ kind: "tool", tool: "start_parse" }, { kind: "done_tool", tool: "start_parse", ok: false,
    state: "waiting", link: { kind: "approval", project_id: "fixture", approval_id: "approval_one" } },
    { kind: "final", reply: "Review the request." }]);
  ok(waiting.steps[0].state === "waiting", "pending approval stays waiting through the final event");
  ok(fromStored({ steps: waiting.steps }).steps[0].state === "waiting", "saved approval retains its waiting state");
}
{
  ok(stripNext("Saved your plans.\n[[next: Read them now | Not yet]]") === "Saved your plans.", "the closing line is cut");
  ok(stripNext("Saved.\n[[next: Read th") === "Saved.", "a half-streamed line is hidden too");
  ok(stripNext("Saved.\n[[") === "Saved." && stripNext("Saved. [") === "Saved.", "so is a bare bracket prefix at the end");
  ok(stripNext("rooms[0] and [1]") === "rooms[0] and [1]", "ordinary brackets stay");
  const t = run([{ kind: "delta", text: "Done." }, { kind: "delta", text: "\n[[next: A | B" }]);
  ok(t.draft === "Done.", "the draft never shows the raw line", J(t.draft));
  const f = applyEvent(t, { kind: "final", reply: "Done.", suggestions: ["Read the plans", " ", "Not yet", "c", "d"] });
  ok(J(f.suggestions) === J(["Read the plans", "Not yet", "c"]), "chips: trimmed, blanks dropped, at most 3", J(f.suggestions));
  ok(applyEvent(t, { kind: "final", reply: "x", stopped: true, suggestions: ["a"] }).suggestions.length === 0, "a stopped turn offers none");
  ok(J(cleanChips(null)) === "[]", "no chips is an empty list");
  ok(fromStored({ ask: "a", reply: "r\n[[next: z]]", suggestions: ["Go"] }).reply === "r" && fromStored({ suggestions: ["Go"] }).suggestions[0] === "Go", "stored turns keep their chips");
}

console.log("workspace links + long jobs");
{
  const t = { steps: [
    { tool: "create_project", link: { kind: "project", project_id: "p1", name: "Sample Office Building" } },
    { tool: "start_parse", link: { kind: "parse", project_id: "p1" } },
    { tool: "start_parse", link: { kind: "parse", project_id: "p1" } },
  ] };
  const links = turnLinks(t);
  ok(links.length === 2 && links[0].kind === "project" && links[1].kind === "parse", "a project link and one parse card", J(links));
  ok(projectHref("a b") === "/projects/a%20b" && projectHref("") === "", "project href");
  ok(parseView({ state: "running", message: "page 3 of 12" }).detail === "page 3 of 12" && parseView({ state: "running" }).tone === "run", "running card");
  ok(parseView({ state: "done" }).tone === "ok" && parseView({ state: "error", message: "x" }).detail === "x", "done / error cards");
  ok(parseView(undefined).state === "idle" && parseView({ state: "weird" }).state === "idle", "unknown state reads as idle");
  ok(PROJECT_WRITES.has("add_attachments_to_project") && !PROJECT_WRITES.has("get_annotations"), "only writes tell the project page to re-pull");
  // live 2026-10-17: 23 count markers from a pencil tool never reached the open canvas — a tool the
  // server marks `writes` refetches too, a read or a failed step does not
  ok(wroteProject({ kind: "done_tool", tool: "count_takeoff", ok: true, writes: true }), "a pencil tool marked writes refetches");
  ok(wroteProject({ kind: "done_tool", tool: "build_estimate", ok: true }), "a saved write refetches without the flag");
  ok(!wroteProject({ kind: "done_tool", tool: "count_takeoff", ok: false, writes: true }), "a failed step does not");
  ok(!wroteProject({ kind: "done_tool", tool: "get_annotations", ok: true }) && !wroteProject({ kind: "tool", tool: "count_takeoff", writes: true }) && !wroteProject(null),
    "a read, a step still running, or nothing does not");
  for (const n of ["create_project", "open_project", "add_attachments_to_project", "start_parse", "parse_status", "symbol_sweep",
    "propose_symbol_count", "get_wall_model", "list_library", "set_project_library", "preview_estimate_template", "apply_estimate_template"]) {
    ok(STEP[n], `${n} has a plain-words label`);
  }
}

const sourceAndProposals = turnLinks({ steps: [{ link: { kind: "source", sheet_id: "S1" } }, { link: { kind: "canvas", sheet_id: "S1", count: 2 } }] });
const proof={id:'spec-evidence-fixture',project_id:'fictional'};
const withProof=applyEvent(newTurn({id:'proof'}),{kind:'final',reply:'Checked source',specification_evidence:proof,confirmed_spec_instruction_id:'spec-instruction-fixture'});
ok(withProof.specificationEvidence===proof&&withProof.confirmedSpecInstructionId==='spec-instruction-fixture','final keeps server source packet and confirmed instruction reference');
const restoredProof=fromStored({id:'proof',reply:'Checked source',specification_evidence:proof,confirmed_spec_instruction_id:'spec-instruction-fixture'});
ok(restoredProof.specificationEvidence===proof&&restoredProof.confirmedSpecInstructionId==='spec-instruction-fixture','reload preserves confirmation references without deriving them from prose');
ok(sourceAndProposals.length === 2, "reading a source must not hide its later proposals");
ok(sourceAndProposals.find((link) => link.kind === "canvas")?.count === 2, "source reads do not add to proposal counts");

const approvalLinks = turnLinks({ steps: [
  { link: { kind: "approval", project_id: "fixture", approval_id: "approval_one" } },
  { link: { kind: "approval", project_id: "fixture", approval_id: "approval_two" } },
  { link: { kind: "approval", project_id: "fixture", approval_id: "approval_one" } },
  { link: { kind: "canvas", sheet_id: "S1", count: 2 } },
] });
ok(approvalLinks.filter((l) => l.kind === "approval").length === 2, "distinct approval requests remain distinct after reconnect");
ok(approvalLinks.find((l) => l.kind === "canvas").count === 2, "approvals never imply proposed or accepted shapes");
ok(turnLinks(fromStored({ steps: [{ tool: "scope_merge", state: "fail", link: approvalLinks[0] }] }))[0].approval_id === "approval_one",
  "stored approval links preserve the server request ID");

console.log("grouped trace and deferred calls (Office run 410f5c, 2026-10-18)");
{
  const evs = JSON.parse(readFileSync(new URL("./fixtures/assistant_trace_budget_deferred.json", import.meta.url), "utf8"));
  const t = evs.reduce(applyEvent, newTurn({ ask: "x" }));
  const tools = t.steps.filter((s) => s.tool);
  ok(tools.length === 41, "fixture is the 41-step Office turn", String(tools.length));
  ok(tools.filter((s) => s.state === "fail").length === 0, "no step is red: budget refusals are not failures");
  ok(tools.filter((s) => s.state === "deferred").length === 7, "7 deferred (1 deadline + 6 tool budget)");
  const rows = groupSteps(t.steps);
  const gs = rows.filter((r) => r.group && r.tool === "revise_proposal");
  ok(gs.map((r) => r.label).join("|") === "Revising suggestions \u00d715|Revising suggestions \u00d76", "revisions fold into counted lines (a 'Still working' note splits them)", J(gs.map((r) => r.label)));
  ok(gs[0].deferred === 6 && gs.every((r) => r.failed === 0 && r.state === "ok"), "6 deferred inside, 0 failed, none red");
  ok(gs[0].steps.length === 21 && gs[1].steps.length === 6, "each group keeps every individual line");
  ok(rows.length < t.steps.length / 2, `${t.steps.length} lines -> ${rows.length} rows`);
  console.log(`    lines before: ${t.steps.length}, rows after: ${rows.length}`);
  // genuine failure inside a group stays red
  const mixed = groupSteps([{ tool: "a", label: "Reading a sheet", state: "ok" }, { tool: "a", label: "Reading a sheet", state: "fail", summary: "boom" }]);
  ok(mixed.length === 1 && mixed[0].failed === 1 && mixed[0].state === "fail", "a real failure inside a group is counted and red");
  ok(groupSteps([{ tool: "a", label: "A", state: "ok" }, { said: "hi" }, { tool: "a", label: "A", state: "ok" }]).length === 3, "a said-line breaks a group");
  // live 2026-10-19: a floor takeoff that timed out once and then ran showed "×2 · 1 failed" in red
  const retried = groupSteps([{ tool: "floor_takeoff", label: "Taking off the floor", state: "fail", summary: "timed out" }, { tool: "floor_takeoff", label: "Taking off the floor", state: "ok" }]);
  ok(retried.length === 1 && retried[0].state === "ok" && retried[0].failed === 0 && retried[0].steps.length === 2, "a failure the next run of the same call recovered is not red");
  const live = currentActivity([{ tool: "a", label: "Reading a sheet", state: "ok" }, { tool: "floor_takeoff", label: "Taking off the floor", state: "run", elapsed_s: 24 }]);
  ok(live && live.label === "Taking off the floor" && live.elapsed_s === 24, "a running turn shows one line: what it is doing now");
  ok(currentActivity([{ tool: "a", label: "A", state: "ok" }]) === null, "nothing running: no activity line");
  // flag, string fallback, and genuine failures
  ok(isDeferred({ ok: false, deferred: true, summary: "x" }), "structured flag marks deferred");
  ok(isDeferred({ ok: false, summary: "t — not run: tool or operation budget spent; this call did not run" }), "old runs: string fallback");
  ok(!isDeferred({ ok: false, summary: "t — not run: project context changed" }), "other not-run reasons stay failures");
  ok(!isDeferred({ ok: false, summary: "query_table — 502 upstream" }), "a genuine failure is not deferred");
  ok(!isDeferred({ ok: true, deferred: true }), "an ok call is never deferred");
  const old = fromStored({ steps: [{ tool: "revise_proposal", state: "fail", summary: "revise_proposal — not run: execution deadline spent; this operation did not run" }, { tool: "x", state: "fail", summary: "x — 500" }] });
  ok(old.steps[0].state === "deferred" && old.steps[1].state === "fail", "stored old runs re-read as deferred / fail");
  ok(pluralLabel("Revising a proposal") === "Revising proposals" && pluralLabel("Working") === "Working", "plural labels");
}

console.log("no automatic canvas movement or Sources list");
{
  const fs = readFileSync(new URL("../frontend/src/components/assistant/Assistant.jsx", import.meta.url), "utf8");
  const stream = fs.slice(fs.indexOf("assistantApi.stream("), fs.indexOf("patch((t) => applyEvent(t, fin))"));
  ok(!/requestOpenSheet|requestOpenEvidence|onOpenCitation/.test(stream), "the stream handler never moves the canvas");
  const turn = readFileSync(new URL("../frontend/src/components/assistant/Turn.jsx", import.meta.url), "utf8");
  ok(!/as-sources|Sources ·/.test(turn), "Turn renders no Sources list");
}

console.log("company file links");
{
  const imp = { kind: "library_import", intake_id: "a".repeat(32), preview_id: "p1", sheet: "Labor", import_kind: "labor_classes",
                added: 3, changed: 0, unchanged: 0, error_count: 0, can_import: true };
  const asm = { kind: "library_assemblies", intake_id: "a".repeat(32), drafts: [{ index: 0, name: "LVT float" }] };
  const links = turnLinks({ steps: [{ link: imp }, { link: imp }, { link: { ...imp, preview_id: "p2" } }, { link: asm }, { link: asm }] });
  ok(links.filter((l) => l.kind === "library_import").length === 2, "one Import card per staged preview", J(links));
  ok(links.filter((l) => l.kind === "library_assemblies").length === 1, "one card per assembly draft batch");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall assistant turn tests passed");

{
  // A non-canvas link on a sheet, then canvas links on the same sheet: merged without crashing.
  const { turnLinks } = await import('../frontend/src/lib/assistantTurns.js');
  const links = turnLinks({ steps: [
    { link: { kind: 'floor_result', sheet_id: 'A130' } },
    { link: { kind: 'canvas', sheet_id: 'A130', count: 20 } },
    { link: { kind: 'canvas', sheet_id: 'A130', count: 3 } },
  ] });
  const canvas = links.find((l) => l.kind === 'canvas');
  if (!canvas || canvas.count !== 23 || links.length !== 2) throw new Error('turnLinks merge: ' + JSON.stringify(links));
  console.log('turnLinks: an unlisted link kind never collides with the canvas key');
}

{
  // The one-click scale (live 2026-10-19: three fresh jobs stalled at "set the scale first"): offers ride the final
  // event and the stored turn; a "Show the sheet" chip is recognised so it opens the sheet instead of asking the chat.
  const { applyEvent, fromStored, newTurn, cleanOffers, OPEN_SHEET_CHIP } = await import('../frontend/src/lib/assistantTurns.js');
  const offer = { sheet_id: 'a.pdf#13', sheet: 'A110', label: '1/4" = 1\'-0"', why: 'printed under FLOOR PLAN (EAST)' };
  const t = applyEvent(newTurn({ ask: 'take off the floors' }), { kind: 'final', reply: 'Reads 1/4".', scale_offers: [offer, { label: 'x' }] });
  if (t.scaleOffers.length !== 1 || t.scaleOffers[0].sheet !== 'A110') throw new Error('final offers: ' + JSON.stringify(t.scaleOffers));
  if (fromStored({ reply: 'x', scale_offers: [offer] }).scaleOffers[0].label !== offer.label) throw new Error('stored offers');
  if (applyEvent(newTurn({}), { kind: 'final', reply: '', stopped: true, scale_offers: [offer] }).scaleOffers.length) throw new Error('stopped');
  if (cleanOffers(null).length !== 0) throw new Error('cleanOffers(null)');
  if (!OPEN_SHEET_CHIP.test('Show the sheet') || !OPEN_SHEET_CHIP.test('Open the sheets') || OPEN_SHEET_CHIP.test('Scale is set, go ahead'))
    throw new Error('OPEN_SHEET_CHIP');
  console.log('scale offers: carried on final and stored turns; sheet chips open the sheet');
}

{
  // The turn ledger (backend/turn_ledger.py, 2026-11-06): what the turn changed rides the final event and the stored
  // turn, so the panel lists every change, duplicate and undone ask under the reply.
  const { applyEvent, fromStored, newTurn, cleanChanges } = await import('../frontend/src/lib/assistantTurns.js');
  const changes = { changes: [{ text: 'FTB-2 79 -> 159 LF', asked: 'unrequested' }, { text: 'WT-3 new: 388 SF', asked: 'requested' }, { asked: 'x' }],
                    duplicates: [{ label: 'FTB-2', sheet_id: 'a.pdf#3', shape_ids: ['a', 'b'] }],
                    requested: [{ text: 'take WT-1 off A610', status: 'not_done', reason: 'nothing on WT1 changed' }] };
  const t = applyEvent(newTurn({ ask: 'fix four things' }), { kind: 'final', reply: 'Done.', changes });
  if (t.ledger.changes.length !== 2 || t.ledger.changes[0].asked !== 'unrequested') throw new Error('final ledger: ' + JSON.stringify(t.ledger));
  if (t.ledger.duplicates[0].shapes !== 2 || t.ledger.requested[0].status !== 'not_done') throw new Error('ledger parts');
  if (fromStored({ reply: 'x', changes }).ledger.changes[1].text !== 'WT-3 new: 388 SF') throw new Error('stored ledger');
  if (cleanChanges(null) !== null || cleanChanges({ changes: [] }) !== null) throw new Error('empty ledger');
  console.log('turn ledger: carried on final and stored turns');
}
