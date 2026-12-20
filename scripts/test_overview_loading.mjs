// The Overview never shows wrong readiness while it loads (three-user run 2026-11-01): for 6–15 s it read "READY TO
// SEND 6 of 12 · 1 blocking", no double-count row, "ESTIMATE No lines yet" and "QUESTIONS None open" while 30 lines
// and 10 questions existed, then flipped to "5 of 13 · 3 blocking". No figure until every source it reads is in.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { figuresPending, readinessChecks, readinessSummary } from "../frontend/src/lib/projectWorkspace.js";

const model = { rev: 4, estimate_lines: Array.from({ length: 30 }, (_, i) => ({ id: `l${i}` })), scope_items: [] };
const gate = { blockers: [], warnings: [] };
const pricing = { lines: [], totals: { cost: 1, bid_total: 2 } };

// each source missing keeps the figures back
assert.equal(figuresPending({}), true, "nothing loaded");
assert.equal(figuresPending({ modelKnown: true, model, questionsKnown: true, pricing }), true, "readiness gate not in");
assert.equal(figuresPending({ modelKnown: true, model, gate, pricing }), true, "questions not in");
assert.equal(figuresPending({ modelKnown: true, model, gate, questionsKnown: true }), true, "30 lines and not priced yet");
assert.equal(figuresPending({ modelKnown: false, model: null, gate, questionsKnown: true }), true, "model not known");
// all in: figures show
assert.equal(figuresPending({ modelKnown: true, model, gate, questionsKnown: true, pricing }), false);
// a source that failed counts as arrived (its check says so), so the page never waits forever
assert.equal(figuresPending({ modelKnown: true, model, gateError: "boom", questionsKnown: true, priceError: "no" }), false);
// a project with no estimate yet needs no questions or pricing to say so
assert.equal(figuresPending({ modelKnown: true, model: null, gate }), false);
assert.equal(figuresPending({ modelKnown: true, model: { rev: 1, estimate_lines: [] }, gate, questionsKnown: true }), false);

// what used to show while loading is really a different answer: the count of checks and blocking changes once the
// gate and pricing land — which is why nothing may be shown before
const early = readinessSummary(readinessChecks({ project: {}, model: null, pricing: null, gate: null, questions: [] }));
const late = readinessSummary(readinessChecks({ project: {}, model, pricing, questions: [{ status: "open" }],
  gate: { blockers: [{ key: "double_counts", severity: "block", label: "Possible double counts", detail: "3" }], warnings: [] } }));
assert.notDeepEqual([early.done, early.total, early.blocking], [late.done, late.total, late.blocking]);

// the page wires it: the title block's figures and the Overview wait on figuresPending, latched once per project
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /figuresPending\(\{ modelKnown, model, questionsKnown, gate, gateError, pricing: priced, priceError \}\)/);
// the project page's header figure went with the header (canvas first, 2026-12-09): the project panel holds the count now,
// and shows no figure while it loads
assert.match(detail, /<ProjectPanel [\s\S]{0,400}loading=\{figuresLoading\}/);
assert.match(readFileSync(new URL("../frontend/src/pages/project/ProjectPanel.jsx", import.meta.url), "utf8"), /!sent && !loading && <span className="ov-h-n">\{checksDoneText\(rsum\)\}<\/span>/);
assert.match(detail, /loading=\{figuresLoading\}/);
const home = readFileSync(new URL("../frontend/src/pages/project/HomeTab.jsx", import.meta.url), "utf8");
assert.match(home, /if \(loading\) for \(const t of tiles\) if \(t\.id === "takeoff" \|\| t\.id === "estimate" \|\| t\.id === "questions"\)/);
assert.match(home, /!sent && !loading && \(first \|\| openChecks\.length > 0\)/, "no checklist verdicts while loading");
assert.match(home, /!sent && !loading && <span className="ov-h-n">/, "no N of M while loading");

console.log("overview loading: no readiness figures until estimate, questions, gate and pricing are in");
