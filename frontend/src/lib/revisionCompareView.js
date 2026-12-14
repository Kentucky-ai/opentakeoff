// Compare overlay words and view helpers (revisions 2.1 / 2.3 / 2.7) — pure, no DOM, node-testable
// (scripts/test_revision_compare_view.mjs). The server measures the compare (backend/revision_explain.py,
// revision_raster.py); this says it in the reader's language: the alignment with its measured confidence, the headline
// (changed length at the sheet's scale, revision clouds as hints), and which part of a zoomed sheet is on screen.
import { tx } from "../i18n/index.js";

const r2 = (v) => Math.round(Number(v) || 0);

/** How the sheets were laid on each other, in one line. */
export function alignmentLine(al) {
  if (!al) return "";
  const scaled = Math.abs((al.scale ?? 1) - 1) > 1e-4 || Math.abs(al.rotation || 0) > 1e-3;
  const sr = scaled ? " · " + tx("scale {{scale}} · {{rotation}}°", { scale: Number(al.scale ?? 1).toFixed(4), rotation: Number(al.rotation || 0).toFixed(2) }) : "";
  switch (al.method) {
    case "manual_two_point": return tx("By your two points · scale {{scale22}} · {{rotation22}}°", { scale22: Number(al.scale ?? 1).toFixed(4), rotation22: Number(al.rotation || 0).toFixed(2) });
    case "manual": return tx("By your points");
    case "identity": return tx("No offset found — if the drawing looks doubled, align by two points");
    case "auto_ink": return tx("By matching the scans' ink · offset {{dx2}}, {{dy2}} px", { dx2: r2(al.dx), dy2: r2(al.dy) }) + sr;
    case "auto_linework": return tx("By the sheet's border lines · offset {{dx2}}, {{dy2}} px", { dx2: r2(al.dx), dy2: r2(al.dy) }) + sr;
    default: return tx("By the drawing frame · offset {{dx2}}, {{dy2}} px", { dx2: r2(al.dx), dy2: r2(al.dy) }) + sr;
  }
}

/** The compare's one-line result: changed linework by length at the sheet's scale (lines without one), clouds apart. */
export function compareHeadline(data) {
  if (!data) return "";
  const st = data.stats || {};
  if (data.method === "raster") {
    if (st.changed_pixels == null) return tx("Scan: compared as pixels at {{dpi}} dpi.", { dpi: data.dpi });
    return tx("Scan: compared as pixels at {{dpi}} dpi · {{n}} changed pixels.", { dpi: data.dpi, n: r2(st.changed_pixels).toLocaleString() });
  }
  let s;
  if (st.removed_length != null && st.added_length != null && (st.removed_len_px || st.added_len_px)) {
    // one side empty reads as such, never "0.00 in on the sheet removed" (H07 verify, a schedule that only gained a row)
    if (!st.removed_len_px) s = tx("Linework changed: {{added}} added, nothing removed.", { added: st.added_length });
    else if (!st.added_len_px) s = tx("Linework changed: {{removed}} removed, nothing added.", { removed: st.removed_length });
    else s = tx("Linework changed: {{removed}} removed, {{added}} added.", { removed: st.removed_length, added: st.added_length });
  } else if (st.removed_len_px === 0 && st.added_len_px === 0) {
    s = tx("No linework changed.");
  } else {
    s = tx("{{removed_count}} {{v1}} removed, {{added_count}} added, {{unchanged_count}} unchanged.", {
      removed_count: st.removed_count, v1: st.removed_count === 1 ? tx("line") : tx("lines"), added_count: st.added_count, unchanged_count: st.unchanged_count });
  }
  const clouds = (data.hints || []).filter((h) => h.kind === "cloud").length;
  if (clouds) s += " " + (clouds === 1 ? tx("1 revision cloud (a hint, not counted).") : tx("{{n}} revision clouds (hints, not counted).", { n: clouds }));
  const out = st.regions_outside_cloud || 0;
  if (clouds && out) s += " " + (out === 1 ? tx("1 change outside any cloud.") : tx("{{n}} changes outside any cloud.", { n: out }));
  return s;
}

/** The part of the base sheet on screen ([x0, y0, x1, y1], 0..1), padded by `pad` of its span; null when off the sheet. */
export function visibleBox(view, vw, vh, W, H, pad = 0.15) {
  if (!view || !W || !H || !(view.s > 0)) return null;
  const x0 = (0 - view.x) / view.s / W, y0 = (0 - view.y) / view.s / H;
  const x1 = (vw - view.x) / view.s / W, y1 = (vh - view.y) / view.s / H;
  const px = (x1 - x0) * pad, py = (y1 - y0) * pad;
  const cl = (v) => Math.max(0, Math.min(1, v));
  const b = [cl(x0 - px), cl(y0 - py), cl(x1 + px), cl(y1 + py)];
  return b[2] - b[0] > 0.002 && b[3] - b[1] > 0.002 ? b : null;
}

/** A sheet's file and page: "addendum_01.pdf#2" → "addendum_01 p.2". */
export function filePage(k) {
  const m = String(k || "").match(/^(.*?)(?:\.pdf)?(?:#(\d+))?$/i);
  return `${m[1]} p.${m[2] || 1}`;
}

/**
 * "A2.1 addendum_01 p.2": a sheet's label with its file and page said once. The label usually carries them already (the
 * Compare header read "A2.1 addendum_01 p.2 · addendum_01 p.2"), and the earlier issue showed no sheet number (H03-B09).
 */
export function sheetWithFile(labelOf, k) {
  const fp = filePage(k), l = String(labelOf?.(k) || "").trim();
  if (!l || l === k) return fp;
  return l.includes(fp) ? l : `${l} · ${fp}`;
}
