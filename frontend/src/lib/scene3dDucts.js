// HVAC in 3D: duct runs stood up at ceiling height, sized from the condition, coloured by system; air devices
// (GRDs) as panels at the ceiling, equipment as boxes. Pure (no three), so it runs in node for tests.
//
// What is read (never guessed):
//   size      "12x10", "12 x 10", "12×10" (W × H inches, rectangular) or "12Ø", "Ø12", "12\" dia", "12 rd" (round)
//             from the condition's params.size, else its finish tag, name or description; FLEX with a size = round
//   system    SUPPLY / SA, RETURN / RA, EXHAUST / EA, OUTSIDE AIR / OA, TRANSFER / TA in the same text
//   height    params.elevation_ft = bottom of duct (BOD) above the floor, else the condition's height_ft;
//             unset → a nominal 9'-0" BOD, said in a note (the drawing did not give one)
// A run with no readable size is drawn at a nominal 8" round and noted: drawn honestly, never as a sized duct.
import { toWorldFt } from "./scene3d.js";

export const NOMINAL_BOD_FT = 9;
export const NOMINAL_ROUND_IN = 8;
export const SYSTEM_COLORS = { supply: "#2f7fd8", return: "#2e9e5a", exhaust: "#e07a1f", outside: "#8a5cd0", transfer: "#7c8a99" };

const text = (c) => `${c?.params?.size || ""} ${c?.finish_tag || ""} ${c?.name || ""} ${c?.description || ""}`;
const DUCT_RE = /\bDUCT|\bFLEX\b|\b(SA|RA|EA|OA|TA)\b|SUPPLY AIR|RETURN AIR|EXHAUST AIR|OUTSIDE AIR/i;
const GRD_RE = /\bGRD\b|DIFFUSER|\bGRILLE|\bREGISTER|\b(SD|RG|EG|CD|LD|TG)-?\d/i;
const EQUIP_RE = /\b(RTU|AHU|FCU|VAV|ERV|HRV|DOAS|MAU|EF|CU|HP|UH|FPB)-?\d|ROOF ?TOP UNIT|AIR HANDL|FAN COIL|EXHAUST FAN|HEAT PUMP|CONDENSING UNIT|UNIT HEATER/i;

export const isHvacTrade = (c) => /^(mechanical|hvac|sheet metal|ductwork)/i.test(String(c?.trade || "").trim());
export function isDuctCondition(c) {
  if (!c) return false;
  if (isHvacTrade(c) && !GRD_RE.test(text(c)) && !EQUIP_RE.test(text(c))) return true;
  return DUCT_RE.test(text(c));
}
export const isGrdCondition = (c) => !!c && (isHvacTrade(c) || DUCT_RE.test(text(c)) || GRD_RE.test(text(c))) && GRD_RE.test(text(c));
export const isEquipCondition = (c) => !!c && EQUIP_RE.test(text(c));

