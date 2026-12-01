// The default symbol-sweep engine is the long-standing one, byte for byte.
// OpenTakeoff's newer engine ships alongside as an opt-in (engine: "v2",
// the canvas's "Precise (beta)"); nothing that worked before changes unless a
// caller asks. The GOLDEN digests below were produced by the engine as it
// stood on main BEFORE the new engine arrived (symbolsweep.js at c01d544), on
// the fixture sheet and on a deterministic synthetic scene with known truth.
// Run: node scripts/test_sweepdefault.mjs — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import * as pdfjs from "../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs";
import { extractVectorGeometry } from "../frontend/src/lib/oneclick.js";
import { sweepSymbols, matchSymbol, fingerprintSymbol, sweepAcrossSheets, clusterFromPoint } from "../frontend/src/lib/symbolsweep.js";
import { computeSweep } from "../frontend/src/lib/canvasSweep.ts";
import { sweepSheets, sheetSegsPx, matchOptionsFromWire } from "../mcp/symbols.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const digest = (v) => createHash("sha1").update(JSON.stringify(v)).digest("hex").slice(0, 12);
const brief = (r) => `m${r.matches.length}/w${r.withheld.length} ${digest(r)}`;

// ── the fixture sheet ──────────────────────────────────────────────────────
const doc = await pdfjs.getDocument({ data: new Uint8Array(readFileSync(new URL("./fixtures/symbol-plan.pdf", import.meta.url))), verbosity: 0 }).promise;
const pg = await doc.getPage(1);
const vp = pg.getViewport({ scale: 2 });
const g = extractVectorGeometry(await pg.getOperatorList(), vp.transform, pdfjs.OPS);
const segs = g.segs;

const SEEDS = [
  ["marquee", [[196, 980], [272, 1028]]],
];
// click-seeded clusters over the sheet, deterministic order
const seen = new Set();
for (let y = 0; y < vp.height && SEEDS.length < 9; y += 24) for (let x = 0; x < vp.width && SEEDS.length < 9; x += 24) {
  let c; try { c = clusterFromPoint(segs, [x, y]); } catch { continue; }
  if (!c) continue;
  const k = c.rect.flat().map(Math.round).join();
  if (seen.has(k)) continue;
  seen.add(k); SEEDS.push([`click@${x},${y}`, c.rect]);
}

const FIXTURE_GOLDEN = {
  "marquee": "m5/w1 79c393ff79ae",
  "click@912,288": "m1/w6 117aaeaa4c9d",
  "click@216,552": "m5/w0 525374e11deb",
  "click@600,552": "m0/w0 f88c066ac313",
  "click@312,744": "m5/w0 b3cffe58d552",
  "click@816,744": "m5/w0 ba767f79ebd3",
  "click@216,984": "m5/w0 9d316bd0af11",
  "click@408,984": "m5/w0 591b249ed3a2",
  "click@600,984": "m5/w0 bfac50e6e44a"
};

console.log("fixture sheet: the default engine reproduces main's results exactly");
for (const [name, rect] of SEEDS) {
  let got;
  try { got = brief(sweepSymbols(segs, rect)); } catch (e) { got = `ERR ${e.message.slice(0, 40)}`; }
  ok(got === FIXTURE_GOLDEN[name], `${name}: ${got}`, `expected ${FIXTURE_GOLDEN[name]}`);
}
ok(SEEDS.length === Object.keys(FIXTURE_GOLDEN).length, "every golden seed was exercised");

