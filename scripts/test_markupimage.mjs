// Image annotations — the pure libs behind OpenTakeoff #346's port (Kevin Murphy):
// markupImage (placed box, capture geometry, corner resize, format gate,
// caption, captures filter), sourceTrace (midpoint, the pending-trace decision,
// the ◎ gate/label), reltime (age buckets, UTC stamp). All total functions —
// every test that feeds garbage asserts a safe value, never a throw.
import assert from "node:assert/strict";
import {
  imagePlacedBox, captureRectToImageGeom, resizeImageFromCorner, clampImageWidth,
  aspectFromDims, pickEmbedFormat, sourceCaption, filterCaptures,
} from "../frontend/src/lib/markupImage.js";
import { rectMidpoint, pendingSourceOutcome, MAX_SOURCE_TRACE_ATTEMPTS, isTraceable, traceLabel } from "../frontend/src/lib/sourceTrace.js";
import { relativeAge, absoluteUtc } from "../frontend/src/lib/reltime.js";

let n = 0;
const test = (name, fn) => { fn(); n++; console.log("ok -", name); };

// ── imagePlacedBox ──────────────────────────────────────────────────────────
test("imagePlacedBox: width-anchored; tall aspect grows height past width", () => {
  assert.deepEqual(imagePlacedBox(0.5, 0.5, 1000), { bw: 500, bh: 250 });
  assert.deepEqual(imagePlacedBox(0.25, 2, 800), { bw: 200, bh: 400 });
});
test("imagePlacedBox: degenerate/non-finite → {0,0}; w clamped to [0.02, 2]", () => {
  for (const [w, a, s] of [[0, 0.5, 1000], [-1, 0.5, 1000], [0.5, 0, 1000], [0.5, -1, 1000], [0.5, 0.5, Infinity], [0.5, 0.5, NaN], [Infinity, 0.5, 1000], [0.5, Infinity, 1000]]) {
    assert.deepEqual(imagePlacedBox(w, a, s), { bw: 0, bh: 0 }, `${w},${a},${s}`);
  }
  assert.deepEqual(imagePlacedBox(50, 1, 1000), { bw: 2000, bh: 2000 });
  assert.deepEqual(imagePlacedBox(0.001, 1, 1000), { bw: 20, bh: 20 });
});

// ── captureRectToImageGeom ──────────────────────────────────────────────────
test("captureRectToImageGeom: rect → {at,w,aspect}; corner-order independent", () => {
  const g = captureRectToImageGeom({ x0: 100, y0: 50, x1: 300, y1: 150 }, 1000, 800);
  assert.equal(g.w, 0.2); assert.equal(g.aspect, 0.5); assert.deepEqual(g.at, [0.2, 0.125]);
  assert.deepEqual(captureRectToImageGeom({ x0: 300, y0: 150, x1: 100, y1: 50 }, 1000, 800), g);
});
test("captureRectToImageGeom: degenerate width / bad sheet dims → w:0, finite at; at clamps into [0,1]", () => {
  for (const [r, sw] of [[{ x0: 200, y0: 50, x1: 200, y1: 150 }, 1000], [{ x0: 100, y0: 50, x1: 300, y1: 150 }, 0], [{ x0: 100, y0: 50, x1: 300, y1: 150 }, Infinity]]) {
    const g = captureRectToImageGeom(r, sw, 800);
    assert.equal(g.w, 0); assert.equal(g.aspect, 0);
    assert.ok(Number.isFinite(g.at[0]) && Number.isFinite(g.at[1]));
  }
  const g = captureRectToImageGeom({ x0: -500, y0: -400, x1: 3000, y1: 2400 }, 1000, 800);
  assert.ok(g.at[0] >= 0 && g.at[0] <= 1 && g.at[1] >= 0 && g.at[1] <= 1);
});

// ── resizeImageFromCorner ───────────────────────────────────────────────────
const topLeftOf = (w, at, aspect, sw, sh) => { const { bw, bh } = imagePlacedBox(w, aspect, sw); return { x: at[0] * sw - bw / 2, y: at[1] * sh - bh / 2 }; };
test("resizeImageFromCorner: top-left invariant on a normal drag and at BOTH clamp rails", () => {
  const tl0 = { x: 100, y: 120 };
  for (const [px, expectW] of [[300, null], [100000, 2], [105, 0.02]]) {
    const r = resizeImageFromCorner(tl0, { x: px, y: 500 }, 0.5, 1000, 800);
    if (expectW != null) assert.equal(r.w, expectW);
    const tl = topLeftOf(r.w, r.at, 0.5, 1000, 800);
    assert.ok(Math.abs(tl.x - tl0.x) < 1e-9 && Math.abs(tl.y - tl0.y) < 1e-9, `px=${px}`);
  }
});
test("resizeImageFromCorner: aspect preserved; non-square sheet normalizes each axis; degenerate → finite", () => {
  const r = resizeImageFromCorner({ x: 100, y: 120 }, { x: 400, y: 500 }, 0.75, 1000, 800);
  const { bw, bh } = imagePlacedBox(r.w, 0.75, 1000);
  assert.ok(Math.abs(bh / bw - 0.75) < 1e-9);
  const r2 = resizeImageFromCorner({ x: 100, y: 100 }, { x: 300, y: 400 }, 0.5, 1000, 500);
  assert.equal(r2.w, 0.2); assert.deepEqual(r2.at, [0.2, 0.3]);
  for (const [sw, sh, asp] of [[0, 800, 0.5], [1000, 0, 0.5], [1000, 800, 0], [1000, 800, Infinity], [NaN, 800, 0.5]]) {
    const q = resizeImageFromCorner({ x: 100, y: 120 }, { x: 300, y: 500 }, asp, sw, sh);
    assert.ok(Number.isFinite(q.w) && Number.isFinite(q.at[0]) && Number.isFinite(q.at[1]));
  }
});

