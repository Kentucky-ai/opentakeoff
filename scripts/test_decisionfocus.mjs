// Node tests for lib/decisionFocus.js — Decisions evidence → canvas: the
// ?focus= link round trip, the zoom-to-box transform, and the evidence
// thumbnail's crop + highlight placement.
// Run: node scripts/test_decisionfocus.mjs   — exits non-zero on any failure.
import {
  normBox, isLocatable, questionSpots, encodeFocus, decodeFocus, focusHref,
  fitBoxTransform, cropAround, boxInCrop, cropImageUrl,
} from "../frontend/src/lib/decisionFocus.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const near = (a, b, eps = 1e-6) => Math.abs(a - b) <= eps;

const SHEET = "Medical-Office-Div9.pdf#3";
const Q = {
  id: "Q-abc", title: "LV-1 quantity — measured vs the architect's schedule",
  citations: [{ sheet_id: SHEET, sheet_label: "A100a", bbox_norm: [0.7, 0.1, 0.95, 0.3], ref: "Floor Finish Area Schedule" }],
  options: [
    { key: "A", label: "Measured", citations: [{ sheet_id: SHEET, bbox_norm: [0.1, 0.2, 0.4, 0.5], highlights: [[0.12, 0.22, 0.2, 0.25]] }] },
    { key: "B", label: "Schedule", citations: [{ ref: "09 6519 §2.3" }] },          // spec only — not a spot
    { key: "C", label: "Allowance", citations: [] },
  ],
};

console.log("1. normBox / isLocatable");
{
  ok(JSON.stringify(normBox([0.5, 0.6, 0.1, 0.2])) === "[0.1,0.2,0.5,0.6]", "orders corners");
  ok(JSON.stringify(normBox([[0.1, 0.2], [0.3, 0.4]])) === "[0.1,0.2,0.3,0.4]", "accepts the canvas rect pair");
  ok(JSON.stringify(normBox([-1, 0, 2, 0.5])) === "[0,0,1,0.5]", "clamps to the page");
  ok(normBox([0.1, 0.1, 0.1, 0.4]) === null, "zero width is not a box");
  ok(normBox([0, 0, NaN, 1]) === null && normBox("x") === null && normBox(null) === null, "garbage is null, never a throw");
  ok(isLocatable(Q.citations[0]) && !isLocatable({ ref: "spec" }) && !isLocatable({ sheet_id: SHEET }), "locatable = sheet AND region");
}

console.log("2. questionSpots — question-level first, then by option; spec-only citations skipped");
{
  const s = questionSpots(Q);
  ok(s.length === 2, "two locatable spots", JSON.stringify(s));
  ok(s[0].opt === "" && s[0].label === "A100a", "question evidence leads");
  ok(s[1].opt === "A" && s[1].hl.length === 1, "option A's spot carries its highlight");
  ok(questionSpots({}).length === 0 && questionSpots(null).length === 0, "empty question → no spots");
}

console.log("3. ?focus= round trip");
{
  const enc = encodeFocus({ q: Q.id, n: 3, title: Q.title, spots: questionSpots(Q), i: 1 });
  ok(/^[A-Za-z0-9_-]+$/.test(enc), "URL-safe (base64url, no padding)");
  const d = decodeFocus(enc);
  ok(d && d.q === "Q-abc" && d.n === 3 && d.i === 1, "question id, number and open spot survive");
  ok(d.title === Q.title, "non-ASCII title (em dash, apostrophe) survives");
  ok(d.spots[1].sheet_id === SHEET && JSON.stringify(d.spots[1].box) === "[0.1,0.2,0.4,0.5]", "spot box survives");
  ok(JSON.stringify(d.spots[1].hl) === "[[0.12,0.22,0.2,0.25]]", "highlights survive");
  ok(decodeFocus("not-base64!!") === null && decodeFocus("") === null && decodeFocus(null) === null, "malformed → null (plain canvas)");
  const bad = encodeFocus({ q: "x", spots: [{ sheet_id: SHEET, box: [0.1, 0.1, 0.2, 0.2] }], i: 99 });
  ok(decodeFocus(bad).i === 0, "out-of-range spot index clamps");
  const href = focusHref("medical-office-1001", Q, 3, 1);
  ok(href.startsWith("/projects/medical-office-1001/canvas?focus="), "focusHref points at the canvas route", href);
  ok(decodeFocus(new URL("http://x" + href).searchParams.get("focus")).i === 1, "focusHref opens the clicked spot");
  ok(focusHref("p", { id: "q", options: [{ key: "A", citations: [{ ref: "spec" }] }] }, 1) === "", "nothing locatable → no link");
}

