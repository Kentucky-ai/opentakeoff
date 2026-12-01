// node scripts/test_agent_activity_chip.mjs — the canvas says who is working while an agent's writes land.
import assert from "node:assert/strict";
import { activityText } from "../frontend/src/lib/agentActivity.js";
let n = 0;
assert.equal(activityText({ active: false }), ""); n++;
assert.equal(activityText({ active: true, connector: "Your AI agent", doing: "placing shapes", sheet_id: "H1.1.pdf" }, () => "H1.1"),
  "Your AI agent is working: placing shapes on H1.1"); n++;
assert.equal(activityText({ active: true, client: "Claude", connector: "Your AI agent", doing: "counting" }),
  "Claude (Your AI agent) is working: counting"); n++;
console.log(`test_agent_activity_chip: ${n} assertions passed`);