export function ductSize(c) {
  const t = text(c);
  const rect = t.match(/(\d+(?:\.\d+)?)\s*["”]?\s*[x×X]\s*(\d+(?:\.\d+)?)/);
  if (rect) return { shape: "rect", wIn: +rect[1], hIn: +rect[2] };
  const rd = t.match(/(\d+(?:\.\d+)?)\s*(?:["”]|IN)?\s*(?:Ø|⌀|ø|DIA\b|ROUND\b|RD\b)/i) || t.match(/(?:Ø|⌀|ø)\s*(\d+(?:\.\d+)?)/);
  if (rd) return { shape: "round", dIn: +rd[1] };
  return null;
}

export function ductSystem(c) {
  const t = text(c).toUpperCase();
  if (/SUPPLY|\bSA\b|\bSD-?\d|^\s*S-?\d/.test(t)) return "supply";
  if (/RETURN|\bRA\b|\bRG-?\d|^\s*R-?\d/.test(t)) return "return";
  if (/EXHAUST|\bEA\b|\bEG-?\d|\bEF-?\d|^\s*E-?\d/.test(t)) return "exhaust";
  if (/OUTSIDE AIR|\bOA\b/.test(t)) return "outside";
  if (/TRANSFER|\bTA\b|\bTG-?\d/.test(t)) return "transfer";
  return null;
}

/** The colour a condition is drawn in on the 3D view, for its legend swatch: an HVAC condition (duct, air device or
 * equipment) with a supply/return/exhaust/outside/transfer system takes that system's colour, as in the scene; anything
 * else keeps its own colour. */
export function legendColor(c) {
  if (!c) return "#7c8a99";
  const hvac = isHvacTrade(c) || isDuctCondition(c) || isGrdCondition(c) || isEquipCondition(c);
  const sys = hvac ? ductSystem(c) : null;
  return (sys && SYSTEM_COLORS[sys]) || c.color || "#7c8a99";
}

export function ductBodFt(c) {
  const e = Number(c?.params?.elevation_ft);
  if (Number.isFinite(e) && e > 0) return { ft: e, nominal: false };
  const h = Number(c?.height_ft);
  if (Number.isFinite(h) && h > 0) return { ft: h, nominal: false };
  return { ft: NOMINAL_BOD_FT, nominal: true };
}

// a cross-section ring (around the run axis, in [across, up] feet) for a size
export function sectionOf(size) {
  if (size?.shape === "rect") {
    const w = size.wIn / 24, h = size.hIn / 12;
    return { ring: [[-w, 0], [w, 0], [w, h], [-w, h]], heightFt: h, widthFt: 2 * w };
  }
  const d = (size?.dIn || NOMINAL_ROUND_IN) / 12, r = d / 2, ring = [];
  for (let i = 0; i < 12; i++) { const a = (i / 12) * 2 * Math.PI; ring.push([r * Math.cos(a), r + r * Math.sin(a)]); }
  return { ring, heightFt: d, widthFt: d };
}

/** shapes on one sheet → { ducts, panels, boxes, ductIds, notes, stats } in world feet (x, y plan; z up). */
export function buildDuctLayer({ shapes, conditions, sheet, sheetId }) {
  const condById = new Map((conditions || []).map((c) => [c.id, c]));
  const ducts = [], panels = [], boxes = [], notes = [], ductIds = new Set();
  const noted = new Set();
  const note = (kind, tag, t) => { const k = `${kind}:${tag}`; if (!noted.has(k)) { noted.add(k); notes.push({ kind, tag, text: t }); } };
  let lf = 0;
  const bySystem = {};
  for (const s of shapes || []) {
    if (sheetId && s.sheet_id && s.sheet_id !== sheetId) continue;
    const c = condById.get(s.condition_id);
    if (!c) continue;
    const role = s.measure_role || "floor_area";
    const tag = c.finish_tag || c.name || "";
    const sys = ductSystem(c);
    const color = (sys && SYSTEM_COLORS[sys]) || c.color || "#7c8a99";
    const bod = ductBodFt(c);
    if (role === "linear" && isDuctCondition(c) && (s.verts_norm || []).length >= 2) {
      const size = ductSize(c);
      const sec = sectionOf(size);
      const path = toWorldFt(s.verts_norm, sheet);
      let runLf = 0;
      for (let i = 1; i < path.length; i++) runLf += Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1]);
      lf += runLf;
      bySystem[sys || "unassigned"] = (bySystem[sys || "unassigned"] || 0) + runLf;
      ducts.push({ path_ft: path, z0: bod.ft, ring: sec.ring, heightFt: sec.heightFt, color, tag, system: sys, size, shapeId: s.id, condId: c.id });
      ductIds.add(s.id);
      if (!size) note("duct-size", tag, `${tag}: no duct size on the condition — drawn at a nominal ${NOMINAL_ROUND_IN}" round`);
      if (bod.nominal) note("duct-bod", tag, `${tag}: no bottom-of-duct height — drawn at a nominal ${NOMINAL_BOD_FT}'-0"`);
      if (!sys) note("duct-system", tag, `${tag}: no system (supply / return / exhaust) in its name — drawn in its condition colour`);
      continue;
    }
    if (role === "count" && (isGrdCondition(c) || isEquipCondition(c) || isHvacTrade(c))) {   // an HVAC-trade count that is not equipment is an air device (S1, R2, E1 marks)
      const pts = toWorldFt(s.verts_norm, sheet);
      if (!pts.length) continue;
      const cx = pts.reduce((n, p) => n + p[0], 0) / pts.length, cy = pts.reduce((n, p) => n + p[1], 0) / pts.length;
      const size = ductSize(c);
      if (isEquipCondition(c)) {
        const w = size?.shape === "rect" ? size.wIn / 12 : 4, d = size?.shape === "rect" ? size.hIn / 12 : 3;
        boxes.push({ center_ft: [cx, cy], z0: bod.ft, w, d, h: 2, color, tag, shapeId: s.id, condId: c.id });
      } else {
        const w = size?.shape === "rect" ? size.wIn / 12 : size?.shape === "round" ? size.dIn / 12 : 2;
        const d = size?.shape === "rect" ? size.hIn / 12 : w;
        panels.push({ center_ft: [cx, cy], z: bod.ft, w, d, color, tag, shapeId: s.id, condId: c.id });
      }
      ductIds.add(s.id);
    }
  }
  return { ducts, panels, boxes, ductIds, notes,
    stats: { runs: ducts.length, lf: Math.round(lf * 100) / 100, bySystem, grds: panels.length, equipment: boxes.length } };
}

// a duct run as a swept prism: the section ring carried along each segment (mitre-free; segments butt at the
// path's vertices, which reads as fittings at plan scale). Returns flat triangle positions in three's
// (x, up, y) order.
export function ductTriangles(duct) {
  const out = [];
  const put = (p) => out.push(p[0], p[1], p[2]);
  const P = duct.path_ft;
  for (let i = 1; i < P.length; i++) {
    const [ax, ay] = P[i - 1], [bx, by] = P[i];
    const L = Math.hypot(bx - ax, by - ay);
    if (!(L > 1e-6)) continue;
    const nx = -(by - ay) / L, ny = (bx - ax) / L;   // across, in plan
    const at = (x, y, [u, v]) => [x + nx * u, duct.z0 + v, y + ny * u];
    const A = duct.ring.map((q) => at(ax, ay, q)), B = duct.ring.map((q) => at(bx, by, q));
    const n = duct.ring.length;
    for (let k = 0; k < n; k++) { const j = (k + 1) % n; put(A[k]); put(B[k]); put(B[j]); put(A[k]); put(B[j]); put(A[j]); }
    for (let k = 1; k < n - 1; k++) { put(A[0]); put(A[k + 1]); put(A[k]); put(B[0]); put(B[k]); put(B[k + 1]); }
  }
  return out;
}

export function boxTriangles(x0, x1, z0, z1, y0, y1) {
  const v = [[x0, z0, y0], [x1, z0, y0], [x1, z0, y1], [x0, z0, y1], [x0, z1, y0], [x1, z1, y0], [x1, z1, y1], [x0, z1, y1]];
  const f = [[0, 1, 2, 3], [7, 6, 5, 4], [0, 4, 5, 1], [1, 5, 6, 2], [2, 6, 7, 3], [3, 7, 4, 0]];
  const out = [];
  for (const [a, b, c, d] of f) for (const i of [a, b, c, a, c, d]) out.push(...v[i]);
  return out;
}
