// Sizes and totals for the systems tracer's runs on the canvas (Pick a run, Point at a run).

// A pipe or conduit size as the drawing writes it: 0.75 → 3/4, 1.5 → 1-1/2, 2 → 2.
export function inchWords(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  const whole = Math.floor(n + 1e-9), frac = n - whole;
  const parts = [[1 / 8, "1/8"], [1 / 4, "1/4"], [3 / 8, "3/8"], [1 / 2, "1/2"], [5 / 8, "5/8"], [3 / 4, "3/4"], [7 / 8, "7/8"]];
  const f = parts.find(([q]) => Math.abs(q - frac) < 0.01);
  if (frac < 0.01) return String(whole);
  if (!f) return String(+n.toFixed(2));
  return whole ? `${whole}-${f[1]}` : f[1];
}

// The tracer's size keys in the drawing's words: pipe:1.5 → 1-1/2", rect:24x12 → 24x12, round:16 → 16" round.
export function runSizeWords(k) {
  if (!k || k === "unsized") return "unsized";
  const [kind, v] = String(k).split(":");
  return kind === "rect" ? v : kind === "round" ? `${inchWords(v)}" round` : `${inchWords(v)}"`;
}

// LF by size over the ticked runs, largest first.
export function tickedTotals(items) {
  const by = {};
  for (const it of items) if (it.on) for (const [k, v] of Object.entries(it.lf_by_size || {})) by[k] = (by[k] || 0) + v;
  return Object.entries(by).sort((a, b) => b[1] - a[1]);
}

// A run's fittings the way an estimator counts them: "2 elbows · 1 tee"; "" when none.
export function fittingWords(f) {
  if (!f) return "";
  const part = (n, one) => (n ? `${n} ${one}${n === 1 ? "" : "s"}` : "");
  return [part(f.elbows || 0, "elbow"), part(f.tees || 0, "tee")].filter(Boolean).join(" · ");
}

// Fittings over the ticked runs.
export function tickedFittings(items) {
  const out = { tees: 0, elbows: 0 };
  for (const it of items) if (it.on && it.fittings) { out.tees += it.fittings.tees || 0; out.elbows += it.fittings.elbows || 0; }
  return out;
}

// A condition's committed runs by system and size (from the tracer's reading saved on each run), with their fittings:
// what an estimator reads off the takeoff as "CW 3/4": 50 LF, CW 1": 20 LF; 3 elbows · 1 tee". null when none of the
// condition's runs came from the tracer.
export function runBreakdown(shapes, condId) {
  const rows = new Map();
  const fits = { tees: 0, elbows: 0 };
  let traced = false, other = 0;
  for (const s of shapes || []) {
    if (s.condition_id !== condId || s.measure_role !== "linear") continue;
    const o = s.origin || {};
    if (!o.size && !o.system && !o.fittings) { other += Number(s.computed?.perimeter_lf) || 0; continue; }
    traced = true;
    const key = `${o.system || ""}|${o.size || "unsized"}`;
    const lf = Number(s.computed?.perimeter_lf) || 0;
    const r = rows.get(key) || { system: o.system || "", size: o.size || "unsized", lf: 0, runs: 0 };
    r.lf += lf; r.runs += 1;
    rows.set(key, r);
    if (o.fittings) { fits.tees += o.fittings.tees || 0; fits.elbows += o.fittings.elbows || 0; }
  }
  if (!traced) return null;
  // the condition's other lines (drawn where no run is drawn), so the rows add up to the condition's LF
  return { rows: [...rows.values()].sort((a, b) => b.lf - a.lf), fittings: fits, other };
}

// one system under its drawings' several names (the benchmark's families): a
// sanitary run tagged SS on one leg and read SSWR off its CAD layer on the next is one system
const FAMILY = {};
for (const [canon, names] of [["CW", ["CW", "DCW"]], ["HW", ["HW", "DHW"]], ["HWR", ["HWR", "DHR", "DHWR", "HHWR"]],
  ["HWS", ["HWS", "HHWS", "HWSR"]], ["CHWS", ["CHWS", "CHWSR", "CHWS/R"]], ["G", ["G", "NG", "GAS"]],
  ["STM", ["ST", "STM", "STORM", "SD", "STS", "SW", "DT"]], ["SAN", ["SS", "SAN", "SANITARY", "SSWR", "SANR", "SEWER"]],
  ["W", ["W", "WL", "WTR", "WATER"]], ["FP", ["FP", "FS", "SPR", "SPRINKLER"]]]) for (const n of names) FAMILY[n] = canon;
