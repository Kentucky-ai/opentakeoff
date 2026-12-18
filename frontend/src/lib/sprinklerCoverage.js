// Pure, zero-dependency NFPA 13 Sprinkler Head Coverage add-on geometry helper.
//
// Powers the toggleable Sprinkler Head Coverage canvas overlay in OpenTakeoff:
//   - Consumes Modal's bounded Voronoi coverage polygons (`coverage_qa`) directly when available
//   - Instantly computes live client-side bounded Voronoi cells + NFPA 13 reach circles, per-head SF,
//     cold-soldering (<6 ft) conflict pairs, and over-spaced / over-area QA flags whenever the
//     estimator switches hazard class (Light / Ordinary / Extra / ESFR) or adds/moves/deletes heads.

export const HAZARD_CLASSES = {
  light_hazard: {
    id: "light_hazard",
    label: "Light Hazard",
    short: "LH",
    maxAreaSf: 225,
    maxSpacingFt: 15,
    equivRadiusFt: Number(Math.sqrt(225 / Math.PI).toFixed(2)),
  },
  ordinary_hazard: {
    id: "ordinary_hazard",
    label: "Ordinary Hazard",
    short: "OH",
    maxAreaSf: 130,
    maxSpacingFt: 15,
    equivRadiusFt: Number(Math.sqrt(130 / Math.PI).toFixed(2)),
  },
  extra_hazard: {
    id: "extra_hazard",
    label: "Extra Hazard",
    short: "EH",
    maxAreaSf: 100,
    maxSpacingFt: 12,
    equivRadiusFt: Number(Math.sqrt(100 / Math.PI).toFixed(2)),
  },
  esfr_ec_storage: {
    id: "esfr_ec_storage",
    label: "ESFR / Storage",
    short: "ESFR",
    maxAreaSf: 196,
    maxSpacingFt: 14,
    equivRadiusFt: Number(Math.sqrt(196 / Math.PI).toFixed(2)),
  },
};

export const COVERAGE_MODES = [
  { id: "both", label: "Voronoi + Circles" },
  { id: "voronoi", label: "Voronoi Cells" },
  { id: "circle", label: "Radius Circles" },
];

export const DEFAULT_COVERAGE_STATE = {
  enabled: false,
  hazardClass: "ordinary_hazard",
  mode: "both",
  showLabels: true,
};

const SPRINKLER_NAME_RE = /\b(?:sprinkler|pendent|pendant|upright|sidewall|esfr|concealed\s+head|fire\s+head|fp\s+head)\b/i;

export function normalizeHazardClass(raw) {
  const key = String(raw || "").trim().toLowerCase().replace(/[-\s]+/g, "_");
  if (HAZARD_CLASSES[key]) return key;
  if (key === "lh" || key === "light") return "light_hazard";
  if (key === "oh" || key === "oh1" || key === "oh2" || key === "ordinary") return "ordinary_hazard";
  if (key === "eh" || key === "eh1" || key === "eh2" || key === "extra") return "extra_hazard";
  if (key === "esfr" || key === "esfr_storage" || key === "storage") return "esfr_ec_storage";
  return "ordinary_hazard";
}

/** True when a shape/condition represents a fire sprinkler head count on the sheet. */
export function isSprinklerHeadShape(shape, condById) {
  if (!shape) return false;
  const role = shape.measure_role || shape.kind;
  if (role !== "count") return false;
  if (shape.origin?.sprinkler) {
    return shape.origin.sprinkler.scope !== "demo";
  }
  const cond = condById?.[shape.condition_id];
  if (!cond || cond.hidden) return false;
  const trade = String(cond.trade || "").toLowerCase();
  const text = `${cond.finish_tag || ""} ${cond.name || ""} ${shape.label || ""}`;
  if (/\bdemo\b/i.test(text)) return false;
  if (trade === "fire_protection" || trade === "fire_suppression" || trade === "sprinkler") return true;
  return SPRINKLER_NAME_RE.test(text);
}

/** Extract normalized [nx, ny] sprinkler head centers for a given sheet from canvas shapes. */
export function extractSprinklerPoints(shapes, conditions, sheetId) {
  const condById = {};
  for (const c of conditions || []) condById[c.id] = c;
  const pts = [];
  for (const s of shapes || []) {
    if (s.sheet_id !== sheetId) continue;
    if (!isSprinklerHeadShape(s, condById)) continue;
    const v = s.verts_norm?.[0];
    if (!Array.isArray(v) || v.length < 2) continue;
    const nx = Number(v[0]);
    const ny = Number(v[1]);
    if (Number.isFinite(nx) && Number.isFinite(ny)) pts.push([nx, ny]);
  }
  return pts;
}

