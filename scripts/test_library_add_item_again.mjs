// Library › Add item (live test 2026-12, #75): after the first item was saved the side panel turned into that item's
// edit view, so the second item typed overwrote the first. Saving in add mode now keeps the panel open on a blank
// new-item form with fresh ids, and says the first was saved.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const insp = fs.readFileSync(path.join(fe, "src/components/library/ItemInspector.jsx"), "utf8");
const section = fs.readFileSync(path.join(fe, "src/components/library/ItemsSection.jsx"), "utf8");

// the save tells its caller it added, and the caller keeps the new-item panel (no switch to the saved item)
assert.match(insp, /await onSaved\(primaryId, \{ added \}\)/);
assert.match(section, /onSaved: async \(key, \{ added = false \} = \{\}\) => \{[\s\S]{0,200}if \(added\) return next; setCreating\(false\); if \(key\) setUrl\(\{ item: key \}\)/,
  "an added item returns before the panel turns into its edit view");
// the form goes blank with fresh ids — a second save is a second item, never an upsert onto the first
assert.match(insp, /if \(added\) \{ setD\(draftOf\(null\)\); ids\.current = newDraftIds\(\); setJustAdded\(shared\.name\);/);
assert.match(insp, /\{!row && justAdded && <p className="ciw-muted" role="status" data-just-added="">\{tx\("\{\{name\}\} saved\. Add the next item here\."/);

// fresh ids are fresh: two drafts never share an id (lib/draftIds.js)
const { draftIds, newDraftIds } = await import(pathToFileURL(path.join(fe, "src/lib/draftIds.js")).href);
let n = 0; const mint = () => `id${++n}`;
const first = draftIds(null, newDraftIds(), mint), second = draftIds(null, newDraftIds(), mint);
assert.notEqual(first.primary, second.primary, "the second new item gets its own id");

// rendered: a new-item form says Add item and starts blank
const cache = path.join(fe, "node_modules/.cache");
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "add-item-"));
fs.writeFileSync(path.join(dir, "entry.jsx"), `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import ItemInspector from ${JSON.stringify(path.join(fe, "src/components/library/ItemInspector.jsx"))};
export const html = () => renderToStaticMarkup(ItemInspector.tabs({ row: null, book: { items: [] }, usage: {}, canEdit: true, money: String, onSaved: async () => {}, onDeleted: async () => {} })[0].content);
`);
try {
  execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [path.join(dir, "entry.jsx"), "-f", "esm", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
  const { html } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
  const out = html();
  assert.match(out, /Add item<\/button>/, "a new item's button says Add item");
  assert.doesNotMatch(out, /data-just-added/, "nothing was saved yet");
} finally { fs.rmSync(dir, { recursive: true, force: true }); }
console.log("Add item keeps a blank new-item form after each save");
// the bundled inspector pulls in the app api module, whose timers would keep this script alive
process.exit(0);
