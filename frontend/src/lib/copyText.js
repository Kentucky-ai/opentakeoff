// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
// see THIRD-PARTY-NOTICES.md.
// Copy text from a box or a whole page in reading order (ported from the open-source app's Copy-text marquee,
// web/src/lib/copyText.ts + sheets.extractRegionText at 7e3986b, 2026-11-20).
//
// No-free-indexing rule: reading what a plan says is the Plan Indexer's, so the canvas hands this module the words the
// Plan Indexer serves for the one page in view (read on demand, the moment the person drags a box or asks for the page),
// shaped as text items by lib/servedPlanText.js. The browser never calls pdf.js getTextContent here: without the Plan
// Indexer the tool says so (e2e/served-plan-text.mjs counts the calls). Nothing is stored, no other page is read, and
// there is no OCR here: a sheet the indexer read no text on says so instead of guessing.
//
// Tokens are textlines.js's {str, x, y (baseline), h, w?, ang?} in the page's rendered px (y down).
import { assembleLines, linesToText } from "./textlines.js";
import { tx } from "../i18n/index.js";

const mul = (m, n) => [m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1], m[0] * n[2] + m[2] * n[3],
  m[1] * n[2] + m[3] * n[3], m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5]];

/** The text-layer runs whose baseline start lies in `rect` {x0,y0,x1,y1} (rendered px), or every run with rect null.
 *  `boxIntersects` takes a run whose glyph box touches the rect (the open-source option). */
export function regionTokens(content, transform, rect, { boxIntersects = false } = {}) {
  const vs = Math.hypot(transform[0], transform[1]) || 1;
  const r = rect && { x0: Math.min(rect.x0, rect.x1), x1: Math.max(rect.x0, rect.x1), y0: Math.min(rect.y0, rect.y1), y1: Math.max(rect.y0, rect.y1) };
  const out = [];
  for (const it of content?.items || []) {
    const str = it.str || "";
    if (!str.trim() || !it.transform) continue;
    const t = mul(transform, it.transform);
    const x = t[4], y = t[5], h = Math.hypot(t[2], t[3]) || (it.height || 0) * vs;
    const w = it.width && it.width > 0 ? it.width * vs : undefined;
    const rad = Math.atan2(t[1], t[0]);
    const ang = ((rad * 180 / Math.PI % 360) + 360) % 360;
    if (r) {
      if (boxIntersects) {
        const dx = Math.cos(rad), dy = Math.sin(rad), ux = dy * h, uy = -dx * h, len = w ?? str.length * 0.6 * h;
        const xs = [x, x + dx * len, x + ux, x + dx * len + ux], ys = [y, y + dy * len, y + uy, y + dy * len + uy];
        if (Math.max(...xs) < r.x0 || Math.min(...xs) > r.x1 || Math.max(...ys) < r.y0 || Math.min(...ys) > r.y1) continue;
      } else if (x < r.x0 || x > r.x1 || y < r.y0 || y > r.y1) continue;
    }
    out.push(w === undefined ? { str, x, y, h, ang } : { str, x, y, h, w, ang });
  }
  return out;
}

/** Text of a box (rect) or the page (rect null), lines top→bottom, words left→right, TAB across a column gap. */
export function copyTextFrom(content, transform, rect = null) {
  const { lines, skipped } = assembleLines(regionTokens(content, transform, rect));
  const text = linesToText(lines);
  return { text, lineCount: lines.length, skipped: skipped.length, scope: rect ? "box" : "page" };
}

/** What the person is told when nothing was copied. Text layer only: a scan says so. */
export function emptyMessage(o, pageHasText) {
  const where = o.scope === "box" ? "in that box" : "on this sheet";
  if (o.skipped) return tx("Only rotated text {{where}} ({{skipped}} rotated run{{v1}}: dimension strings, vertical headers) — nothing reads left to right.", { where, skipped: o.skipped, v1: o.skipped === 1 ? "" : "s" });
  if (!pageHasText) return tx("This sheet has no text layer (a scan or a flattened export), so there's no text to copy. The Plan Indexer reads scanned sheets.");
  return o.scope === "box" ? tx("No text in that box.") : tx("No text on this sheet.");
}

/** Write to the clipboard; true if it took. writeText is called before the first await, so a caller inside a click is
 *  still inside its activation. A missing clipboard or a refusal is false, never a throw. */
export async function deliverCopy(text, clipboard) {
  let pending;
  try {
    if (!clipboard || typeof clipboard.writeText !== "function") return false;
    pending = clipboard.writeText(text);
  } catch { return false; }
  try { await pending; return true; } catch { return false; }
}

/** The receipt's Copy button: select the textarea and execCommand("copy") inside the click, then the clipboard again. */
export async function retryCopy(text, env) {
  env.select();
  let copied = false;
  try { copied = !!env.execCopy(); } catch { copied = false; }
  if (copied) return true;
  return deliverCopy(text, env.clipboard);
}

export const PREVIEW_CHARS = 220;
export const previewOf = (text) => (text.length > PREVIEW_CHARS ? `${text.slice(0, PREVIEW_CHARS)}…` : text);
export const RECEIPT_MS = 7000;

export function makeReceipt(o, { failed, key }) {
  return { text: o.text, lineCount: o.lineCount, preview: previewOf(o.text), reader: "Text layer", skipped: o.skipped,
    failed, scope: o.scope, key };
}

/** Esc in the receipt closes it, and goes no further. */
export function receiptKeyDown(e, onClose) {
  if (e.key !== "Escape") return;
  e.preventDefault(); e.stopPropagation();
  onClose();
}
