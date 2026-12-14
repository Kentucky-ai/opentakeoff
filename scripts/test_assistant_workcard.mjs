// Node tests for the assistant's work card (lib/assistantTurns.js workCard / plan events) and the per-frame event
// batcher. The card reports real work only: a server-announced plan, or the tool steps that ran, with counts taken
// from the tools' own links. Run: node scripts/test_assistant_workcard.mjs — exits non-zero on any failure.
import { newTurn, applyEvent, fromStored, workCard, workSummary, cleanPlan, frameBatcher, currentActivity, modelStarting } from "../frontend/src/lib/assistantTurns.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);
const run = (events, t = newTurn({ id: "t1", ask: "Take off the ceilings" })) => events.reduce(applyEvent, t);

console.log("server plan");
{
  const t = run([
    { kind: "plan", goal: "Ceilings on A-201", items: [{ id: "step0", label: "Outline the rooms" }, { id: "step1", label: "Read each room's ceiling" }] },
    { kind: "plan_step", id: "step0", state: "active" },
    { kind: "tool", tool: "floor_takeoff" },
    { kind: "done_tool", tool: "floor_takeoff", ok: true, summary: "12 rooms", link: { kind: "canvas", sheet_id: "a.pdf#2", count: 12 } },
    { kind: "plan_step", id: "step0", state: "done" },
    { kind: "plan_step", id: "step1", state: "active" },
  ]);
  const card = workCard(t);
  ok(card.fromPlan && card.goal === "Ceilings on A-201", "the plan's goal heads the card");
  ok(J(card.items.map((i) => i.state)) === J(["done", "active"]), "plan steps follow plan_step events", J(card.items));
  ok(card.sheets === 1 && card.proposed === 12, "counts come from the tools' links", J(card));
  ok(applyEvent(t, { kind: "plan_step", id: "step1", state: "bogus" }).plan.items[1].state === "active", "unknown states are ignored");
  ok(workSummary(card) === "1 of 2 steps done · 1 sheet · 12 suggestions to review", "summary is counts, not prose", workSummary(card));
  const stored = fromStored({ id: "t1", ask: "x", reply: "done", plan: t.plan, steps: [] });
  ok(J(stored.plan) === J(t.plan), "a reloaded conversation keeps the plan");
}

console.log("no plan: the steps that ran");
{
  const t = run([
    { kind: "tool", tool: "query_table" }, { kind: "done_tool", tool: "query_table", ok: true },
    { kind: "tool", tool: "query_table" }, { kind: "done_tool", tool: "query_table", ok: true },
    { kind: "tool", tool: "propose_rfi" }, { kind: "done_tool", tool: "propose_rfi", ok: true, state: "waiting", link: { kind: "approval", approval_id: "a1", project_id: "p" } },
    { kind: "tool", tool: "open_sheet" },
  ]);
  const card = workCard(t);
  ok(!card.fromPlan && card.items.length === 3, "repeated steps group into one checklist row", J(card.items));
  ok(J(card.items.map((i) => i.state)) === J(["done", "waiting", "active"]), "step states map to checklist states", J(card.items));
  ok(card.waiting === 1 && /waiting for your approval/.test(workSummary(card)), "approvals waiting are counted");
  ok(workSummary(workCard(newTurn({}))) === "", "nothing ran: no summary");
}

console.log("plan hygiene");
ok(cleanPlan({ items: [{ id: "a" }, { id: "b", label: "B", state: "weird" }] }).items[0].state === "pending", "unknown states start pending");
ok(cleanPlan({ goal: "x", items: [] }) === null, "an empty plan is no plan");
ok(typeof newTurn({}).startedAt === "number", "a new turn records when it started (the card's elapsed time)");

console.log("frame batching");
{
  const applied = [], frames = [];
  const b = frameBatcher((evs) => applied.push(evs.map((e) => e.n)), (fn) => frames.push(fn));
  b.push({ n: 1 }); b.push({ n: 2 }); b.push({ n: 3 });
  ok(frames.length === 1 && applied.length === 0, "events wait for the next frame, one frame scheduled");
  frames[0]();
  ok(J(applied) === J([[1, 2, 3]]), "the frame applies them in order, together");
  b.push({ n: 4 }); b.flush();
  ok(J(applied) === J([[1, 2, 3], [4]]), "flush applies what is queued before the final event");
  frames[1]();
  ok(applied.length === 2, "a frame after a flush applies nothing twice");
  const direct = [];
  const nb = frameBatcher((evs) => direct.push(evs.length), null);
  nb.push({}); nb.push({});
  ok(J(direct) === J([1, 1]), "without frames each event applies at once");
}

console.log("model cold start");
{
  const at = (tool, elapsed_s) => currentActivity([{ tool, label: "x", state: "run", elapsed_s }]);
  ok(!modelStarting(at("find_doors", 5)), "a model run under 20 s shows no note");
  ok(modelStarting(at("find_doors", 21)), "a door model run past 20 s says the model is starting");
  ok(modelStarting(at("floor_model_start", 40)), "the room model too");
  ok(!modelStarting(at("floor_takeoff", 90)), "a long run that uses no model shows no note");
  ok(!modelStarting(null), "no activity, no note");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall work card checks passed");