// ── a synthetic scene with known truth: an open 3-segment "L" repeated ─────
console.log("synthetic scene: the open-L seed counts the true placements and nothing else");
const scene = () => {
  const s = []; const truth = [];
  for (let gy = 0; gy < 6; gy++) for (let gx = 0; gx < 8; gx++) {
    const x = 80 + gx * 160, y = 80 + gy * 160;
    // a stamped "L", rotated by grid position (right-angle rotations only)
    const rot = (gx + gy) % 4, c = [1, 0, -1, 0][rot], sn = [0, 1, 0, -1][rot];
    const P = (px, py) => [x + px * c - py * sn, y + px * sn + py * c];
    for (const [a, b] of [[[0, 0], [20, 0]], [[0, 0], [0, 20]], [[0, 20], [20, 20]]]) s.push(...P(...a), ...P(...b));
    truth.push([x, y]);
  }
  for (let i = 0; i <= 8; i++) s.push(i * 160, 0, i * 160, 960);
  for (let i = 0; i <= 6; i++) s.push(0, i * 160, 1280, i * 160);
  return { segs: s, truth };
};
{
  const sc = scene();
  const rect = [[55, 55], [110, 110]];
  const r = sweepSymbols(sc.segs, rect);
  const near = (m, t) => Math.hypot(m.at[0] - t[0], m.at[1] - t[1]) < 30;
  const falsePos = r.matches.filter((m) => !sc.truth.some((t) => near(m, t)));
  ok(r.matches.length + 1 === sc.truth.length && falsePos.length === 0, `${r.matches.length} matches + the seed = ${sc.truth.length} placed, ${falsePos.length} false`);
  ok(brief(r) === "m47/w0 5d1ce5e7f159", `byte-identical to main: ${brief(r)}`);
  const v2 = sweepSymbols(sc.segs, rect, { engine: "v2" });
  ok(Array.isArray(v2.matches), `engine:"v2" is reachable on request (m${v2.matches.length}/w${v2.withheld.length})`);
}

console.log("nothing new leaks into the default shapes");
{
  const rect = SEEDS[0][1];
  const fp = fingerprintSymbol(segs, rect);
  ok(!("engine" in fp), "a default fingerprint names no engine");
  const r = sweepSymbols(segs, rect);
  ok(Object.keys(r).join() === "seed,matches,withheld,candidates", "sweepSymbols result keys", Object.keys(r).join());
  ok(Object.keys(r.seed).join() === "segments,center,length_px", "seed keys", Object.keys(r.seed).join());
  ok(r.matches.every((m) => !("transform" in m)), "no transform on a default match");
  const across = sweepAcrossSheets(fp, [{ key: "a", segs }], { sourceKey: "a" });
  ok(across.sheets.every((s) => !("complete" in s) && !("rejected" in s)), "cross-sheet rows carry no v2-only keys");
  ok(digest(matchSymbol(fp, segs, { excludeCenter: fp.center }).matches) === digest(r.matches), "matchSymbol == sweepSymbols' matches");
  let e = "";
  try { matchSymbol(fp, segs, { engine: "v2" }); } catch (x) { e = x.message; }
  ok(/fingerprint taken with/.test(e), "engine:v2 on a default fingerprint refuses, not guesses", e);
}

console.log("the canvas worker entry runs the engine it is told, default = main's");
{
  const rect = SEEDS[0][1];
  const want = sweepSymbols(segs, rect);
  const a = computeSweep({ segs, rect });
  const b = computeSweep({ engine: "v1", segs, rect });
  ok(a.ok && JSON.stringify(a.r) === JSON.stringify(want) && JSON.stringify(b.r) === JSON.stringify(want), "no engine / v1 → exactly sweepSymbols(segs, rect)");
  const v = computeSweep({ engine: "v2", segs, rect, spans: [] });
  ok(v.ok !== undefined && ("questions" in v || v.ok === false), "engine v2 → the canvas sweep shape");
  const bad = computeSweep({ segs, rect: [[0, 0], [1, 1]] });
  ok(bad.ok === false && /No vector segments/.test(bad.refusal), "the standard engine's refusal is passed through", bad.refusal);
}

console.log("MCP: engine:'v1' is the standard search (the agent's default is Precise since 2026-10-22)");
{
  ok(JSON.stringify(matchOptionsFromWire({ engine: "v1" })) === "{}", "engine:v1 — no affine, no variant override");
  const mk = (segsArr) => ({ segs: segsArr, page_pt: [640, 480], windows: 1, seg_count: segsArr.length >> 2 });
  const sc = scene();
  const sheets = new Map([["S.pdf", mk(sc.segs)]]);
  const out = sweepSheets(sheets, "S.pdf", { rect: [55 / 1280, 55 / 960, 110 / 1280, 110 / 960] }, ["S.pdf"], { match: matchOptionsFromWire({ engine: "v1" }) });
  ok(!("engine" in out.seed) && out.sheets.every((s) => s.matches.every((m) => !("transform" in m)) && !("rejected" in s)),
    "result discloses no v2-only fields", JSON.stringify(Object.keys(out.seed)));
}

console.log(failed ? `\n${failed} FAILED` : "\nall passed");
process.exit(failed ? 1 : 0);
