// The Reference pane and the Schedules dock (W21): a Reference pane left open on a project comes back with it (the
// project's saved split view), and opening the Schedules dock beside it at 900 px left the plan about 200 px, less the
// panel bar over it. The plan keeps a usable width: a side-by-side Reference closes when the docked panels leave the
// plan's share of the drawing under REFERENCE_MIN_PLAN, and says so; a stacked one (top / bottom) costs no width.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { REFERENCE_MIN_PLAN, referenceFits, RAIL, SIDEBAR } from "../frontend/src/lib/rightDock.js";

const v = (ratio = 0.6) => ({ orientation: "v", ratio });
assert.equal(referenceFits(900, { schedules: 480 }, v()), false, "900 px with Schedules docked: the plan would get ~214 px");
assert.equal(referenceFits(900, {}, v()), true, "900 px without a docked panel: as before");
assert.equal(referenceFits(1440, { schedules: 480 }, v()), true, "1440 px: room for both");
assert.equal(referenceFits(900, { assistant: 420 }, v()), false, "the Assistant counts as well");
assert.equal(referenceFits(900, { schedules: 480 }, { orientation: "h", ratio: 0.58 }), true, "stacked: no width taken");
assert.equal(referenceFits(900, { schedules: 480 }, null), true, "no Reference open");
const edge = Math.ceil(REFERENCE_MIN_PLAN / 0.5) + 480 + RAIL + SIDEBAR;
assert.equal(referenceFits(edge, { schedules: 480 }, v(0.5)), true, "exactly the minimum fits");
assert.equal(referenceFits(edge - 2, { schedules: 480 }, v(0.5)), false);

const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
assert.match(canvas, /if \(!splitView \|\| referenceFits\(window\.innerWidth, dockedWidths\(\), splitView\)\) return;/, "the canvas checks it when a dock changes");
assert.match(canvas, /window\.addEventListener\("otp:dock-change", check\)/);
assert.match(canvas, /setSplitView\(null\);\s*toast\(tx\("Reference closed to make room for the plan beside the panel\."\)/);
console.log("reference yields to schedules: ok");
