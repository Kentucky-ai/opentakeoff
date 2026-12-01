// Condition hatch patterns + preview swatch — shared by the Takeoff Canvas and
// the docked TakeoffsPanel (extracted from TakeoffCanvas.jsx so the panel can
// render swatches without a canvas↔panel import cycle). Rendering is
// byte-identical to the canvas originals; only the module home moved.
//
// Architectural / flooring hatch templates. Each condition gets a line color, a
// fill color (or No Fill), and one hatch style — rendered as an SVG <pattern> so
// finishes read like a real drawing.
import { tx } from "../i18n/index.js";

export const HATCHES = [
  { id: "solid", label: tx("Solid") },
  { id: "diag", label: tx("Diagonal") },
  { id: "diag2", label: tx("Diagonal reverse") },
  { id: "cross", label: tx("Crosshatch") },
  { id: "diagdense", label: tx("Diagonal dense") },
  { id: "horiz", label: tx("Horizontal") },
  { id: "vert", label: tx("Vertical") },
  { id: "grid", label: tx("Square / tile") },
  { id: "brick", label: tx("Brick / running bond") },
  { id: "plank", label: tx("Plank / wood") },
  { id: "woodgrain", label: tx("Wood grain") },
  { id: "herring", label: tx("Herringbone") },
  { id: "herring2", label: tx("Double herringbone") },
  { id: "chevron", label: tx("Chevron") },
  { id: "basket", label: tx("Basketweave") },
  { id: "parquet", label: tx("Parquet / finger block") },
  { id: "lvp", label: tx("LVP / random stagger") },
  { id: "tile24", label: tx("Large tile 24×24") },
  { id: "tile1224", label: tx("Tile 12×24 · ⅓ offset") },
  { id: "subway", label: tx("Subway 3×6") },
  { id: "mosaic", label: tx("Mosaic 1×1") },
  { id: "cptqturn", label: tx("Carpet tile · quarter turn") },
  { id: "cptashlar", label: tx("Carpet tile · ashlar") },
  { id: "broadloom", label: tx("Broadloom / carpet") },
  { id: "pinwheel", label: tx("Pinwheel / hopscotch") },
  { id: "checker", label: tx("Checker") },
  { id: "harlequin", label: tx("Harlequin / diamond") },
  { id: "hexagon", label: tx("Hex tile") },
  { id: "penny", label: tx("Penny round") },
  { id: "octagondot", label: tx("Octagon & dot") },
  { id: "wave", label: tx("Wave / scallop") },
  { id: "fleur", label: tx("Fleur-de-lis") },
  { id: "concrete", label: tx("Concrete / stipple") },
  { id: "speckle", label: tx("Terrazzo / speckle") },
];
export const NO_FILL = "none";

// Condition line/fill color palette. Canonical home here (with the hatches) so
// the docked TakeoffsPanel's bulk-color band and appearance editor share it
// with the canvas top bar — same no-import-cycle reason as the patterns above.
// The ENTRIES are user data riding saved conditions: never reorder or rewrite.
export const PALETTE = ["#c96442", "#2f7d54", "#2563eb", "#9333ea", "#b8860b", "#0d9488", "#be185d", "#1f2937", "#dc2626", "#0891b2",
  // appended 2026-10-17 (more finishes per sheet than ten colors): orange, lime, indigo, rose, sky, olive, plum, slate, amber, emerald
  "#ea580c", "#65a30d", "#4f46e5", "#e11d48", "#0284c7", "#6b7f2a", "#86198f", "#64748b", "#d97706", "#059669"];

// How strongly hatches and tints paint over the sheet: 0.2 (barely there, the drawing reads through) to 1 (the old
// full-strength look). One per-browser preference, live across tabs; the canvas default lets the original sheet show.
export const HATCH_STRENGTH_DEFAULT = 0.55;
const HATCH_KEY = "otp_hatch_strength", HATCH_EVENT = "otp-hatch-strength";
export function getHatchStrength() {
  try {
    const v = parseFloat(window.localStorage.getItem(HATCH_KEY));
    return Number.isFinite(v) ? Math.min(1, Math.max(0.2, v)) : HATCH_STRENGTH_DEFAULT;
  } catch { return HATCH_STRENGTH_DEFAULT; }
}
export function setHatchStrength(v) {
  const n = Math.min(1, Math.max(0.2, Number(v) || HATCH_STRENGTH_DEFAULT));
  try { window.localStorage.setItem(HATCH_KEY, String(n)); } catch { /* private window: this tab only */ }
  window.dispatchEvent(new CustomEvent(HATCH_EVENT, { detail: n }));
}
export function onHatchStrength(fn) {
  const h = (e) => fn(e.detail);
  const st = (e) => { if (e.key === HATCH_KEY) fn(getHatchStrength()); };
  window.addEventListener(HATCH_EVENT, h); window.addEventListener("storage", st);
  return () => { window.removeEventListener(HATCH_EVENT, h); window.removeEventListener("storage", st); };
}