// Sutherland-Hodgman polygon clip against half-plane a*x + b*y <= c
function clipPolygonHalfPlane(poly, a, b, c) {
  if (!poly.length) return [];
  const out = [];
  const n = poly.length;
  for (let i = 0; i < n; i++) {
    const p1 = poly[i];
    const p2 = poly[(i + 1) % n];
    const d1 = a * p1[0] + b * p1[1] - c;
    const d2 = a * p2[0] + b * p2[1] - c;
    const in1 = d1 <= 1e-9;
    const in2 = d2 <= 1e-9;
    if (in1 && in2) {
      out.push(p2);
    } else if (in1 && !in2) {
      const t = d1 / (d1 - d2);
      out.push([p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])]);
    } else if (!in1 && in2) {
      const t = d1 / (d1 - d2);
      out.push([p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])]);
      out.push(p2);
    }
  }
  return out;
}

function regularPolygon(cx, cy, radius, sides = 16) {
  const pts = [];
  for (let k = 0; k < sides; k++) {
    const ang = (2 * Math.PI * k) / sides;
    pts.push([cx + radius * Math.cos(ang), cy + radius * Math.sin(ang)]);
  }
  return pts;
}

function polygonArea(poly) {
  if (poly.length < 3) return 0;
  let sum = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i];
    const [x2, y2] = poly[(i + 1) % poly.length];
    sum += x1 * y2 - x2 * y1;
  }
  return Math.abs(sum) * 0.5;
}

/**
 * Compute live bounded Voronoi coverage cells + NFPA 13 spacing/area QA directly in the browser.
 * Coordinates use feet derived from `upp` (feet per logical image pixel of `imgW x imgH`).
 */
export function buildLocalCoverage(pointsNorm, { imgW, imgH, upp, hazardClass = "ordinary_hazard" } = {}) {
  const hzKey = normalizeHazardClass(hazardClass);
  const spec = HAZARD_CLASSES[hzKey];
  const maxAreaSf = spec.maxAreaSf;
  const maxSpacingFt = spec.maxSpacingFt;
  const equivRadiusFt = spec.equivRadiusFt;
  const limits = {
    max_area_sf: maxAreaSf,
    max_spacing_ft: maxSpacingFt,
    half_spacing_ft: Number((maxSpacingFt * 0.5).toFixed(2)),
    equiv_radius_ft: equivRadiusFt,
  };
  const n = pointsNorm?.length || 0;
  if (!n || !(imgW > 0) || !(imgH > 0) || !(upp > 0)) {
    return {
      head_count: 0,
      hazard_class: hzKey,
      limits,
      nn_spacing_ft: { min: 0, median: 0, p95: 0, max: 0 },
      coverage_sf: { total_protected_sf: 0, median_per_head_sf: 0, p95_per_head_sf: 0 },
      cold_soldering_lt_6ft: 0,
      cold_soldering_pairs: [],
      over_spaced_count: 0,
      over_spaced_heads: [],
      over_area_count: 0,
      over_area_heads: [],
      polygons: [],
    };
  }

  const sheetWft = imgW * upp;
  const sheetHft = imgH * upp;
  const ptsFt = pointsNorm.map(([nx, ny]) => [nx * sheetWft, ny * sheetHft]);
  // Clip each head's Voronoi cell to its NFPA 13 equivalent coverage radius (area = maxAreaSf),
  // so perimeter heads never falsely exceed maxAreaSf along walls and uncovered gaps stay visible.
  const clipR = equivRadiusFt;
  const reachSq = (2.1 * clipR) * (2.1 * clipR);
  const rNormX = Number((equivRadiusFt / sheetWft).toFixed(6));
  const rNormY = Number((equivRadiusFt / sheetHft).toFixed(6));

  const nnVals = new Array(n).fill(Infinity);
  const coldPairs = [];
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      const d = Math.hypot(ptsFt[i][0] - ptsFt[j][0], ptsFt[i][1] - ptsFt[j][1]);
      if (d < nnVals[i]) nnVals[i] = d;
      if (d < nnVals[j]) nnVals[j] = d;
      if (d < 6.0 - 1e-4) {
        coldPairs.push({
          h1: i,
          h2: j,
          dist_ft: Number(d.toFixed(2)),
          p1_norm: [Number(pointsNorm[i][0].toFixed(6)), Number(pointsNorm[i][1].toFixed(6))],
          p2_norm: [Number(pointsNorm[j][0].toFixed(6)), Number(pointsNorm[j][1].toFixed(6))],
        });
      }
    }
  }

  const polygons = [];
  const areas = [];
  const overSpaced = [];
  const overArea = [];

  for (let i = 0; i < n; i++) {
    const [xi, yi] = ptsFt[i];
    const nn = n === 1 ? 0 : nnVals[i];
    // Start with an octadecagon approximating the head's max-reach circle, then clip by perpendicular bisectors
    // of nearby heads to form the exact bounded Voronoi cell.
    let cell = regularPolygon(xi, yi, n === 1 ? equivRadiusFt : clipR, 18);
    if (n > 1) {
      for (let j = 0; j < n; j++) {
        if (i === j || !cell.length) continue;
        const dx = ptsFt[j][0] - xi;
        const dy = ptsFt[j][1] - yi;
        const d2 = dx * dx + dy * dy;
        if (d2 < 1e-9 || d2 > reachSq) continue;
        const mx = 0.5 * (xi + ptsFt[j][0]);
        const my = 0.5 * (yi + ptsFt[j][1]);
        cell = clipPolygonHalfPlane(cell, dx, dy, dx * mx + dy * my);
      }
    }
    const areaSf = Number(polygonArea(cell).toFixed(1));
    areas.push(areaSf);

    const isCold = n > 1 && nn < 6.0;
    const isOverSpaced = n > 1 && nn > maxSpacingFt + 0.5;
    const isOverArea = areaSf > maxAreaSf * 1.05;
    if (isOverArea) {
      overArea.push({
        head_idx: i,
        area_sf: areaSf,
        norm: [Number(pointsNorm[i][0].toFixed(6)), Number(pointsNorm[i][1].toFixed(6))],
      });
    }
    if (isOverSpaced) {
      overSpaced.push({
        head_idx: i,
        nn_ft: Number(nn.toFixed(2)),
        norm: [Number(pointsNorm[i][0].toFixed(6)), Number(pointsNorm[i][1].toFixed(6))],
      });
    }
    const status = isCold ? "cold_solder" : (isOverArea ? "over_area" : (isOverSpaced ? "over_spaced" : "ok"));

    polygons.push({
      head_idx: i,
      area_sf: areaSf,
      nn_ft: Number(nn.toFixed(2)),
      status,
      center_norm: [Number(pointsNorm[i][0].toFixed(6)), Number(pointsNorm[i][1].toFixed(6))],
      radius_ft: equivRadiusFt,
      radius_norm_x: rNormX,
      radius_norm_y: rNormY,
      verts_norm: cell.map(([x, y]) => [Number((x / sheetWft).toFixed(6)), Number((y / sheetHft).toFixed(6))]),
    });
  }

  const sortedNn = nnVals.map((v) => (Number.isFinite(v) ? v : 0)).sort((a, b) => a - b);
  const sortedAreas = [...areas].sort((a, b) => a - b);
  const pick = (arr, q) => (arr.length ? arr[Math.min(arr.length - 1, Math.floor(q * (arr.length - 1)))] : 0);

  return {
    head_count: n,
    hazard_class: hzKey,
    limits,
    nn_spacing_ft: {
      min: Number(pick(sortedNn, 0).toFixed(2)),
      median: Number(pick(sortedNn, 0.5).toFixed(2)),
      p95: Number(pick(sortedNn, 0.95).toFixed(2)),
      max: Number(pick(sortedNn, 1).toFixed(2)),
    },
    coverage_sf: {
      total_protected_sf: Math.round(areas.reduce((a, b) => a + b, 0)),
      median_per_head_sf: Number(pick(sortedAreas, 0.5).toFixed(1)),
      p95_per_head_sf: Number(pick(sortedAreas, 0.95).toFixed(1)),
    },
    cold_soldering_lt_6ft: coldPairs.length,
    cold_soldering_pairs: coldPairs.slice(0, 200),
    over_spaced_count: overSpaced.length,
    over_spaced_heads: overSpaced.slice(0, 200),
    over_area_count: overArea.length,
    over_area_heads: overArea.slice(0, 200),
    polygons,
  };
}