test("clampImageWidth / aspectFromDims guards", () => {
  assert.equal(clampImageWidth(0.019), 0.02); assert.equal(clampImageWidth(2.001), 2);
  assert.equal(clampImageWidth(0.5), 0.5); assert.equal(clampImageWidth(NaN), 0.02);
  assert.equal(aspectFromDims(200, 100), 0.5);
  for (const w of [0, -5, Infinity, NaN]) assert.equal(aspectFromDims(w, 100), 1);
});

test("sourceCaption: label + integer page; page omitted otherwise; empty label → ''", () => {
  assert.equal(sourceCaption("AF101", 3), "Source: AF101 · p.3");
  for (const p of [0, -1, 1.5, NaN, Infinity, undefined]) assert.equal(sourceCaption("AF101", p), "Source: AF101");
  for (const l of ["", null, undefined, 42]) assert.equal(sourceCaption(l, 3), "");
});

test("pickEmbedFormat: exact png/jpeg data URLs only", () => {
  assert.equal(pickEmbedFormat("data:image/jpeg;base64,x"), "jpg");
  assert.equal(pickEmbedFormat("data:image/png;base64,x"), "png");
  assert.equal(pickEmbedFormat("data:image/png,rawdata"), "png");
  for (const bad of ["data:image/webp;base64,x", "data:image/gif;base64,x", "", "data:image/svg+xml;base64,x", "data:image/jpeg2000;base64,x", "data:image/png-evil;base64,x", "https://x/y.png", null, 3]) {
    assert.equal(pickEmbedFormat(bad), null, String(bad));
  }
});

const M = (type, text) => ({ type, text });
test("filterCaptures: images only, project-wide; empty query = all; case-insensitive substring; nothing → []", () => {
  const ms = [M("image", "AF101-01"), M("cloud", "not an image"), M("image", "Roof Detail")];
  assert.deepEqual(filterCaptures(ms, ""), [ms[0], ms[2]]);
  assert.deepEqual(filterCaptures(ms, "   "), [ms[0], ms[2]]);
  assert.deepEqual(filterCaptures(ms, "roof"), [ms[2]]);
  assert.deepEqual(filterCaptures(ms, "zzz"), []);
  assert.deepEqual(filterCaptures([M("cloud", "x")], ""), []);
  const bare = [{ type: "image" }];
  assert.deepEqual(filterCaptures(bare, ""), bare);
  assert.deepEqual(filterCaptures(bare, "anything"), []);
});

