// node scripts/test_note_callout.mjs — canvas notes are boxed, wrapped callouts with a capped line count (Michael
// 2026-11-21: an agent note drew as one huge line across the drawing).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { wrapNote, calloutBox, NOTE_WIDTH_CH, NOTE_MAX_LINES } from "../frontend/src/lib/noteCallout.js";
import { noteBoxLines, NOTE_BOX_LINES } from "../frontend/src/lib/annotationTools.js";

let n = 0;
const long = "100B / 111A open into (E) TRAINING at new/existing line: confirm new HM frame in existing wall, not existing door to remain. A611 frame TYPE column blank for all 100-series doors; carry HM frame type F1 per detail 5/A611 until the architect answers the RFI.";
const w = wrapNote(long);
assert.ok(w.lines.length === NOTE_MAX_LINES && w.truncated); n++;
assert.ok(w.lines.every((l) => l.length <= NOTE_WIDTH_CH), w.lines.join("|")); n++;
assert.ok(w.lines.at(-1).endsWith("…")); n++;
assert.deepEqual(wrapNote("short note"), { lines: ["short note"], truncated: false }); n++;
assert.ok(wrapNote("x".repeat(95)).lines.every((l) => l.length <= NOTE_WIDTH_CH)); n++;     // one long token is cut
const b = calloutBox(w.lines);
assert.ok(b.dx > 0 && b.dy < 0 && b.dy + b.h < 0, "the box sits up and right of the anchor, clear of it"); n++;
// the premium ink and the marked-set PDF use the same capped box
const pl = noteBoxLines(long);
assert.ok(pl.length === NOTE_BOX_LINES && pl.at(-1).endsWith("…")); n++;
// the canvas draws every legacy note with NoteCallout (screen-px font, box, leader), never a bare <text> line
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
assert.equal((canvas.match(/<NoteCallout /g) || []).length, 3); n++;
assert.ok(!/fontSize=\{13 \/ tf\.scale\} fontWeight="700" textAnchor="middle" dominantBaseline="central" style=\{\{ pointerEvents: "none" \}\}>\{m\.rfi_id/.test(canvas)); n++;
console.log(`test_note_callout: ${n} assertions passed`);
