// Questions › Add a question (retest W12c): the button lived only in the empty list's placeholder, so once one question
// existed a second could not be added. The Questions view's tools carry it whenever the list has questions, beside
// Download list, the way the RFIs view carries New RFI; it opens the same form the empty list opens.
// Run: node scripts/test_questions_add_more.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const cache = path.join(fe, "node_modules/.cache");
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "questions-add-"));
fs.writeFileSync(path.join(dir, "entry.jsx"), `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { MemoryRouter } from "react-router";
import QuestionsStage from ${JSON.stringify(path.join(fe, "src/pages/project/DecisionsTab.jsx"))};
const api = { questionsMarkdownUrl: () => "#", listQuestions: () => new Promise(() => {}), planIndex: () => new Promise(() => {}) };
export const html = (questions) => renderToStaticMarkup(createElement(MemoryRouter, null, createElement(QuestionsStage, {
  api, id: "p1", model: { rev: 1, rfis: [] }, questions, lines: [], rfis: { gcEmail: "", setGcEmail() {}, libState: {} },
  onGo() {}, project: { id: "p1" }, section: "", navTick: 0 })));
`);
try {
  execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [path.join(dir, "entry.jsx"), "-f", "esm", "--moduleTypes", ".css=empty", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
  const { html } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
  const one = html([{ id: "q1", title: "Base at the corridor?", status: "open", options: [] }]);
  const tools = (one.match(/<div class="ds-tools">([\s\S]*?)<\/div>/) || [])[1] || "";
  assert.match(tools, /Add a question<\/button>/, "a project with one question can add a second");
  const two = html([{ id: "q1", title: "A", status: "open" }, { id: "q2", title: "B", status: "decided" }]);
  assert.match((two.match(/<div class="ds-tools">([\s\S]*?)<\/div>/) || [])[1] || "", /Add a question<\/button>/);
} finally { fs.rmSync(dir, { recursive: true, force: true }); }

// the tools' button and the panel share one "adding" state, so it opens the same form the empty list opens
const tab = fs.readFileSync(path.join(fe, "src/pages/project/DecisionsTab.jsx"), "utf8");
const panel = fs.readFileSync(path.join(fe, "src/components/DecisionsPanel.jsx"), "utf8");
assert.match(tab, /<DecisionsPanel [\s\S]{0,400}adding={adding} onAdding={setAdding}/);
assert.match(panel, /const adding = addingProp \?\? addingOwn/);
assert.match(panel, /\{adding && <AddQuestion /);
console.log("Add a question stays available after the first question");
process.exit(0);   // react-dom/server and the bundled api module keep handles open
