// Node tests for lib/assistantIntake.js — plan drops go to the project, not through the model.
// Run: node scripts/test_assistant_intake.mjs
import { splitDropped, nameFromFile, namesList, introMessage, progressView, mb, totalBytes, routeComposerFile } from "../frontend/src/lib/assistantIntake.js";

let failed = 0;
const ok = (c, n, d = "") => { if (c) console.log(`  ✓ ${n}`); else { failed++; console.error(`  ✗ ${n} ${d}`); } };
const F = (name, size = 1, type = "") => ({ name, size, type });

console.log("what counts as a plan");
{
  const { plans, others } = splitDropped([F("a.pdf"), F("B.PDF"), F("set.zip"), F("shot.png", 1, "image/png"), F("x", 1, "application/pdf"), null]);
  ok(plans.map((f) => f.name).join() === "a.pdf,B.PDF,set.zip,x", "PDFs, zips and PDF-typed files are plans", plans.map((f) => f.name).join());
  ok(others.length === 1 && others[0].name === "shot.png", "a screenshot stays a chat attachment");
  ok(splitDropped(undefined).plans.length === 0, "nothing dropped, nothing planned");
}

console.log("names and sentences");
{
  ok(nameFromFile("A-101_Floor-Plans (rev2).pdf") === "A 101 Floor Plans (rev2)", "project name from the first file", nameFromFile("A-101_Floor-Plans (rev2).pdf"));
  ok(nameFromFile(".pdf") === "New project" && nameFromFile("") === "New project", "a blank name falls back");
  const many = Array.from({ length: 8 }, (_, i) => F(`s${i}.pdf`));
  ok(namesList(many) === "s0.pdf, s1.pdf, s2.pdf, s3.pdf, s4.pdf and 3 more", "long lists are cut", namesList(many));
  ok(introMessage({ mode: "add", files: [F("a.pdf"), F("b.pdf")] }) === "I added these plans: a.pdf, b.pdf", "add sentence");
  ok(introMessage({ mode: "start", name: "Sample Office", files: [F("a.pdf")] }) === "I started Sample Office with these plans: a.pdf", "start sentence");
}

console.log("progress");
{
  ok(progressView(null, [F("a.pdf")]).label === "Uploading 1 file…", "before the first byte");
  const v = progressView({ file: "b.pdf", fileIndex: 1, fileCount: 3, pct: 42 }, []);
  ok(v.pct === 42 && v.label === "File 2 of 3 · b.pdf · 42%", "per-file label", v.label);
  ok(mb(15 * 1048576) === 15 && totalBytes([F("a", 5), F("b", 7)]) === 12, "sizes");
}

console.log("composer files: a plan set goes to the project's Documents, never refused (live 2026-11-05)");
{
  const MB = 1024 * 1024;
  ok(routeComposerFile(F("full set.pdf", 180 * MB)) === "plans", "a 180 MB plan set uploads to Documents");
  ok(routeComposerFile(F("A101.pdf", 2 * MB)) === "chat", "one small PDF stays a chat attachment");
  ok(routeComposerFile(F("A102.pdf", 2 * MB), { pdfsAttached: 1 }) === "plans", "a second PDF goes to Documents, not 'One PDF per message'");
  ok(routeComposerFile(F("set.zip", 5 * MB)) === "plans", "a zipped set goes to Documents");
  ok(routeComposerFile(F("rates.xlsx", 50 * MB)) === "company", "a spreadsheet is still a company file");
  ok(routeComposerFile(F("shot.png", 1 * MB, "image/png")) === "chat", "a screenshot stays in the chat");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall assistant intake tests passed");
