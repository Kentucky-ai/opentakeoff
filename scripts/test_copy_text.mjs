// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
// see THIRD-PARTY-NOTICES.md.
// Copy text from a box or a page (frontend/src/lib/copyText.js): the page's own text layer, in reading order, read on
// demand; the clipboard helpers' contracts ported from the open-source app (web/test/copyTextReceipt.test.ts, 7e3986b).
import test from "node:test";
import assert from "node:assert/strict";
import { regionTokens, copyTextFrom, emptyMessage, deliverCopy, retryCopy, previewOf, makeReceipt, PREVIEW_CHARS } from "../frontend/src/lib/copyText.js";

// a pdf.js page at 2x: the viewport flips y (PDF y up -> image y down) on a 400 pt tall page
const T = [2, 0, 0, -2, 0, 800];
const run = (str, x, y, w, size = 10, extra = {}) => ({ str, transform: [size, 0, 0, size, x, y], width: w, height: size, ...extra });
const content = { items: [
  run("GENERAL", 50, 350, 40), run("NOTES", 95, 350, 30),            // top line
  run("1.", 50, 335, 8), run("VERIFY", 62, 335, 34), run("ALL", 100, 335, 16), run("DIMENSIONS", 120, 335, 55),
  run("2.", 50, 320, 8), run("SEE", 62, 320, 18), run("SPEC", 84, 320, 22),
  run("12'-0\"", 300, 100, 25, 8, { transform: [0, 8, -8, 0, 300, 100] }),   // a vertical dimension string
  run("   ", 10, 10, 5),
] };

test("a box copies its runs in reading order, lines top to bottom", () => {
  const out = copyTextFrom(content, T, { x0: 90, y0: 80, x1: 400, y1: 170 });   // the three note lines, in image px
  assert.equal(out.text, "GENERAL NOTES\n1. VERIFY ALL DIMENSIONS\n2. SEE SPEC");
  assert.equal(out.lineCount, 3);
  assert.equal(out.scope, "box");
});

test("the whole page: rotated runs are left out and counted, never mangled into a line", () => {
  const out = copyTextFrom(content, T, null);
  assert.equal(out.text, "GENERAL NOTES\n1. VERIFY ALL DIMENSIONS\n2. SEE SPEC");
  assert.equal(out.skipped, 1);
  assert.equal(out.scope, "page");
});

test("tokens carry the baseline in rendered px and the run's width", () => {
  const [t] = regionTokens({ items: [run("A", 50, 350, 10)] }, T, null);
  assert.deepEqual(t, { str: "A", x: 100, y: 100, h: 20, w: 20, ang: 0 });
  assert.equal(regionTokens(content, T, { x0: 0, y0: 0, x1: 10, y1: 10 }).length, 0);
});

test("an empty box says why: rotated only, no text there, or no text layer at all (a scan)", () => {
  const rotated = copyTextFrom(content, T, { x0: 580, y0: 580, x1: 620, y1: 620 });
  assert.equal(rotated.text, "");
  assert.match(emptyMessage(rotated, true), /rotated/);
  assert.equal(emptyMessage({ scope: "box", skipped: 0 }, true), "No text in that box.");
  assert.match(emptyMessage({ scope: "page", skipped: 0 }, false), /no text layer/);
});

test("clipboard: a refusal or a missing clipboard is false, never a throw; the retry selects then execCommand", async () => {
  assert.equal(await deliverCopy("x", { writeText: async () => {} }), true);
  assert.equal(await deliverCopy("x", { writeText: async () => { throw new Error("denied"); } }), false);
  assert.equal(await deliverCopy("x", { writeText: () => { throw new Error("sync"); } }), false);
  assert.equal(await deliverCopy("x", undefined), false);
  const calls = [];
  assert.equal(await retryCopy("x", { clipboard: null, select: () => calls.push("select"), execCopy: () => { calls.push("exec"); return true; } }), true);
  assert.deepEqual(calls, ["select", "exec"]);
  assert.equal(await retryCopy("x", { clipboard: null, select: () => {}, execCopy: () => { throw new Error("no"); } }), false);
});

test("receipt: a preview, the reader, the scope and the sheet it came from", () => {
  const long = "x".repeat(PREVIEW_CHARS + 5);
  assert.equal(previewOf(long).length, PREVIEW_CHARS + 1);
  const r = makeReceipt({ text: "A\nB", lineCount: 2, skipped: 1, scope: "box" }, { failed: false, key: "plan.pdf#2" });
  assert.deepEqual(r, { text: "A\nB", lineCount: 2, preview: "A\nB", reader: "Text layer", skipped: 1, failed: false, scope: "box", key: "plan.pdf#2" });
});
