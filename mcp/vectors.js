// Wall-run distiller for get_sheet_vectors — presentation reduction ONLY.
//
// Turns a raw sheet-vectors reply (flat normalized segs + flags + widths) into
// merged straight RUNS a model can build a polygon from: no mask, no flood, no
// ring, and every emitted coordinate is the endpoint's own normalized value
// passed through untouched (merging happens on the fixed axis in point space).
//
// TWIN: backend/agent_tools.py `_view_sheet_vectors` is the same reduction for
// the in-app chat agent. The two are pinned against the same fixture segments
// (scripts/test_vectors.mjs ↔ backend/tests/test_assistant_tools.py) — if they
// drift, delete the divergence, don't reconcile it. Emits CSV-style rows
// because a JSON array costs ~10 chars per number.
//
// Flag bits from backend/sheet_image.py (keep in lockstep).
const SEG_CURVE = 1, SEG_CLIP = 2, SEG_FILLONLY = 4;
const SLIVER_PT = 0.6;   // the thickest filled sliver read as a line (twin: agent_tools._SLIVER_PT)

export function distillRuns(vec, opts = {}) {
  const { min_width_pt = 0, min_len_ft = 1.0, max_runs = 240 } = opts;
  if (vec?.truncated) {
    throw new Error(
      `${vec.seg_total ?? "?"} segments in this crop exceed the ${vec.seg_count ?? "?"}-segment ` +
      "budget — the payload is truncated and a partial wall set is a leaking polygon. " +
      "Halve the crop (one room, not one wing) and re-call.");
  }
  const [W, H] = vec?.page_pt || [0, 0];
  if (!W || !H) return vec;
  const segs = vec.segs || [], flags = vec.flags || [], widths = vec.widths || [];
  const ftPerPt = Number(vec.ft_per_pt || 0);
  const cap = Math.max(20, Math.min(600, max_runs | 0 || 240));
  // length floor in POINTS: from feet when calibrated, else a fixed 8-pt floor
  const minLenPt = ftPerPt ? min_len_ft / ftPerPt : 8.0;

  const hbuf = new Map(), vbuf = new Map(), diags = [];
  const counts = { curve: 0, dropped_thin: 0, dropped_short: 0, dropped_nonstroke: 0, from_fill: 0 };
  let thinMax = 0;     // the heaviest stroke min_width_pt dropped
  const fillsH = [], fillsV = [];   // [fixed_pt, from_pt, to_pt] of filled, never-stroked axis edges

  for (let i = 0; i + 3 < segs.length; i += 4) {
    const j = i / 4;
    const fl = flags[j] || 0, w = Number(widths[j] || 0);
    if (fl & SEG_CLIP) { counts.dropped_nonstroke++; continue; }
    if (fl & SEG_CURVE) { counts.curve++; continue; }
    if (fl & SEG_FILLONLY) {   // held back, then paired into a sliver line below
      const x1p = segs[i] * W, y1p = segs[i + 1] * H, x2p = segs[i + 2] * W, y2p = segs[i + 3] * H;
      if (Math.abs(y2p - y1p) < 0.5) fillsH.push([(y1p + y2p) / 2, Math.min(x1p, x2p), Math.max(x1p, x2p)]);
      else if (Math.abs(x2p - x1p) < 0.5) fillsV.push([(x1p + x2p) / 2, Math.min(y1p, y2p), Math.max(y1p, y2p)]);
      else counts.dropped_nonstroke++;
      continue;
    }
    if (min_width_pt && w < min_width_pt) { counts.dropped_thin++; thinMax = Math.max(thinMax, w); continue; }
    const x1p = segs[i] * W, y1p = segs[i + 1] * H, x2p = segs[i + 2] * W, y2p = segs[i + 3] * H;
    const dx = Math.abs(x2p - x1p), dy = Math.abs(y2p - y1p);
    if (Math.max(dx, dy) < minLenPt) { counts.dropped_short++; continue; }
    if (dy < 0.5) {                       // horizontal: constant y, 0.5-pt bucket
      const key = Math.round(y1p + y2p);
      if (!hbuf.has(key)) hbuf.set(key, []);
      hbuf.get(key).push([Math.min(x1p, x2p), Math.max(x1p, x2p), w]);
    } else if (dx < 0.5) {                // vertical: constant x
      const key = Math.round(x1p + x2p);
      if (!vbuf.has(key)) vbuf.set(key, []);
      vbuf.get(key).push([Math.min(y1p, y2p), Math.max(y1p, y2p), w]);
    } else {
      diags.push([segs[i], segs[i + 1], segs[i + 2], segs[i + 3], Math.hypot(dx, dy), w]);
    }
  }

  // Revit-style sliver lines: two filled edges at most SLIVER_PT apart that overlap and run at least 4x that gap are one
  // line, their centerline with the gap as its width (exempt from the width floor); any other fill edge stays out.
  const slivers = (fills, buf) => {
    fills.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
    const used = fills.map(() => false);
    for (let a = 0; a < fills.length; a++) {
      if (used[a]) continue;
      const [fa, a0, a1] = fills[a];
      for (let b = a + 1; b < fills.length; b++) {
        const [fb, b0, b1] = fills[b];
        if (fb - fa > SLIVER_PT) break;
        const lo = Math.max(a0, b0), hi = Math.min(a1, b1), shorter = Math.min(a1 - a0, b1 - b0);
        if (used[b] || shorter <= 0 || hi - lo < 0.75 * shorter) continue;
        const gap = fb - fa, length = Math.max(a1, b1) - Math.min(a0, b0);
        if (length < Math.max(minLenPt, 4 * gap)) continue;
        used[a] = used[b] = true;
        counts.from_fill++;
        const key = Math.floor(2 * ((fa + fb) / 2) + 0.5);
        if (!buf.has(key)) buf.set(key, []);
        buf.get(key).push([Math.min(a0, b0), Math.max(a1, b1), gap]);
        break;
      }
    }
    counts.dropped_nonstroke += used.filter((u) => !u).length;
  };
  slivers(fillsH, hbuf);
  slivers(fillsV, vbuf);

  const merge = (buf) => {
    const out = [];
    for (const [key, spans] of buf) {
      spans.sort((a, b) => a[0] - b[0]);
      let cur = spans[0].slice();
      for (let k = 1; k < spans.length; k++) {
        const s = spans[k];
        if (s[0] <= cur[1] + 0.5) {                 // overlapping / abutting
          cur[1] = Math.max(cur[1], s[1]);
          cur[2] = Math.max(cur[2], s[2]);          // keep the heaviest stroke
        } else { out.push([key / 2, ...cur]); cur = s.slice(); }
      }
      out.push([key / 2, ...cur]);
    }
    return out;
  };
  const ft = (lenPt) => (ftPerPt ? (lenPt * ftPerPt).toFixed(1) : "");
  const f5 = (n) => n.toFixed(5);

  let rows = [];                                    // [len_pt, csv, axis]
  for (const [fixedPt, a, b, w] of merge(hbuf)) {
    if (b - a < minLenPt) { counts.dropped_short++; continue; }
    rows.push([b - a, `h,${f5(fixedPt / H)},${f5(a / W)},${f5(b / W)},${ft(b - a)},${w.toFixed(2)}`, "h"]);
  }
  for (const [fixedPt, a, b, w] of merge(vbuf)) {
    if (b - a < minLenPt) { counts.dropped_short++; continue; }
    rows.push([b - a, `v,${f5(fixedPt / W)},${f5(a / H)},${f5(b / H)},${ft(b - a)},${w.toFixed(2)}`, "v"]);
  }
  let drows = diags.map(([x1, y1, x2, y2, lenPt, w]) =>
    [lenPt, `${f5(x1)},${f5(y1)},${f5(x2)},${f5(y2)},${ft(lenPt)},${w.toFixed(2)}`]);

  const capped = rows.length + drows.length > cap;
  if (capped) {                                     // longest-first survives the cap
    rows.sort((a, b) => b[0] - a[0]);
    const dshare = Math.max(0, cap - rows.length);
    rows = rows.slice(0, cap);
    drows = drows.sort((a, b) => b[0] - a[0]).slice(0, dshare);
  }
  rows.sort((a, b) => (a[2] < b[2] ? -1 : a[2] > b[2] ? 1 : a[1] < b[1] ? -1 : 1));
  counts.h = rows.filter((r) => r[2] === "h").length;
  counts.v = rows.filter((r) => r[2] === "v").length;
  counts.d = drows.length;

  const out = {
    sheet: vec.sheet, crop: vec.crop, page_pt: [W, H],
    units_per_px: vec.units_per_px ?? null, ft_per_pt: ftPerPt || null,
    frame: "normalized 0..1 of the visual page, origin top-left, y down — the SAME frame " +
           "verts_norm uses. Copy these numbers straight into a polygon.",
    columns: "axis,fixed,from,to,len_ft,w_pt",
    runs: rows.map((r) => r[1]).join("\n"),
    counts, capped,
  };
  if (drows.length) {
    out.diagonal_columns = "x1,y1,x2,y2,len_ft,w_pt";
    out.diagonals = drows.map((r) => r[1]).join("\n");
  }
  if (!ftPerPt) out.note = "sheet not calibrated — len_ft is empty; geometry is still exact";
  if (counts.curve) {
    out.curve_note = `${counts.curve} curved segment(s) in this window are not merged into runs — ` +
      "verify curved walls against a get_sheet_image render and place vertices along the curve from that render";
  }
  if (min_width_pt && thinMax >= 0.8 * min_width_pt) {
    // flooring trade check 2026-11-21: set 011 draws its walls at 0.48 pt and the guidance's 0.5 dropped every wall
    out.thin_note = `strokes up to ${thinMax.toFixed(2)} pt were dropped as thinner than min_width_pt ${min_width_pt}: walls on ` +
      `this sheet may be drawn that thin. Call again with min_width_pt ${thinMax.toFixed(2)}.`;
  }
  if (!segs.length) out.note = "no vector layer in this window — the page is likely a scan; use get_sheet_image with grid";
  return out;
}
