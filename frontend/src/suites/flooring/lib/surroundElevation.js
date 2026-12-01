// What a SURROUND adds to the developed elevation (lib/wallElevationSvg.js): the floor, the
// fixture under the tile band (the tub or the shower pan, named from the documents), the AFF
// datums an installer sets out from (tub rim / top of tile), a niche's sill AFF, and a small
// plan key of the alcove. Plus the builder's printable sheet: plan key + elevation + parts.
//
// Tread (Kentucky-ai/tread @8fc808c) showed a shower only as a 3D snapshot with
// dimensions — no elevation an installer can set out from (scope 06 S7). This is that sheet,
// drawn from the same wall model the quantities come from. Pure strings, no DOM.
import { dimLabel } from "../../../lib/units.js";
import { PARTS_CODE_SOURCE } from "./showerParts.js";

const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const f2 = (v) => (Math.round(v * 100) / 100).toFixed(2);
const n1 = (v) => (Math.round((Number(v) || 0) * 10) / 10).toLocaleString("en-US");

/** The datum the band sits on (feet above the finished floor): the builder's, else any face's. */
export function datumOf(wall) {
  const s = wall?.surround;
  if (s && Number(s.base_aff_ft) > 0) return Number(s.base_aff_ft);
  return Math.max(0, ...(wall?.faces || []).map((f) => Number(f.baseAff) || 0));
}
/** How far below v = 0 the drawing must reach (feet): down to the finished floor. */
export function belowFt(wall) { return datumOf(wall); }

// a dimension tick + text, vertical, at x
function vdim(x, y0, y1, text, side = -1) {
  const tx = x + side * 5;
  return `<path d="M${f2(x - 4)} ${f2(y0)}H${f2(x + 4)}M${f2(x - 4)} ${f2(y1)}H${f2(x + 4)}M${f2(x)} ${f2(y0)}V${f2(y1)}" stroke="#374151" stroke-width=".7"/>`
    + `<text x="${f2(tx)}" y="${f2((y0 + y1) / 2)}" text-anchor="middle" fill="#111827" font-size="9.5" transform="rotate(-90 ${f2(tx)} ${f2((y0 + y1) / 2)})">${esc(text)}</text>`;
}
// an AFF datum marker (the architect's ▽ with the elevation) at the left margin
function datum(x0, x1, y, text, strong = false) {
  return `<line x1="${f2(x0)}" y1="${f2(y)}" x2="${f2(x1)}" y2="${f2(y)}" stroke="#1b2a41" stroke-width="${strong ? 1 : 0.6}" stroke-dasharray="${strong ? "" : "6 3"}" data-datum="1"/>`
    + `<path d="M${f2(x0 - 16)} ${f2(y - 7)}h10l-5 7z" fill="#1b2a41"/>`
    + `<text x="${f2(x0 - 19)}" y="${f2(y - 1)}" text-anchor="end" fill="#1b2a41" font-size="9.5" font-weight="700">${esc(text)}</text>`;
}

/**
 * SVG fragments for a surround wall, in the elevation's frame.
 * frame: { X(u), Y(v), s (px/ft), L (ft), ML, MT, Hmax }
 */