// ── sourceTrace ─────────────────────────────────────────────────────────────
test("rectMidpoint: average of corners, order-independent; malformed → null", () => {
  assert.deepEqual(rectMidpoint([[0.2, 0.3], [0.6, 0.7]]), [0.4, 0.5]);
  assert.deepEqual(rectMidpoint([[0.6, 0.7], [0.2, 0.3]]), [0.4, 0.5]);
  assert.deepEqual(rectMidpoint([[0.5, 0.5], [0.5, 0.5]]), [0.5, 0.5]);
  for (const bad of [null, undefined, [], [[0, 0]], [[0, 0], [1, 1], [2, 2]], [[0, 0], [1]], ["a", "b"], [[0, 0], [1, "x"]], [[0, 0], [1, Infinity]], [[NaN, 0], [1, 1]]]) {
    assert.equal(rectMidpoint(bad), null);
  }
});
const ref = (attempts) => ({ sheet_id: "A.pdf", rect: [[0, 0], [1, 1]], token: 1, attempts });
test("pendingSourceOutcome: error / dead sheet → give-up; ready+bitmap → complete; else wait; budget cap", () => {
  assert.equal(pendingSourceOutcome(null, { status: "ready", sheetIsLive: true, panelReady: true }), null);
  assert.deepEqual(pendingSourceOutcome(ref(0), { status: "error", sheetIsLive: true, panelReady: true }), { action: "give-up" });
  assert.deepEqual(pendingSourceOutcome(ref(0), { status: "ready", sheetIsLive: false, panelReady: true }), { action: "give-up" });
  assert.deepEqual(pendingSourceOutcome(ref(3), { status: "ready", sheetIsLive: true, panelReady: true }), { action: "complete" });
  assert.deepEqual(pendingSourceOutcome(ref(0), { status: "loading", sheetIsLive: true, panelReady: false }), { action: "wait", attempts: 1 });
  assert.deepEqual(pendingSourceOutcome(ref(4), { status: "ready", sheetIsLive: true, panelReady: false }), { action: "wait", attempts: 5 });
  assert.deepEqual(pendingSourceOutcome(ref(MAX_SOURCE_TRACE_ATTEMPTS - 2), { status: "loading", sheetIsLive: true, panelReady: false }), { action: "wait", attempts: MAX_SOURCE_TRACE_ATTEMPTS - 1 });
  assert.deepEqual(pendingSourceOutcome(ref(MAX_SOURCE_TRACE_ATTEMPTS - 1), { status: "loading", sheetIsLive: true, panelReady: false }), { action: "give-up" });
  for (const status of ["loading", "ready", "error"]) for (const sheetIsLive of [true, false]) for (const panelReady of [true, false]) {
    const out = pendingSourceOutcome(ref(0), { status, sheetIsLive, panelReady });
    assert.ok(out && ["give-up", "wait", "complete"].includes(out.action));
    if (out.action !== "wait") assert.equal("attempts" in out, false);
  }
});
test("isTraceable / traceLabel", () => {
  assert.equal(isTraceable({ source: "capture", src_sheet_id: "AF101.pdf" }), true);
  assert.equal(isTraceable({ source: "upload" }), false);
  assert.equal(isTraceable({ source: "upload", src_sheet_id: "AF101.pdf" }), false);
  for (const m of [{ source: "capture" }, { source: "capture", src_sheet_id: "" }, { source: "capture", src_sheet_id: null }, undefined, null, {}]) assert.equal(isTraceable(m), false);
  assert.equal(traceLabel("AF101.pdf", "AF102.pdf", "AF101"), "◎ from AF101");
  assert.equal(traceLabel("AF101.pdf", "AF101.pdf", "AF101"), "◎ Source");
});

// ── reltime ─────────────────────────────────────────────────────────────────
const NOW = Date.UTC(2026, 7, 25, 19, 58, 0);
const SEC = 1000, MIN = 60 * SEC, HOUR = 60 * MIN, DAY = 24 * HOUR;
const isoAt = (ms) => new Date(ms).toISOString();
test("relativeAge: every bucket boundary pinned against a fixed epoch", () => {
  assert.equal(relativeAge(isoAt(NOW - 30 * SEC), NOW), "just now");
  assert.equal(relativeAge(isoAt(NOW - 44 * SEC), NOW), "just now");
  assert.equal(relativeAge(isoAt(NOW - 45 * SEC), NOW), "1m ago");
  assert.equal(relativeAge(isoAt(NOW - 5 * MIN), NOW), "5m ago");
  assert.equal(relativeAge(isoAt(NOW - 59 * MIN), NOW), "59m ago");
  assert.equal(relativeAge(isoAt(NOW - 60 * MIN), NOW), "1h ago");
  assert.equal(relativeAge(isoAt(NOW - 23 * HOUR), NOW), "23h ago");
  assert.equal(relativeAge(isoAt(NOW - 24 * HOUR), NOW), "yesterday");
  assert.equal(relativeAge(isoAt(NOW - 47 * HOUR), NOW), "yesterday");
  assert.equal(relativeAge(isoAt(NOW - 48 * HOUR), NOW), "2d ago");
  assert.equal(relativeAge(isoAt(NOW - 6 * DAY), NOW), "6d ago");
  assert.equal(relativeAge(isoAt(NOW - 7 * DAY), NOW), "Aug 18, 2026");
  assert.equal(relativeAge("2020-01-01T00:00:00Z", NOW), "Jan 1, 2020");
  for (const bad of ["", "not-a-date", undefined, null]) assert.equal(relativeAge(bad, NOW), "");
});
test("relativeAge: a count stays inside its bucket (OpenTakeoff #567)", () => {
  assert.equal(relativeAge(isoAt(NOW - 59.5 * MIN), NOW), "59m ago");
  assert.equal(relativeAge(isoAt(NOW - 23.5 * HOUR), NOW), "23h ago");
  assert.equal(relativeAge(isoAt(NOW - 6.5 * DAY), NOW), "6d ago");
});
test("absoluteUtc: explicit UTC stamp; unparseable → ''", () => {
  assert.equal(absoluteUtc("2026-08-25T19:58:00Z"), "Aug 25, 2026, 7:58 PM (UTC)");
  assert.equal(absoluteUtc("2026-01-05T00:05:00Z"), "Jan 5, 2026, 12:05 AM (UTC)");
  for (const bad of ["", "garbage", undefined]) assert.equal(absoluteUtc(bad), "");
});

console.log(`\n${n} markupimage tests passed`);
