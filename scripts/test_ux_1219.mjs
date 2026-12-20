import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { rotateGeometry } from "../frontend/src/lib/manualEditing.js";
import { DRAW_STYLES } from "../frontend/src/lib/drawStyles.js";
import { trayGroups } from "../frontend/src/lib/toolTray.js";

// 1. rotateGeometry preserves physical aspect ratio on non-square sheets and returns to origin after 4x90°
{
  const dims = { w: 2000, h: 1000 };
  const shape = {
    verts_norm: [[0.4, 0.4], [0.5, 0.4], [0.5, 0.5], [0.4, 0.5]], // 200px wide x 100px tall
    verts_norm_holes: [[[0.42, 0.42], [0.48, 0.42], [0.48, 0.48], [0.42, 0.48]]],
  };
  const bounds = [0.4, 0.4, 0.5, 0.5];
  const r1 = rotateGeometry(shape, bounds, dims, 1);
  const xs = r1.verts_norm.map(([x]) => x * dims.w);
  const ys = r1.verts_norm.map(([, y]) => y * dims.h);
  const wPx = Math.max(...xs) - Math.min(...xs);
  const hPx = Math.max(...ys) - Math.min(...ys);
  assert.ok(Math.abs(wPx - 100) < 1e-6, `rotated width should be 100px, got ${wPx}`);
  assert.ok(Math.abs(hPx - 200) < 1e-6, `rotated height should be 200px, got ${hPx}`);
  assert.equal(r1.verts_norm_holes.length, 1);
  const r4 = rotateGeometry(shape, bounds, dims, 4);
  assert.deepEqual(r4.verts_norm, shape.verts_norm);
}

// 2. Site Glass uses hollow see-through ring reticle (not opaque filled dot)
assert.equal(DRAW_STYLES.siteglass.aimMark, "ring");

// 3. Expanded toolbar groups: schedule in Check & find (not Measure), zone removed
{
  const groups = trayGroups({
    moreItems: [
      { section: "Measure" }, { id: "surface", label: "Vertical surface area" },
      { section: "Check & find" }, { id: "multiSelect", label: "Multi-select" }, { id: "zone", label: "Zone check" },
      { section: "Automate" }, { id: "schedule", label: "Import conditions from a schedule" },
    ],
  });
  const byName = Object.fromEntries(groups);
  assert.deepEqual(byName["Measure"].map((x) => x.id), ["surface"]);
  assert.deepEqual(byName["Check & find"].map((x) => x.id), ["multiSelect", "schedule"]);
}

// 4. No corny ix-scan sweep animation in DecisionFocus / IndexingStage / canvas.css
for (const rel of ["components/DecisionFocus.jsx", "components/IndexingStage.jsx", "styles/canvas.css"]) {
  const txt = readFileSync(new URL(`../frontend/src/${rel}`, import.meta.url), "utf8");
  assert.ok(!txt.includes("ix-scan"), `${rel} must not contain ix-scan animation`);
}

console.log("UX 1219 checks: ok");
