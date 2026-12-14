// lib/keepGate.js — which kept or sent sheets rest on an agent's own scale confirmation (#748)?
import assert from "node:assert/strict";
import { agentConfirmedSheets, agentConfirmedNote, isAgentConfirmed, unconfirmedSheets } from "../frontend/src/lib/keepGate.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const scales = { a: 0.05, b: 0.05, c: 0.05, d: 0.05, e: 0 };
const origins = {
  a: { confirmed: true, actor: "agent", via: "mcp/agent" },   // agent confirmed
  b: { confirmed: true, actor: "Pat" },                       // person confirmed
  c: { confirmed: false, actor: "agent", via: "agent_mcp" },  // agent set, unconfirmed
  d: { confirmed: true, via: "mcp/agent" },                   // agent confirmed, no actor stamped
  e: { confirmed: true, actor: "agent" },                     // no scale on the sheet
};
const shapes = ["a", "a", "b", "c", "d", "e", undefined].map((sheet_id, i) => ({ id: `s${i}`, sheet_id }));

t("agent-confirmed sheets are named once each, person/unconfirmed/unscaled ones are not", () => {
  assert.deepEqual(agentConfirmedSheets(shapes, scales, origins), ["a", "d"]);
});
t("matches the backend rule: confirmed:true and (via mcp/agent or actor agent)", () => {
  assert.equal(isAgentConfirmed(origins.a), true);
  assert.equal(isAgentConfirmed(origins.b), false);
  assert.equal(isAgentConfirmed(origins.c), false);
  assert.equal(isAgentConfirmed(undefined), false);
});
t("does not overlap the unconfirmed gate", () => {
  assert.deepEqual(unconfirmedSheets(shapes, scales, origins), ["c"]);
});
t("note: none, one, several", () => {
  assert.equal(agentConfirmedNote(0), "");
  assert.match(agentConfirmedNote(1), /^1 sheet's scale was confirmed by an agent/);
  assert.match(agentConfirmedNote(3), /^3 sheets' scales were confirmed by an agent/);
});

t("a person carrying an agent confirmation keeps the notice, once per sheet", () => {
  const carried = { confirmed: true, actor: "Reviewer", carried_by: "Reviewer", confirmed_by: "agent", via: "mcp/agent" };
  const many = Array.from({ length: 5000 }, () => ({ sheet_id: "revised" }));
  assert.deepEqual(agentConfirmedSheets(many, { revised: 1 / 18 }, { revised: carried }), ["revised"]);
});
console.log(pass, "passed");
