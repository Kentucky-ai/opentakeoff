// The page fixes from the 2026-12 friction review, rendered where they can be:
//  * the title block: a value that links looks like a link at rest (accent, underline, an arrow); a plain value looks like text and
//    takes no click (3 people clicked plain values);
//  * /projects/new: each drop box is one click target across its whole visible box with a visible "Choose files", a busy box does
//    not look clickable, a file dropped anywhere on the page is a plan file, the next step stays in view, and "What happens next"
//    does not look like a stepper (17 dead clicks, 2 people left without a project).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const cache = path.join(fe, "node_modules/.cache");   // inside frontend/ so react and react-dom resolve
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "friction-ui-"));
const entry = path.join(dir, "entry.jsx");
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import TitleBlock from ${JSON.stringify(path.join(fe, "src/components/set/TitleBlock.jsx"))};
export const block = (cells) => renderToStaticMarkup(createElement(TitleBlock, { cells }));
`);
execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [entry, "-f", "esm", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
const { block } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
{
  const html = block([
    { label: "Project", value: "Fictional Clinic", lead: true },
    { label: "Readiness", value: "7 / 11", href: "#readiness" },
    { label: "Sheets", value: "12", onClick: () => {} },
    { label: "Bid due", value: "" },
  ]);
  const link = html.match(/<a class="set-tb-value set-tb-link" href="#readiness">.*?<\/a>/)?.[0] || "";
  assert.match(link, /set-tb-go/, "a link carries its arrow");
  assert.match(html, /<button type="button" class="set-tb-value set-tb-link">.*?set-tb-go.*?<\/button>/, "a button value too");
  assert.match(html, /<span class="set-tb-value" data-plain="">.*?Fictional Clinic/, "a plain value is marked plain");
  assert.equal((html.match(/set-tb-go/g) || []).length, 2, "only the two that go somewhere");
  assert.equal((html.match(/data-plain=""/g) || []).length, 2);
}
fs.rmSync(dir, { recursive: true, force: true });

const css = fs.readFileSync(path.join(fe, "src/styles/set.css"), "utf8");
const rule = (sel) => { const at = css.indexOf(`${sel} {`); assert.ok(at >= 0, `${sel} is styled`); return css.slice(at, css.indexOf("}", at)); };
assert.match(rule(".set-tb-link"), /color: var\(--set-accent\)/, "links are accent at rest");
assert.match(rule(".set-tb-link .set-tb-text"), /text-decoration: underline/, "and underlined at rest, not only on hover");
assert.match(rule(".set-tb-value[data-plain]"), /cursor: default/, "plain values do not look clickable");

const np = fs.readFileSync(path.join(fe, "src/pages/NewProject.jsx"), "utf8");
const setup = fs.readFileSync(path.join(fe, "src/pages/Setup/setup.css"), "utf8");
assert.match(setup, /\.np-drop > \* \{ pointer-events: none; \}/, "the box's children never take the click: the whole box is the target");
assert.match(setup, /\.np-drop\[aria-disabled\] \{ cursor: default;/, "a busy box does not look clickable");
assert.match(np, /className="ot-btn ot-btn-sm np-drop-pick" aria-hidden="true"/, "a visible Choose files (not a button inside the button)");
assert.match(np, /onDrop=\{\(e\) => \{ if \(!e\.dataTransfer\?\.files\?\.length\) return; e\.preventDefault\(\); if \(!locked\) addTo\("plan"/, "a drop anywhere is a plan file");
assert.match(np, /e\.stopPropagation\(\); setOver\(false\)/, "a drop on a box stays that box's");
assert.match(setup, /\.np-foot\[data-sticky\] \{ position: sticky; bottom: 0;/, "the primary action stays in view");
assert.match(np, /data-guide="np-create"/, "the guide still finds the Create button");
assert.match(setup, /\.np-aside\[data-static\], \.np-aside\[data-static\] \* \{ cursor: default; \}/, "the notes are not a stepper");

// PaidFeatureLocked handles Platform PR #81 structured 402/403 fields (spend_limit, not_allowed, signed_in: false, update_card)
const pfl = fs.readFileSync(path.join(fe, "src/components/PaidFeatureLocked.jsx"), "utf8");
assert.match(pfl, /detail\?\.signed_in === false \? false/, "explicit signed_in === false overrides stale ka.signed_in");
assert.match(pfl, /isSpendLimit[\s\S]*BILLING_PAGE/, "spend_limit links to Billing, not /ka/models/");
assert.match(pfl, /isNotAllowed[\s\S]*Only \{\{who\}\} can turn this on/, "not_allowed shows owner permission copy");
assert.match(pfl, /action === "update_card"[\s\S]*payment_required/, "update_card / payment_required passes detail.message to AddCardCard");
console.log("friction UI: ok");
process.exit(0);   // react-dom/server leaves a handle open