export function surroundDecor(wall, frame) {
  const sp = wall?.surround;
  const base = datumOf(wall);
  if (!sp && !(base > 0)) return "";
  const { X, Y, s, L } = frame;
  const out = [];
  const y0 = Y(0), yFloor = Y(-base), top = sp && Number(sp.top_aff_ft) > 0 ? Number(sp.top_aff_ft) : base + Math.max(...wall.faces.map((f) => f.h));
  // the finished floor
  out.push(`<line x1="${f2(X(0) - 30)}" y1="${f2(yFloor)}" x2="${f2(X(L) + 30)}" y2="${f2(yFloor)}" stroke="#111827" stroke-width="1.6"/>`);
  out.push(`<pattern id="gnd-${esc(wall.index)}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" stroke="#9ca3af" stroke-width="1"/></pattern>`);
  out.push(`<rect x="${f2(X(0) - 30)}" y="${f2(yFloor)}" width="${f2(L * s + 60)}" height="5" fill="url(#gnd-${esc(wall.index)})"/>`);
  // the fixture between the floor and the band: the tub / pan, named as the documents name it
  if (base > 0.05) {
    const fx = sp?.fixture;
    const label = sp?.kind === "shower" ? "SHOWER PAN" : sp?.kind === "backsplash" ? "COUNTER" : "TUB";
    out.push(`<rect x="${f2(X(0))}" y="${f2(y0)}" width="${f2(L * s)}" height="${f2(yFloor - y0)}" fill="#eef2f7" stroke="#6b7280" stroke-width=".9" data-fixture="${esc(label)}"/>`);
    out.push(`<line x1="${f2(X(0))}" y1="${f2(y0 + 3)}" x2="${f2(X(L))}" y2="${f2(y0 + 3)}" stroke="#9ca3af" stroke-width=".6"/>`);
    const txt = `${label}${fx?.label ? ` — ${fx.label}` : ""}`;
    const tall = yFloor - y0 >= 30;
    out.push(`<text x="${f2(X(L / 2))}" y="${f2((y0 + yFloor) / 2 + (tall ? -2 : 4))}" text-anchor="middle" fill="#374151" font-size="10" font-weight="700">${fx?.source ? `<title>${esc(fx.source)}</title>` : ""}${esc(txt)}</text>`);
    // the citation under the name when the fixture band has room; a thin pan keeps it as a tooltip
    if (fx?.source && tall) out.push(`<text x="${f2(X(L / 2))}" y="${f2((y0 + yFloor) / 2 + 11)}" text-anchor="middle" fill="#6b7280" font-size="9">${esc(fx.source)}</text>`);
  } else if (sp?.kind === "shower") {
    // a tiled pan: the floor itself (the pan tile is a floor finish)
    out.push(`<text x="${f2(X(L / 2))}" y="${f2(yFloor + 16)}" text-anchor="middle" fill="#6b7280" font-size="9.5">${esc(sp.pan?.kind === "tile" ? "tiled shower floor (floor finish)" : "shower floor")}</text>`);
  }
  // datums at the left
  const xl = X(0) - 34, xr = X(L) + 20;
  out.push(datum(xl, xr, yFloor, "0'-0\" FF", true));
  if (base > 0.05) out.push(datum(xl, xr, y0, `+${dimLabel(base)} AFF${sp?.kind === "tub" ? " rim" : ""}`));
  out.push(datum(xl, xr, Y(top - base), `+${dimLabel(top)} AFF`));
  // niche sills AFF (the installer sets the niche off the floor, not off the rim)
  for (const f of wall.faces) for (const nc of f.niches || []) {
    if (!(nc.w > 0 && nc.h > 0)) continue;
    const x = X(nc.u1) + 8;
    out.push(vdim(x, yFloor, Y(nc.sill), `${dimLabel(base + nc.sill)} AFF`, 1));
  }
  // a plan key of the alcove, top-right: the U, the fixture, the viewer's arrow
  if (Array.isArray(wall.planPts) && wall.planPts.length >= 2 && !wall.closed) {
    const pts = wall.planPts;
    const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
    const minx = Math.min(...xs), maxx = Math.max(...xs), miny = Math.min(...ys), maxy = Math.max(...ys);
    const span = Math.max(maxx - minx, maxy - miny, 1);
    // in the right margin beside the band's top, clear of the title and the trim labels
    const K = 64 / span, ox = X(L) + 44, oy = frame.MT - 6;
    const P = (p) => [ox + (p.x - minx) * K, oy + (p.y - miny) * K];
    const d = pts.map((p, i) => `${i ? "L" : "M"}${f2(P(p)[0])} ${f2(P(p)[1])}`).join("");
    out.push(`<g data-plan-key="1"><rect x="${f2(ox - 8)}" y="${f2(oy - 6)}" width="${f2(span * K + 16)}" height="${f2(span * K + 20)}" fill="#fff" stroke="#d1d5db"/>`);
    if (pts.length >= 3) out.push(`<path d="${d}Z" fill="#eef2f7" stroke="none"/>`);
    out.push(`<path d="${d}" fill="none" stroke="#1b2a41" stroke-width="2.2" stroke-linejoin="miter"/>`);
    out.push(`<text x="${f2(ox + (span * K) / 2)}" y="${f2(oy + span * K + 11)}" text-anchor="middle" fill="#6b7280" font-size="8.5">PLAN KEY</text></g>`);
  }
  return out.join("");
}

