// The canvas conditions rail keeps a condition's tag readable: the tag keeps its width (up to 62 %) with its full text
// as a tooltip, and the quantity beside it gives way (trade check 2026-11-21: "EP-1 L1" … "EP-1 L4" all read "EP-…").
import fs from "node:fs";
import assert from "node:assert/strict";
const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const tag = src.match(/<span data-cond-tag="" title=\{c\.finish_tag\} style=\{\{([^}]*)\}\}>\{c\.finish_tag\}<\/span>/);
assert(tag, "the rail's tag carries its full text as a title");
assert(/flex: "1 0 auto"/.test(tag[1]) && /maxWidth: "62%"/.test(tag[1]), "the tag does not shrink before the quantity");
console.log("condition rail tag: ok");
