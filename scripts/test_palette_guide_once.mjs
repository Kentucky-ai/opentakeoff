// Retest G8: Ctrl+K listed "User guide & shortcuts" four times (two rows shared the id "guide", which is the React key,
// so re-renders left stale copies), and showed ⌘F on a computer that is not a Mac.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { platformShortcut } from "../frontend/src/lib/canvasFeedback.js";

const src = readFileSync(new URL("../frontend/src/components/CommandPalette.jsx", import.meta.url), "utf8");
const ids = [...src.matchAll(/cmds\.(?:push|unshift)\(\{ id: "([^"]+)"/g)].map((m) => m[1]);
assert.ok(ids.length > 10, "the palette's fixed rows were read");
assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), [], "every fixed row has its own id");
assert.equal(ids.filter((id) => id === "guide").length, 1);
assert.match(src, /if \(!q\.trim\(\)\) return uniqueById\(cmds\);/, "no id is rendered twice");
assert.match(src, /return uniqueById\(mergePaletteRows\(hits, cmds, q\)\);/);
// the same rule, run here
const body = /export function uniqueById\(rows\) \{([^]*?)\n\}/.exec(src)[1];
const uniqueById = new Function("rows", body);
assert.deepEqual(uniqueById([{ id: "a", n: 1 }, { id: "b" }, { id: "a", n: 2 }]).map((r) => r.n ?? r.id), [1, "b"]);

// ⌘F reads Ctrl+F off a Mac, in the palette and on the sheets grid's Find button
assert.match(src, /hint: platformShortcut\(tx\("A tag, room or note on every sheet · ⌘F"\)\)/);
assert.equal(platformShortcut("A tag, room or note on every sheet · ⌘F", false), "A tag, room or note on every sheet · Ctrl+F");
assert.equal(platformShortcut("· ⌘F", true), "· ⌘F");
const gallery = readFileSync(new URL("../frontend/src/components/SheetGallery.jsx", import.meta.url), "utf8");
assert.match(gallery, /title=\{platformShortcut\(tx\("Find in drawings — search every sheet's text for a tag, room or note \(⌘F\)"\)\)\}/);
console.log("palette: guide once, Ctrl+F off a Mac: ok");
