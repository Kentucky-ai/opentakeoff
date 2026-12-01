// The dock's Conditions button when Door schedules is docked over the Conditions column (frontend/src/lib/dockPanels.js).
import assert from "node:assert/strict";
import { conditionsClick, conditionsShown } from "../frontend/src/lib/dockPanels.js";

// Door schedules docked (a doors project opens it on load): the column is not shown, and Conditions shows it
assert.equal(conditionsShown(true, true), false);
assert.deepEqual(conditionsClick(true, true), { railOpen: true, schedulesOpen: false });
assert.deepEqual(conditionsClick(false, true), { railOpen: true, schedulesOpen: false });
// nothing docked: the button toggles the column as before
assert.equal(conditionsShown(true, false), true);
assert.deepEqual(conditionsClick(true, false), { railOpen: false });
assert.deepEqual(conditionsClick(false, false), { railOpen: true });
console.log("dock panels ok");