/**
 * Resolve the coverage overlay payload for a sheet:
 *   - Uses live canvas sprinkler heads via `buildLocalCoverage` when the estimator has sprinkler counts on the sheet
 *     (so adding, moving, deleting heads or changing hazard class updates the coverage overlay instantaneously).
 *   - Otherwise uses the hosted model's `serverCoverage` (`coverage_qa`) directly right after a model run,
 *     re-running `buildLocalCoverage` on its centers if the user changes hazard class!
 */
export function resolveCoverageData({ serverCoverage, shapes, conditions, sheetId, imgW, imgH, upp, hazardClass }) {
  const hzKey = normalizeHazardClass(hazardClass || serverCoverage?.hazard_class);
  const canvasPts = extractSprinklerPoints(shapes, conditions, sheetId);
  if (canvasPts.length > 0 && imgW > 0 && imgH > 0 && upp > 0) {
    // If canvas heads match the exact model count & hazard class and server polygons exist, prefer server Voronoi
    if (
      serverCoverage?.polygons?.length === canvasPts.length &&
      normalizeHazardClass(serverCoverage.hazard_class) === hzKey &&
      serverCoverage.polygons.every((p) => Array.isArray(p.verts_norm) && p.verts_norm.length >= 3)
    ) {
      return serverCoverage;
    }
    return buildLocalCoverage(canvasPts, { imgW, imgH, upp, hazardClass: hzKey });
  }
  if (serverCoverage?.polygons?.length) {
    if (normalizeHazardClass(serverCoverage.hazard_class) === hzKey) {
      return serverCoverage;
    }
    const serverPts = serverCoverage.polygons
      .map((p) => p.center_norm)
      .filter((c) => Array.isArray(c) && c.length >= 2);
    if (serverPts.length && imgW > 0 && imgH > 0 && upp > 0) {
      return buildLocalCoverage(serverPts, { imgW, imgH, upp, hazardClass: hzKey });
    }
    return serverCoverage;
  }
  return null;
}