// Plank geometry for the real-plank patterns (units = one plank width). Herringbone with L = n·w tiles the plane with
// the "L" pair H=[0,n]x[0,1] + V=[-n,-n+1]x[-(n-1),1] on the lattice (1,1), (2n,0) (solved exhaustively 2026-10-17); its
// rectangular repeat is 2n × 2n. Rects are [x, y, w, h].
function herringRects(n) {
  const out = [], P = 2 * n;
  for (let i = -3 * n; i <= 3 * n; i++) for (let j = -3; j <= 3; j++) {
    const dx = i + j * P, dy = i;
    for (const [x, y, w, h] of [[0, 0, n, 1], [-n, -(n - 1), 1, n]]) {
      const X = x + dx, Y = y + dy;
      if (X < P && X + w > 0 && Y < P && Y + h > 0) out.push([X, Y, w, h]);
    }
  }
  return out;
}
const rectPath = (rs, u) => rs.map(([x, y, w, h]) => `M${x * u},${y * u}h${w * u}v${h * u}h${-w * u}Z`).join("");

// SVG <pattern> for a condition (userSpaceOnUse → scales with the plan, CAD-style).
export function HatchPattern({ id, type, line, fill, dark, strength = 1 }) {
  // Design system: two stroke weights (SW1 single-family, SW2 dual/dense so no
  // pattern shouts), per-pattern tile sizes, even pitches, ~8–16% ink coverage
  // across the set. Corner-crossing paths carry ±3 continuation stubs so tiles
  // stay seamless. QA wall: append ?hatchqa to the canvas URL.
  const SW1 = 1.0, SW2 = 0.8;
  // strength (getHatchStrength) scales both the ink and the tint, so the sheet underneath reads through. Ink paints
  // in one group at full stroke opacity under a group opacity: shared plank edges then never double-darken.
  const k = Math.min(1, Math.max(0.2, strength));
  const so = 1;
  const s = (d, sw = SW1) => <path d={d} stroke={line} strokeWidth={sw} fill="none" />;
  const wrap = (kids, w = 12, h = 12, rot = 0) => (
    <pattern id={id} patternUnits="userSpaceOnUse" width={w} height={h} {...(rot ? { patternTransform: `rotate(${rot})` } : {})}>
      {fill && fill !== NO_FILL ? <rect width={w} height={h} fill={fill} opacity={(dark ? 0.32 : 0.18) * k} /> : null}
      <g opacity={(dark ? 0.95 : 0.85) * k}>{kids}</g>
    </pattern>
  );
  const planks = (rs, u, sw = SW2) => s(rectPath(rs, u), sw);
  switch (type) {
    case "diag": return wrap(s("M0,12 L12,0 M-3,3 L3,-3 M9,15 L15,9"));
    case "diag2": return wrap(s("M0,0 L12,12 M-3,9 L3,15 M9,-3 L15,3"));
    case "cross": return wrap(<>{s("M0,12 L12,0 M-3,3 L3,-3 M9,15 L15,9", SW2)}{s("M0,0 L12,12 M-3,9 L3,15 M9,-3 L15,3", SW2)}</>);
    case "diagdense": return wrap(s("M0,6 L6,0 M0,12 L12,0 M6,12 L12,6 M-2,2 L2,-2 M10,14 L14,10", SW2));
    case "horiz": return wrap(s("M0,4 L8,4"), 8, 8);
    case "vert": return wrap(s("M4,0 L4,8"), 8, 8);
    case "grid": return wrap(s("M0,5 L10,5 M5,0 L5,10", SW2), 10, 10);
    case "brick": return wrap(<>{s("M0,0 L16,0 M0,8 L16,8", SW2)}{s("M4,0 L4,8 M12,8 L12,16", SW2)}</>, 16, 16);
    case "plank": return wrap(<>{s("M0,0 L24,0 M0,8 L24,8", SW2)}{s("M6,0 L6,8 M18,8 L18,16", SW2)}</>, 24, 16);
    // Real planks at 45° (1:4), not a zigzag: the repeat is 8 plank widths square.
    case "herring": return wrap(planks(herringRects(4), 3), 24, 24, 45);
    // Double herringbone: pairs of 1:4 planks act as 2:4 blocks (the n = 2 lattice in block units), split down the middle.
    case "herring2": {
      const blocks = herringRects(2), u = 4;
      const split = blocks.map(([x, y, w, h]) => (w > h ? `M${x * u},${(y + 0.5) * u}h${w * u}` : `M${(x + 0.5) * u},${y * u}v${h * u}`)).join("");
      return wrap(<>{planks(blocks, u)}{s(split, SW2)}</>, 16, 16, 45);
    }
    // Chevron: mitered planks meeting on a center seam (rise 4 per 8 run), joints on the column line.
    case "chevron": return wrap(s("M0,4 L4,0 M4,4 L8,0 M8,0 L12,4 M12,0 L16,4 M0,0 L0,4 M16,0 L16,4 M-1,1 L1,-1 M15,-1 L17,1", SW2), 16, 4);
    case "hexagon": {
      // Flat-top honeycomb, side 5: tile 15 × 5√3. Center hex + the four
      // corner hexes (clipped quarters) keep the lattice seamless.
      const H = 8.6603, hx = (cx, cy) =>
        s(`M${cx - 5},${cy} L${cx - 2.5},${cy - 4.3301} L${cx + 2.5},${cy - 4.3301} L${cx + 5},${cy} L${cx + 2.5},${cy + 4.3301} L${cx - 2.5},${cy + 4.3301} Z`, SW2);
      return wrap(<>{hx(0, 0)}{hx(15, 0)}{hx(0, H)}{hx(15, H)}{hx(7.5, H / 2)}</>, 15, H);
    }
    case "penny": return wrap(<>{[[3.5, 3], [10.5, 3], [0, 9], [7, 9], [14, 9]].map(([x, y], i) =>
      <circle key={i} cx={x} cy={y} r={3.2} fill="none" stroke={line} strokeWidth={SW2} strokeOpacity={so} />)}</>, 14, 12);
    case "octagondot": return wrap(<>
      {s("M4.5,0 L9.5,0 L14,4.5 L14,9.5 L9.5,14 L4.5,14 L0,9.5 L0,4.5 Z", SW2)}
      {[[0, 0], [14, 0], [0, 14], [14, 14]].map(([x, y], i) =>
        <path key={i} d={`M${x},${y - 1.8} L${x + 1.8},${y} L${x},${y + 1.8} L${x - 1.8},${y} Z`} fill={line} fillOpacity={so} stroke="none" />)}
    </>, 14, 14);
    case "pinwheel": return wrap(s("M0,0 L16,0 M0,0 L0,16 M0,6 L10,6 M6,10 L16,10 M10,0 L10,10 M6,6 L6,16", SW2), 16, 16);
    case "harlequin": return wrap(s("M5,0 L10,8 L5,16 L0,8 Z"), 10, 16);
    case "woodgrain": return wrap(<>
      {s("M0,4 C6,7 18,1 24,4", SW2)}{s("M0,9 C6,6.5 18,11.5 24,9", SW2)}{s("M0,14 C6,17 18,11 24,14", SW2)}
      <ellipse cx={12} cy={9} rx={2.2} ry={1.2} fill="none" stroke={line} strokeWidth={SW2} strokeOpacity={so} />
    </>, 24, 18);
    case "concrete": return wrap(<>
      {[[3, 4], [9, 2], [15, 6], [6, 10], [17, 13], [11, 16], [2, 15]].map(([x, y], i) =>
        <circle key={i} cx={x} cy={y} r={0.9} fill={line} fillOpacity={so} />)}
      {s("M12,6.8 L13.6,9.4 L10.4,9.4 Z", SW2)}{s("M4,16.8 L5.7,19.4 L2.3,19.4 Z", SW2)}
    </>, 20, 20);
    // Basketweave: 2-plank squares alternating horizontal / vertical, checkerboard.
    case "basket": return wrap(s("M0,0 H16 M0,8 H16 M0,0 V16 M8,0 V16 M0,4 H8 M8,12 H16 M12,0 V8 M4,8 V16", SW2), 16, 16);
    // Finger-block parquet: 4 slats per square, alternating direction.
    case "parquet": return wrap(s("M0,0 H16 M0,8 H16 M0,0 V16 M8,0 V16 M0,2 H8 M0,4 H8 M0,6 H8 M8,10 H16 M8,12 H16 M8,14 H16 M10,0 V8 M12,0 V8 M14,0 V8 M2,8 V16 M4,8 V16 M6,8 V16", SW2), 16, 16);
    // Luxury vinyl plank: 1:6 planks, end joints staggered irregularly over a 4-row repeat (no visible H or stair).
    case "lvp": return wrap(s("M0,0 H48 M0,4 H48 M0,8 H48 M0,12 H48 M5,0 V4 M29,0 V4 M17,4 V8 M41,4 V8 M11,8 V12 M35,8 V12 M23,12 V16 M47,12 V16", SW2), 48, 16);
    case "tile24": return wrap(s("M0,0 H24 M0,0 V24", SW2), 24, 24);
    case "tile1224": return wrap(s("M0,0 H24 M0,6 H24 M0,12 H24 M0,0 V6 M8,6 V12 M16,12 V18 M0,18 H24", SW2), 24, 18);
    case "subway": return wrap(s("M0,0 H12 M0,3 H12 M3,0 V3 M9,3 V6", 0.6), 12, 6);
    case "mosaic": return wrap(s("M0,0 H3 M0,0 V3", 0.5), 3, 3);
    // Carpet tile: squares with their pile direction, quarter-turned (checker) or ashlar (half-offset rows).
    case "cptqturn": return wrap(<>{s("M0,0 H20 M0,10 H20 M0,0 V20 M10,0 V20", SW2)}{s("M1,3 H9 M1,5 H9 M1,7 H9 M13,11 V19 M15,11 V19 M17,11 V19 M13,1 V9 M15,1 V9 M17,1 V9 M1,13 H9 M1,15 H9 M1,17 H9", 0.45)}</>, 20, 20);
    case "cptashlar": return wrap(<>{s("M0,0 H20 M0,10 H20 M0,0 V10 M10,0 V10 M5,10 V20 M15,10 V20", SW2)}{s("M1,3 H9 M1,6 H9 M11,3 H19 M11,6 H19 M0,13 H4 M0,16 H4 M6,13 H14 M6,16 H14 M16,13 H20 M16,16 H20", 0.45)}</>, 20, 20);
    case "broadloom": return wrap(<>{[[2, 2], [7, 5], [12, 1.5], [4.5, 9], [10, 11], [14, 7], [1, 13], [8, 14.5], [13.5, 13]].map(([x, y], i) =>
      <path key={i} d={`M${x},${y} l0.9,0.9`} stroke={line} strokeWidth={0.6} />)}</>, 16, 16);
    case "checker": return wrap(<>{<rect x={0} y={0} width={6} height={6} fill={line} opacity={dark ? 0.30 : 0.22} />}{<rect x={6} y={6} width={6} height={6} fill={line} opacity={dark ? 0.30 : 0.22} />}</>);
    case "wave": return wrap(<>{s("M0,3 Q3,0 6,3 T12,3")}{s("M0,9 Q3,6 6,9 T12,9")}</>);
    case "dots": return wrap(<>{[[3, 3], [9, 9]].map(([x, y]) => <circle key={`${x}-${y}`} cx={x} cy={y} r={1.05} fill={line} fillOpacity={so} />)}</>);  // legacy — off the picker, still renders
    case "fleur": return wrap(
      <g fill={line} fillOpacity={so} stroke="none">
        <path d="M8 2.2 C6.7 4 6.7 6.2 8 8.2 C9.3 6.2 9.3 4 8 2.2 Z" />
        <path d="M4.6 4.8 C3 5.9 2.9 8.2 4.9 8.7 C4.6 7.4 4.7 6 4.6 4.8 Z" />
        <path d="M11.4 4.8 C13 5.9 13.1 8.2 11.1 8.7 C11.4 7.4 11.3 6 11.4 4.8 Z" />
        <rect x="5.4" y="9.3" width="5.2" height="1.2" />
        <path d="M8 10.9 C7.1 11.9 7.1 12.9 8 13.8 C8.9 12.9 8.9 11.9 8 10.9 Z" />
      </g>, 16, 16);
    case "speckle": return wrap(<>{[[3, 4, 1.3], [11, 2.5, 0.8], [7.5, 9, 1.1], [13.5, 12.5, 1.3], [4, 13, 0.8]].map(([x, y, r], i) => <circle key={i} cx={x} cy={y} r={r} fill={line} fillOpacity={so} />)}</>, 16, 16);
    default: return wrap(null);  // solid: only the fill bg
  }
}

// Preview swatch — renders the ACTUAL pattern so the picker always matches the draw.
export function HatchSwatch({ type, line, fill }) {
  const fc = fill && fill !== NO_FILL ? fill : null;
  const pid = `sw-${type}-${String(line).replace("#", "")}-${String(fill).replace("#", "")}`;
  return (
    <svg width="32" height="22" style={{ display: "block", overflow: "hidden", borderRadius: 4 }}>
      {type !== "solid" && <defs><HatchPattern id={pid} type={type} line={line} fill={fill} /></defs>}
      <rect x="0.5" y="0.5" width="31" height="21" rx="2" stroke="#b9b3a4"
        fill={type === "solid" ? (fc || "#fff") : `url(#${pid})`}
        fillOpacity={type === "solid" ? (fc ? 0.45 : 1) : 1} />
    </svg>
  );
}
