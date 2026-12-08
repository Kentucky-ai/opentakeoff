// Regressions found by the end-to-end pass over main (owner seat, React key warnings).
// Source-level checks, so they run in CI without a browser:
//   node scripts/test_e2e_regressions.mjs
import { readFileSync, readdirSync } from "node:fs";
let failed = 0;
const ok = (c, n) => { if (c) console.log(`  ✓ ${n}`); else { failed++; console.error(`  ✗ ${n}`); } };
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

const api = src("api.js");
const priced = api.split("\n").find((l) => l.includes("pricedEstimate:")) || "";
ok(priced && !/POST/.test(priced), "pricedEstimate reads with GET (the read-only owner seat may not POST)");

// the project page is ProjectDetail.jsx plus the tab components it renders (pages/project/*Tab.jsx)
const pd = [src("pages/ProjectDetail.jsx"), ...readdirSync(new URL("../frontend/src/pages/project/", import.meta.url)).filter((f) => f.endsWith(".jsx")).map((f) => src(`pages/project/${f}`))].join("\n");
const keys = [...pd.matchAll(/<(BidLedgerPanel|ChangeOrdersPanel)\s+key=\{([^}]+)\}/g)].map((m) => m[2]);
ok(keys.length === 2 && new Set(keys).size === 2, "BidLedgerPanel and ChangeOrdersPanel siblings have distinct keys");

const rf = src("components/RoomFinishPanel.jsx");
ok(/const cellBtn = \(bbox, children, title, key\) =>\s*\(?\s*<button key=\{key\}/.test(rf), "RoomFinishPanel row buttons carry the list key");
ok(/cellBtn\([^]*?tx\("Show where this row was read"\), i\)/.test(rf), "RoomFinishPanel passes the row index as the key");

const shell = src("components/Shell.jsx");
ok(!/api\.resetDemo\(/.test(shell) || /if \(!isOwner(?: && !isVisitor)?\) api\.resetDemo\(\)/.test(shell), "the shell never resets the demo from the read-only owner seat (or a public-demo visitor); only an explicit Open the sample does");
if (failed) process.exit(1);
console.log("test_e2e_regressions: all green");
