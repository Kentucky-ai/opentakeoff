// Ctrl+K, typing "guide" (W23): "User guide" (the pages search) and "User guide & shortcuts" (the palette's own row) were
// two rows for the same page. A palette row that goes where a search hit already goes is left out (mergePaletteRows).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mergePaletteRows, paletteResults } from "../frontend/src/lib/paletteSearch.js";

const cmds = [
  { id: "guide", label: "User guide & shortcuts", hint: "?", href: "/guide" },
  { id: "setup-guide", label: "Setup guide" },
  { id: "library", label: "Library", hint: "Products, templates, bid sheets", href: "/library" },
];
const hits = paletteResults("guide", {});
assert.ok(hits.some((h) => h.href === "/guide"), "the pages search finds the user guide");
const rows = mergePaletteRows(hits, cmds, "guide");
assert.equal(rows.filter((r) => r.href === "/guide").length, 1, "one row for /guide");
assert.ok(rows.some((r) => r.id === "setup-guide"), "the Setup guide (another place) stays");
assert.deepEqual(mergePaletteRows([], cmds, "guide").map((r) => r.id), ["guide", "setup-guide"], "no hit: the palette's own row answers");
assert.deepEqual(mergePaletteRows([{ id: "x", label: "Library", href: "/elsewhere" }], cmds, "libr").map((r) => r.id), ["x"], "a same-named hit still wins");

const src = readFileSync(new URL("../frontend/src/components/CommandPalette.jsx", import.meta.url), "utf8");
assert.match(src, /cmds\.push\(\{ id: "guide", group: tx\("Account"\), icon: "help", label: tx\("User guide & shortcuts"\), hint: "\?", href: "\/guide", run: \(\) => nav\("\/guide"\) \}\);/);
assert.match(src, /return uniqueById\(mergePaletteRows\(hits, cmds, q\)\);/);
console.log("palette: one row per page: ok");