console.log("4. fitBoxTransform — the box, padded, centered and fitted in the viewport");
{
  const img = { w: 4000, h: 3000 };
  const t = fitBoxTransform([0.25, 0.25, 0.5, 0.5], img, 0, 1000, 800, { pad: 0, margin: 0 });
  // box = 1000 × 750 px of image → fits 1000×800 at scale 1 (width-bound)
  ok(t && near(t.scale, 1), "scale fits the box", JSON.stringify(t));
  const cx = 0.375 * 4000, cy = 0.375 * 3000;
  ok(near(t.x + cx * t.scale, 500) && near(t.y + cy * t.scale, 400), "box center lands on the viewport center");
  const t2 = fitBoxTransform([0.25, 0.25, 0.5, 0.5], img, 0, 1000, 800, { pad: 0.5, margin: 0 });
  ok(near(t2.scale, 0.5), "pad 0.5 each side doubles the framed span → half the scale");
  const off = fitBoxTransform([0.25, 0.25, 0.5, 0.5], img, 5000, 1000, 800, { pad: 0, margin: 0 });
  ok(near(off.x, t.x - 5000 * off.scale), "a group panel's xOffset shifts the frame");
  const tiny = fitBoxTransform([0.5, 0.5, 0.5001, 0.5001], img, 0, 1000, 800);
  ok(tiny.scale === 6, "a one-word box clamps at maxScale");
  ok(fitBoxTransform([0, 0, 1, 1], { w: 0, h: 0 }, 0, 100, 100) === null, "unrendered panel → null (wait)");
}

console.log("5. cropAround / boxInCrop — the evidence thumbnail");
{
  const c = cropAround([0.4, 0.4, 0.5, 0.45], { pad: 0.8, minSpan: 0.12 });
  ok(near(c[2] - c[0], 0.26) && near(c[3] - c[1], 0.13), "box + 80% context on each side", JSON.stringify(c));
  const t = cropAround([0.5, 0.5, 0.51, 0.505]);
  ok(near(t[2] - t[0], 0.12) && near(t[3] - t[1], 0.12), "a one-tag box still shows 12% of the page", JSON.stringify(t));
  ok(near((c[0] + c[2]) / 2, 0.45) && near((c[1] + c[3]) / 2, 0.425), "centered on the box");
  const edge = cropAround([0.95, 0.95, 1, 1]);
  ok(edge[2] <= 1 && edge[3] <= 1 && edge[0] >= 0, "slides inside the page at an edge");
  const p = boxInCrop([0.4, 0.4, 0.5, 0.45], c);
  ok(p && near(p.left + p.width / 2, 50, 0.01) && near(p.top + p.height / 2, 50, 0.01), "box sits centered in its own crop", JSON.stringify(p));
  ok(boxInCrop([0.9, 0.9, 0.95, 0.95], [0, 0, 0.5, 0.5]) === null, "a highlight outside the crop draws nothing");
  const url = cropImageUrl("p1", SHEET, [0.1, 0.2, 0.3, 0.4], 640);
  ok(url.includes("/api/projects/p1/canvas/sheet-image?") && url.includes("sheet=Medical-Office-Div9.pdf%233") && url.includes("px=640"), "crop URL hits the sheet-image endpoint", url);
}

// triage 2026-12-02: a find the Models panel showed on the plan is not a Decision ("DECISION · S6B" over a wall)
{
  const fs = await import("node:fs");
  const bar = fs.readFileSync(new URL("../frontend/src/components/DecisionFocus.jsx", import.meta.url), "utf8");
  const canvas = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  const assert = (await import("node:assert/strict")).default;
  assert(/focus\.kind === "Find" \|\| focus\.kind === "Door" \? tx\("On the plan"\)/.test(bar), "a model find is labelled On the plan, not Decision");
  const back = bar.split("\n").find((l) => l.includes("#decisions`}")) || "";
  assert(/focus\.kind !== "Find"/.test(back) && /focus\.kind !== "Door"/.test(back) && /!review/.test(back), "no Decisions ↩ on a model find");
  assert(/if \(selectedIds\.length && \(decisionFocus\?\.kind === "Find" \|\| decisionFocus\?\.kind === "Door"\)\) setDecisionFocus\(null\);/.test(canvas),
    "picking a takeoff on the plan lets go of a find's frame (added walls take the click)");
  console.log("model find focus: ok");
}

console.log(failed ? `\n${failed} FAILED` : "\nall green");
process.exit(failed ? 1 : 0);
