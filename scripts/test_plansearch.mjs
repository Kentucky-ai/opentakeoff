// Node tests for Find in drawings (lib/planSearch.js): grouping the backend's
// plan-set search reply by sheet, the summary line (scans and truncation named,
// never hidden), and the focus walk the canvas opens over every match.
// Run: node scripts/test_plansearch.mjs   — exits non-zero on any failure.
import { frameFor, sheetHeading, groupHits, summaryLine, searchFocus, MIN_FRAME } from "../frontend/src/lib/planSearch.js";
import { decodeFocus, encodeFocus } from "../frontend/src/lib/decisionFocus.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const approx = (a, b, tol = 1e-9) => Math.abs(a - b) <= tol;

const REPLY = {
  q: "CPT-2",
  hits: [
    { sheet_id: "plans.pdf", bbox_norm: [0.15, 0.5, 0.2, 0.52], text: "OFFICE 101 CPT-2" },
    { sheet_id: "plans.pdf#2", bbox_norm: [0.05, 0.38, 0.1, 0.4], text: "CPT-2 BROADLOOM CARPET" },
    { sheet_id: "plans.pdf#2", bbox_norm: [0.05, 0.7, 0.1, 0.72], text: "SEE CPT-2" },
    { sheet_id: "bad", bbox_norm: [0.5, 0.5, 0.5, 0.5], text: "zero-area box is dropped" },
    { sheet_id: "plans.pdf#4", bbox_norm: [0.9, 0.97, 0.99, 1.0], text: "CPT-2 AT STAIR" },
  ],
  count: 5,
  sheets: [
    { sheet_id: "plans.pdf", file: "plans.pdf", page: 1, sheet_no: "A-101", title: "FLOOR FINISH PLAN", count: 1, shown: 1 },
    { sheet_id: "plans.pdf#2", file: "plans.pdf", page: 2, sheet_no: "", title: "FINISH SCHEDULE", count: 3, shown: 2 },
    { sheet_id: "plans.pdf#4", file: "plans.pdf", page: 4, sheet_no: "", title: "", count: 1, shown: 1, superseded_by: "plans-r1.pdf" },
  ],
  no_text_pages: ["plans.pdf#3"],
  pages_searched: 4, truncated: false, partial: false,
};

console.log("1. frameFor — at least MIN_FRAME of the page, centred, kept on the page");
{
  const f = frameFor([0.15, 0.5, 0.2, 0.52]);
  ok(approx(f[2] - f[0], MIN_FRAME) && approx(f[3] - f[1], MIN_FRAME), "small box grows to the minimum", JSON.stringify(f));
  ok(approx((f[0] + f[2]) / 2, 0.175) && approx((f[1] + f[3]) / 2, 0.51), "centred on the match");
  const big = frameFor([0.1, 0.1, 0.4, 0.3]);
  ok(big.every((v, k) => approx(v, [0.1, 0.1, 0.4, 0.3][k], 1e-12)), "a big box frames as itself", JSON.stringify(big));
  const edge = frameFor([0.97, 0.98, 0.99, 1.0]);
  ok(edge[2] <= 1 && edge[3] <= 1 && edge[0] >= 0 && approx(edge[2] - edge[0], MIN_FRAME), "pushed back onto the page at the corner", JSON.stringify(edge));
  ok(frameFor(null) === null && frameFor([0, 0, 0, 0]) === null, "no box, no frame");
}

console.log("2. sheetHeading — the title block's name, else file and page");
ok(sheetHeading(REPLY.sheets[0]) === "A-101 · FLOOR FINISH PLAN", "number and title");
ok(sheetHeading(REPLY.sheets[1]) === "FINISH SCHEDULE", "title only");
ok(sheetHeading(REPLY.sheets[2]) === "plans.pdf · page 4", "nothing read → file · page");
ok(sheetHeading({ sheet_id: "x.pdf", file: "x.pdf", page: 1 }) === "x.pdf", "page 1 is the bare file");
ok(sheetHeading(REPLY.sheets[1], "A-601") === "A-601 · FINISH SCHEDULE", "the canvas's own tab label wins for the number");

console.log("3. groupHits — one group per sheet, plan order, flat indices kept");
{
  const g = groupHits(REPLY);
  ok(g.length === 3, "three sheets (the bad box dropped)", JSON.stringify(g.map((x) => x.sheet_id)));
  ok(g[1].matches.length === 2 && g[1].matches[0].idx === 1 && g[1].matches[1].idx === 2, "indices into the flat list");
  ok(g[1].count === 3, "the server's per-sheet count (more than shown) is kept");
  ok(g[2].matches[0].idx === 4, "index skips the dropped hit");
  ok(g[2].superseded === true && g[0].superseded === false, "a superseded sheet is flagged");
  ok(groupHits(null).length === 0 && groupHits({}).length === 0, "no reply, no groups");
}

console.log("4. summaryLine — found, scans and limits all said out loud");
{
  ok(summaryLine(REPLY) === "5 matches on 4 sheets · 1 scanned page with no text layer not searched", summaryLine(REPLY));
  ok(summaryLine({ q: "ZZ", hits: [], count: 0, no_text_pages: [] }) === "No matches for “ZZ”", "nothing found");
  const trunc = summaryLine({ ...REPLY, no_text_pages: [], truncated: true });
  ok(trunc.startsWith("5+ matches") && trunc.includes("narrow the search"), trunc);
  const part = summaryLine({ ...REPLY, no_text_pages: [], partial: true, pages_searched: 40 });
  ok(part.includes("stopped after 40 pages"), part);
  ok(summaryLine(null) === "", "no reply");
}

console.log("5. searchFocus — the canvas walk over every match");
{
  const f = searchFocus(REPLY, 2);
  ok(f.kind === "Search" && f.title === "Find “CPT-2”", "kind and title");
  ok(f.spots.length === 4, "every locatable match is a spot");
  ok(f.i === 2 && f.spots[2].ref === "SEE CPT-2", "the picked match is the open spot");
  ok(f.spots[0].label === "A-101 · FLOOR FINISH PLAN" && f.spots[0].sheet_id === "plans.pdf", "spot names its sheet");
  ok(JSON.stringify(f.spots[0].hl[0]) === JSON.stringify([0.15, 0.5, 0.2, 0.52]), "the highlight is the match itself");
  ok(f.spots[0].box[2] - f.spots[0].box[0] >= MIN_FRAME - 1e-12, "the frame is the grown region");
  const after = searchFocus(REPLY, 4);
  ok(after.i === 3, "a pick after a dropped hit maps to the right spot");
  ok(searchFocus({ q: "x", hits: [] }) === null, "no matches, no walk");
  // the walk survives the URL codec the focus bar's step writes (kind is UI-only)
  const round = decodeFocus(encodeFocus(f));
  ok(round && round.spots.length === 4 && round.i === 2, "encode/decode round trip");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall plan-search checks passed");
