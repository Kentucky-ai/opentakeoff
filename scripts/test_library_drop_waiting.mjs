// The rows waiting for a look after an Accept (final walk 2026-12-15): the list under the done banner had no buttons (it
// only said "Waiting for a look") and, long, pushed the Items list below it off the screen. It now has the review's own
// inline actions, each settling its row at once (the change, then a second Accept of just that row), and shows the
// first few rows with "Show more" under them. Rendered, and the pure part (lib/libraryDrop.js firstLooks).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import { firstLooks, lookItems } from "../frontend/src/lib/libraryDrop.js";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const fe = path.join(root, "frontend");
const read = (p) => fs.readFileSync(path.join(fe, "src", p), "utf8");

// fictional rows: 3 alike ("Price looks wrong", grouped) and 4 of their own
const look = (why, title) => [{ why, title, text: `${title}.`, fixes: [{ action: "keep", label: "The price is right" }, { action: "skip", label: "Leave it out" }] }];
const rows = [
  ...[1, 2, 3].map((i) => ({ key: `g${i}`, name: `Example trim ${i}`, unit: "LF", unit_cost: 1234.5, state: "new", file: 0, look: look("implausible_price", "Price looks wrong") })),
  ...[1, 2, 3, 4].map((i) => ({ key: `r${i}`, name: `Example tread ${i}`, unit: "EA", unit_cost: 40 + i, state: "new", file: 0, look: look(`own_${i}`, `Reason ${i}`) })),
];
const drop = { id: "d1", status: "accepted", files: [{ index: 0, name: "example_prices.csv" }], rows };

// ── the pure part: the first `limit` rows; a group cut short keeps all its rows for its own fix
{
  const items = lookItems(drop);
  assert.equal(items.length, 5, "one group and four rows");
  const two = firstLooks(items, 2);
  assert.equal(two.shown, 2);
  assert.deepEqual(two.items[0].rows.map((r) => r.key), ["g1", "g2"]);
  assert.deepEqual(two.items[0].allRows.map((r) => r.key), ["g1", "g2", "g3"], "the group's fix still settles all three");
  const five = firstLooks(items, 5);
  assert.equal(five.shown, 5);
  assert.deepEqual(five.items.map((i) => i.key), [items[0].key, items[1].key, items[2].key]);
  assert.equal(five.items[0].allRows, undefined, "a whole group is left as it is");
  assert.equal(firstLooks(items, 50).shown, 7);
  assert.deepEqual(firstLooks([], 5), { items: [], shown: 0 });
}

// ── the flow: a choice made in the waiting list is saved and the row comes in at once
{
  const src = read("components/library/LibraryDrop.jsx");
  const settle = src.slice(src.indexOf("async function settle("), src.indexOf("async function rateCompany"));
  assert.match(settle, /await api\.libraryDropRows\(drop\.id, changes\);\s+const r = await api\.libraryDropAccept\(drop\.id\);/);
  assert.match(settle, /if \(!\(Number\(r\?\.held\) > 0\)\) lastDrop\.set\(""\);/, "nothing left waiting: the drop does not come back");
  assert.equal((src.match(/<NeedLook drop=\{drop\} busy=\{busy\} onChange=\{flow\.settle\} money=\{money\} waiting \/>/g) || []).length, 2,
    "the done banner and the compact done bar both list them with actions");
  assert.doesNotMatch(src, /readOnly/, "no list without its buttons");
}

// ── rendered: the buttons on every row, five rows, "Show more" under them
const cache = path.join(fe, "node_modules/.cache");
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "library-drop-waiting-"));
const entry = path.join(dir, "entry.jsx");
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { NeedLook } from ${JSON.stringify(path.join(fe, "src/components/library/LibraryDrop.jsx"))};
export const html = (props) => renderToStaticMarkup(createElement(NeedLook, props));
`);
try {
  execFileSync(path.join(fe, "node_modules/.bin/rolldown"), [entry, "-f", "esm", "--moduleTypes", ".css=empty", "-o", path.join(dir, "out.mjs")], { cwd: fe, stdio: "pipe" });
  const { html } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);
  const out = html({ drop, busy: "", onChange: () => {}, money: (v) => `$${v}`, waiting: true });
  assert.match(out, /Waiting for a look/);
  assert.match(out, /The price is right \(all 3\)/, "the group's own fix, for all three");
  assert.equal((out.match(/<tr>/g) || []).length, 6, "the header and five rows (two more behind Show more)");
  // the group's rows are settled by its own buttons; the two rows of their own shown have theirs
  assert.equal((out.match(/>The price is right</g) || []).length, 2, "each row of its own has its fix");
  assert.equal((out.match(/>Leave it out</g) || []).length, 2);
  assert.match(out, /Leave all out \(all 3\)|Leave it out \(all 3\)/);
  assert.match(out, /data-list-more=""/, "Show more under them");
  assert.match(out, /aria-label="Price for Example trim 1"/, "the price is editable in place, as in the review");
  // the review itself (not waiting) still lists every row
  const review = html({ drop, busy: "", onChange: () => {}, money: (v) => `$${v}` });
  assert.equal((review.match(/<tr>/g) || []).length, 8);
  assert.match(review, /Need a look/);
  assert.doesNotMatch(review, /data-list-more/);
} finally { fs.rmSync(dir, { recursive: true, force: true }); }
console.log("library drop waiting rows ok");
process.exit(0);   // react-dom/server leaves a handle open
