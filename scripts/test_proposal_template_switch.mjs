// W10 a: on the Proposal drawer, picking the Letterhead template saved the project's pick, but the preview, its Refresh
// and the Preview dialog kept showing the Bid Submittal Form until the drawer was opened again (the exports already used
// Letterhead). The template pick told the page nothing: no re-render was asked for, the Preview button reopened the HTML
// read before the pick, and the sections block kept describing the old template. Fictional data.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const picker = read("components/LibraryPicker.jsx");
const bid = read("pages/project/BidTab.jsx");

// the pick says whether it was saved, and the template picker tells its page once it is
assert.match(picker, /export function TemplatePick\(\{ kind, label, state, onPicked \}\)/, "TemplatePick takes onPicked");
assert.match(picker, /pick\(kind, [^)]*\)\.then\(\(ok\) => \{ if \(ok\) onPicked\?\.\(kind\); \}\)/,
  "onPicked runs after the pick is saved, not before");
assert.match(picker, /try \{ setChoice\(await api\.setProjectLibrary\(projectId, \{ \[kind\]: value \}\)\); return true; \}/,
  "a saved pick answers true");
assert.match(picker, /catch \(e\) \{ setErr\(e\.message\); return false; \}/, "a refused pick answers false");

// the Proposal stage: a new template re-renders the preview (changed: the gate and the preview, after a moment)
assert.match(bid, /<TemplatePick kind="proposal" label=\{tx\("Proposal template"\)\} state=\{libState\} onPicked=\{changed\} \/>/,
  "the proposal template pick re-renders the preview");
// the sections block reads the layout of the template picked now
assert.match(bid, /function ProposalSections\(\{ projectId, onChanged, template \}\)/);
assert.match(bid, /api\.proposalLayout\(projectId\)\.then\(setView\)\.catch\(\(e\) => setErr\(e\.message\)\); \}, \[projectId, template\]\);/,
  "the sections block re-reads its template's layout when the pick changes");
assert.match(bid, /<ProposalSections projectId=\{id\} onChanged=\{changed\} template=\{libState\?\.choice\?\.choice\?\.proposal\} \/>/);
// Preview always opens the proposal as it renders now (the drawer has no live column to refresh)
const openFull = bid.match(/const openFull = \(\) => \{[^}]*\};/);
assert.ok(openFull, "one way to open the full preview");
assert.match(openFull[0], /preview\.reload\(\)/, "opening the preview renders it again");
assert.equal((bid.match(/onClick=\{\(\) => setFull\(true\)\}/g) || []).length, 0, "no Preview button opens the old render");
assert.match(bid, /<LivePreview preview=\{preview\} onFull=\{openFull\} \/>/);
console.log("proposal template switch: ok");