export const systemFamily = (s) => { const k = String(s || "").toUpperCase().replace(/\s+/g, ""); return FAMILY[k] || k; };

// Accept by system: each ticked run's system matched to the condition whose tag names it ('CW' -> 'CW-1', 'HW' ->
// 'HW 3/4', 'SSWR' -> 'SS-4"'), by family; a system several conditions name, or a run with none, goes to the active
// condition; a system no condition names maps to null (Accept by system makes it a condition of its own).
// {family: condition id | null}
export function systemConditions(items, conditions, activeId) {
  const tokens = (c) => String(`${c.finish_tag || ""} ${c.name || ""}`).toUpperCase().split(/[^A-Z0-9]+/).filter(Boolean).map(systemFamily);
  const out = {};
  for (const it of items) {
    if (!it.on) continue;
    const sys = systemFamily(it.system);
    if (sys in out) continue;
    const hit = sys ? (conditions || []).filter((c) => tokens(c).includes(sys)) : [];
    out[sys] = hit.length === 1 ? hit[0].id : hit.length ? (hit.find((c) => c.id === activeId)?.id || activeId) : sys ? null : activeId;
  }
  return out;
}

// the word each family is drawn with most (by LF over the ticked runs): what a new condition for it is called; a word
// read off a CAD layer ('SSWR' from P-SSWR-PIPE) yields to one written on the drawing ('SS')
export function systemWords(items) {
  const lf = {};
  for (const it of items) {
    if (!it.on || !it.system) continue;
    const fam = systemFamily(it.system), w = String(it.system).toUpperCase();
    (lf[fam] ||= {})[w] = (lf[fam][w] || 0) + (it.total_lf || 0) * (it.system_source === "layer name" ? 0.001 : 1);
  }
  return Object.fromEntries(Object.entries(lf).map(([fam, ws]) => [fam, Object.entries(ws).sort((a, b) => b[1] - a[1])[0][0]]));
}

// a run already committed: the condition of the linear shape on this sheet that lies along most of it (80% of its
// points within ``tol`` of the page), else null - so a run picked twice, by a box or All like this, is not counted twice
export function takenBy(net, shapes, sheetKey, tol = 0.0025) {
  const lines = (shapes || []).filter((s) => s.sheet_id === sheetKey && s.measure_role === "linear" && s.verts_norm?.length >= 2);
  if (!lines.length) return null;
  const pts = [];
  for (const r of net.runs || []) {
    const q = r.points_norm || [];
    q.forEach((p, i) => { pts.push(p); if (i) pts.push([(p[0] + q[i - 1][0]) / 2, (p[1] + q[i - 1][1]) / 2]); });
  }
  if (!pts.length) return null;
  const near = (p, a, b) => {
    const dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy;
    const t = L ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) : 0;
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy) <= tol;
  };
  const hits = new Map();
  for (const p of pts) {
    const s = lines.find((sh) => sh.verts_norm.some((v, i) => i && near(p, sh.verts_norm[i - 1], v)));
    if (s) hits.set(s.condition_id, (hits.get(s.condition_id) || 0) + 1);
  }
  const [best, n] = [...hits].sort((a, b) => b[1] - a[1])[0] || [null, 0];
  return [...hits.values()].reduce((a, b) => a + b, 0) >= 0.8 * pts.length ? best : null;
}

// the elbows a hand-drawn line turns through: each corner that turns more than 30 degrees (page fractions, so the
// sheet's aspect is given as w/h)
export function lineElbows(verts, aspect = 1) {
  let n = 0;
  for (let i = 1; i + 1 < (verts || []).length; i++) {
    const a = [(verts[i][0] - verts[i - 1][0]) * aspect, verts[i][1] - verts[i - 1][1]];
    const b = [(verts[i + 1][0] - verts[i][0]) * aspect, verts[i + 1][1] - verts[i][1]];
    const la = Math.hypot(...a), lb = Math.hypot(...b);
    if (la && lb && (a[0] * b[0] + a[1] * b[1]) / (la * lb) < Math.cos(Math.PI / 6)) n++;
  }
  return n;
}
