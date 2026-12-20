// The canvas conditions rail keeps both a condition's tag and its quantity readable. The tag gives way with an ellipsis
// (its full text is the tooltip) but never below a few characters (trade check 2026-11-21: "EP-1 L1" … "EP-1 L4" all read
// "EP-…"), and the quantity keeps its own width (triage 2026-12-02: "WALL UNTYPED" pushed its 78 LF down to a 3 px sliver
// that read "1"/"7" on the rail).
import fs from "node:fs";
import assert from "node:assert/strict";
const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
// the title is the tag, with a bare code's plain name when it has one (lib/conditionName.js codeSubtitle)
const tag = src.match(/<span data-cond-tag="" title=\{codeSubtitle\(c\) \? `\$\{c\.finish_tag\} · \$\{codeSubtitle\(c\)\}` : c\.finish_tag\} style=\{\{([^}]*)\}\}>\{c\.finish_tag\}/);
assert(tag, "the rail's tag carries its full text as a title");
assert(/flex: "1 1 auto"/.test(tag[1]) && /textOverflow: "ellipsis"/.test(tag[1]), "the tag is the part that gives way, with an ellipsis");
assert(/minWidth: "3\.5em"/.test(tag[1]), "the tag keeps a few characters however long the quantity is");
const qty = src.match(/<span data-cond-qty="" title=.*? style=\{\{([^}]*)\}\}>/);
assert(qty, "the rail's quantity is marked");
assert(/flex: "0 0 auto"/.test(qty[1]), "the quantity never shrinks under a long tag");
assert(/maxWidth: "48%"/.test(qty[1]), "a very long quantity still leaves the tag room");
console.log("condition rail tag: ok");