/**
 * The builder's printable sheet for one surround (or a whole job's): per wall, the elevation,
 * its tiled SF / trim / band, then the job's parts table. `svgOf(wall)` is the elevation drawer.
 */
export function surroundSheetHtml({ project = "", date = new Date().toISOString().slice(0, 10), walls = [], svgOf, parts = null }) {
  const pages = walls.map((w) => {
    const s = parts?.surrounds?.find((x) => x.wall?.id === w.id);
    const facts = s ? `<table><tbody>
<tr><th>kind</th><td>${esc(s.kind)}</td><th>copies</th><td>${s.copies}</td><th>tiled SF (one)</th><td>${n1(s.tiledSf)}</td></tr>
<tr><th>run</th><td>${dimLabel(s.runFt)}</td><th>height</th><td>${dimLabel(s.heightFt)}</td><th>waterproofing</th><td>${esc(s.system || "—")} (${esc(s.systemSource || "")}${s.carried ? ", carried" : ""})</td></tr>
<tr><th>seam band (one)</th><td colspan="5">${n1(s.bandLf)} LF — ${esc(Object.entries(s.band).filter(([, v]) => v > 0).map(([k, v]) => `${k} ${n1(v)}`).join(" · "))}</td></tr>
</tbody></table>` : "";
    return `<section class="pg"><header><b>${esc(project)}</b> — ${esc(w.name)} ${esc(w.label || "")}<span>${esc(date)}</span></header>${svgOf(w)}${facts}</section>`;
  }).join("");
  const rows = (parts?.order || []).map((l) => `<tr><td>${esc(l.group)}</td><td>${esc(l.code)}</td><td>${esc(l.desc)}</td><td style="text-align:right"><b>${esc(l.qty)}</b></td><td>${esc(l.unit)}</td><td>${esc(l.source || "")}${l.carried ? " ⚑" : ""}</td><td>${esc(l.need || l.note || "")}</td></tr>`).join("");
  const dec = (parts?.decisions || []).map((d) => `<li><b>${esc(d.body.title)}</b> — ${esc(d.body.context)}</li>`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(project)} — surrounds</title><style>
body{font:12px ui-monospace,Menlo,monospace;color:#111827;margin:0;background:#fff}
.pg{page-break-after:always;padding:18px 22px}
header{display:flex;justify-content:space-between;border-bottom:2px solid #1b2a41;padding-bottom:6px;margin-bottom:8px;font-size:13px}
table{border-collapse:collapse;margin-top:8px;width:100%}td,th{border:1px solid #d1d5db;padding:3px 6px;text-align:left}th{background:#f3f4f6}
svg{max-width:100%;height:auto}@page{size:17in 11in;margin:.4in}
</style></head><body>${pages}<section class="pg"><header><b>${esc(project)}</b> — surround parts (quantities only; ⚑ = carried until a decision is answered)<span>${esc(date)}</span></header>
<table><thead><tr><th>group</th><th>code</th><th>item</th><th>qty</th><th>unit</th><th>from</th><th>basis</th></tr></thead><tbody>${rows || `<tr><td colspan="7">no parts</td></tr>`}</tbody></table>
${dec ? `<h3>Open decisions</h3><ul>${dec}</ul>` : ""}
<p>Drawn from the app's wall model. Codes from the ${esc(PARTS_CODE_SOURCE)}; no prices.</p></section></body></html>`;
}
