// The supported physical ruler: feet per baseline pixel (2 pixels per PDF point).
// Supported regions and orthogonal axes resolve only for complete geometry.
// Unsupported records cannot fall back to the uniform method.
export const UNIFORM_CALIBRATION_METHOD = Object.freeze({ id: "geometry.uniform_sheet", version: "1" });
export const REGION_SCHEMA = "opentakeoff.calibration_region.v1";
export const AXES_SCHEMA = "opentakeoff.calibration_axes.v1";
export function validateAxes(axes) {
  if (!axes || typeof axes !== "object" || Array.isArray(axes) || axes.schema_version !== AXES_SCHEMA
    || Object.keys(axes).some(k => !["schema_version", "units_per_px_x", "units_per_px_y", "confirmed"].includes(k))
    || axes.confirmed !== true || [axes.units_per_px_x, axes.units_per_px_y].some(v => typeof v !== "number" || !Number.isFinite(v) || v <= 0)) {
    throw Error("Axis scales need a supported method with two positive finite scales and explicit human confirmation.");
  }
  return axes;
}
export function axesFromReferences(horizontal_ft, vertical_ft, span_x, span_y, dims) {
  if ([horizontal_ft, vertical_ft, span_x, span_y, dims?.w, dims?.h].some(v => typeof v !== "number" || !Number.isFinite(v) || v <= 0)
    || span_x > 1 || span_y > 1) throw Error("Enter positive known horizontal and vertical lengths and their spans within the loaded sheet.");
  return validateAxes({ schema_version: AXES_SCHEMA, units_per_px_x: horizontal_ft / (span_x * dims.w),
    units_per_px_y: vertical_ft / (span_y * dims.h), confirmed: true });
}
export function validateRegions(regions) {
  if (!Array.isArray(regions) || !regions.length || regions.length > 100) throw Error("Use 1–100 explicit calibration regions.");
  const ids = new Set();
  for (const r of regions) {
    if (r && Object.keys(r).some(key => !["schema_version", "id", "bounds_norm", "units_per_px", "confirmed"].includes(key))) throw Error("Region metadata contains an unsupported field.");
    if (!r || r.schema_version !== REGION_SCHEMA || typeof r.id !== "string" || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/.test(r.id) || ids.has(r.id)) throw Error("Each supported calibration region needs a unique ID and schema.");
    ids.add(r.id);
    if (!Array.isArray(r.bounds_norm) || r.bounds_norm.length !== 4 || r.bounds_norm.some(v => typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > 1)
      || r.bounds_norm[0] >= r.bounds_norm[2] || r.bounds_norm[1] >= r.bounds_norm[3]) throw Error("Region bounds must enclose a positive rectangle within the source sheet.");
    if (typeof r.units_per_px !== "number" || !Number.isFinite(r.units_per_px) || r.units_per_px <= 0 || r.confirmed !== true) throw Error("Each region needs a human-confirmed positive scale in feet per baseline pixel.");
  }
  return regions;
}
export function regionFromReference(id, bounds_norm, width_ft, dims) {
  if (typeof width_ft !== "number" || !Number.isFinite(width_ft) || width_ft <= 0 || !dims || !Number.isFinite(dims.w) || dims.w <= 0) throw Error("Enter the known horizontal width in feet on a loaded source sheet.");
  const row = { schema_version: REGION_SCHEMA, id, bounds_norm,
    units_per_px: width_ft / ((bounds_norm[2] - bounds_norm[0]) * dims.w), confirmed: true };
  validateRegions([row]);
  return row;
}
export function resolveCalibration(sheet = {}, role = "floor_area", shape = null) {
  if (role === "count") return { status: "count", unit: "each", upp: null };
  const origin = sheet.scale_origin;
  const binding = sheet.calibration;
  const regions = sheet.calibration_regions ?? binding?.regions;
  const axes = sheet.calibration_axes ?? binding?.axes;
  if (axes != null) {
    try { validateAxes(axes); } catch (error) { return { status: "unsupported", reason: error.message }; }
    if (regions?.length || binding?.support === "unsupported_regions_or_axes") return { status: "unsupported", reason: "Axis and regional methods cannot be combined on one sheet." };
    if (!shape || shape.curved || shape.stair) return { status: "unsupported", reason: "Axis scales support complete straight geometry; whole-sheet scalar workflows, curves and stairs need separate methods." };
    const points = [...(shape.verts_norm || []), ...(shape.verts_norm_holes || []).flat()];
    if (!Array.isArray(points) || !points.length || points.some(p => !Array.isArray(p) || p.length !== 2 || p.some(v => typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > 1))) return { status: "unsupported", reason: "Axis calibration needs complete normalized geometry." };
    return { status: "resolved", upp: axes.units_per_px_x, axis_upp: { x: axes.units_per_px_x, y: axes.units_per_px_y },
      unit: "ft", confirmation: "confirmed", method: { id: "geometry.orthogonal_axes", version: "1" } };
  }
  if (binding?.support === "unsupported_regions_or_axes") {
    return { status: "unsupported", reason: "Region or axis calibration needs a supported method; the global scale was withheld." };
  }
  if (regions?.length) {
    try { validateRegions(regions); } catch (error) { return { status: "unsupported", reason: error.message }; }
    if (!shape) return { status: "unsupported", reason: "Regional scale needs the complete geometry; whole-sheet scalar workflows are unavailable." };
    if (shape.curved || shape.stair) return { status: "unsupported", reason: "This regional method supports straight geometry; curves and stairs require their own method." };
    const points = [...(shape.verts_norm || []), ...(shape.verts_norm_holes || []).flat()];
    if (!points.length || points.some(p => !Array.isArray(p) || p.length !== 2 || p.some(v => typeof v !== "number" || !Number.isFinite(v)))) return { status: "unsupported", reason: "Regional calibration needs complete normalized geometry." };
    const touching = regions.filter(r => {
      const [x0,y0,x1,y1] = r.bounds_norm;
      const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
      return Math.max(...xs) >= x0 && Math.min(...xs) <= x1 && Math.max(...ys) >= y0 && Math.min(...ys) <= y1;
    });
    const matches = touching.filter(r => points.every(([x,y]) => x >= r.bounds_norm[0] && x <= r.bounds_norm[2] && y >= r.bounds_norm[1] && y <= r.bounds_norm[3]));
    if (matches.length !== 1 || touching.length !== 1) return { status: "unsupported", reason: "Geometry crosses, touches or overlaps calibration regions, or lies outside them. Split and review it instead of using a global scale." };
    return { status: "resolved", upp: matches[0].units_per_px, unit: "ft", confirmation: "confirmed",
      region_id: matches[0].id, method: { id: "geometry.contained_region", version: "1" } };
  }
  const malformed = origin != null && (typeof origin !== "object" || Array.isArray(origin));
  if (malformed || (origin && Object.hasOwn(origin, "confirmed") && origin.confirmed !== true) || binding?.confirmation === "unconfirmed") {
    return { status: "unconfirmed", reason: "Confirm the physical scale before measuring or sending quantities to scope." };
  }
  const upp = sheet.units_per_px ?? sheet.upp;
  if (typeof upp !== "number" || !Number.isFinite(upp) || upp <= 0) {
    return { status: "missing", reason: "Set a physical scale before measuring this sheet." };
  }
  return { status: "resolved", upp, unit: "ft", method: UNIFORM_CALIBRATION_METHOD,
    confirmation: origin?.confirmed === true || binding?.confirmation === "confirmed" ? "confirmed" : "legacy_unrecorded" };
}
export function requireCalibration(sheet, role, shape = null) {
  const resolved = resolveCalibration(sheet, role, shape);
  if (!["resolved", "count"].includes(resolved.status)) throw new Error(resolved.reason);
  return resolved;
}
export function calibrationExtras(sheet) {
  return Object.fromEntries(["calibration_regions", "calibration_axes"].filter(k => Object.hasOwn(sheet, k)).map(k => [k, sheet[k]]));
}

// A shape's outline in feet for the trade cards (siding, glazing): at the one viewport scale that holds ALL its points
// when the sheet has viewport scales, else at the sheet scale. null when it has no usable scale (a shape crossing a box
// edge or outside every box has none: never the sheet's own scale). `dims` is the frame the units_per_px is in.
export function ringFeet(shape, dims, sheet = {}) {
  const pts = shape?.verts_norm;
  if (!dims || !Array.isArray(pts) || pts.length < 3) return null;
  let upp = sheet.units_per_px;
  if (sheet.calibration_regions?.length) {
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    const touching = sheet.calibration_regions.filter((r) => { const [x0, y0, x1, y1] = r.bounds_norm; return Math.max(...xs) >= x0 && Math.min(...xs) <= x1 && Math.max(...ys) >= y0 && Math.min(...ys) <= y1; });
    // a shape clear of every viewport is measured at the sheet's scale; one crossing a viewport's edge has no single scale
    if (touching.length) {
      const r = resolveCalibration(sheet, "floor_area", shape);
      upp = r.status === "resolved" && touching.length === 1 ? r.upp : 0;
    }
  }
  if (!(upp > 0)) return null;
  return pts.map(([x, y]) => [x * dims.w * upp, y * dims.h * upp]);
}

// A traced line's points in feet for the Sitework card's cross sections: [[x_ft, elevation_ft], ...] with the elevation UP
// (the page's y runs down). `typed` is the section's printed scales as feet per paper inch ({ x, y }, e.g. 1"=10' and
// 1"=5'), read against `dims` in baseline pixels (72 x 2 per paper inch); without it the sheet's own calibration: its
// horizontal & vertical axis scales, else its one scale (no vertical exaggeration). { error } when there is no usable scale.
export const BASELINE_PX_PER_IN = 144;
export function lineFeet(shape, dims, sheet = {}, typed = null) {
  const pts = shape?.verts_norm;
  if (!Array.isArray(pts) || pts.length < 2) return { error: "The line has fewer than two points." };
  if (!dims?.w || !dims?.h) return { error: "The sheet's size is not known yet: open the sheet once." };
  let ux, uy, how;
  if (typed) {
    ux = typed.x / BASELINE_PX_PER_IN; uy = typed.y / BASELINE_PX_PER_IN; how = "typed";
  } else {
    const r = resolveCalibration(sheet, "linear", shape);
    if (r.status !== "resolved") return { error: r.reason || "The sheet has no scale." };
    ux = r.axis_upp?.x ?? r.upp; uy = r.axis_upp?.y ?? r.upp; how = r.axis_upp ? "axes" : "uniform";
  }
  if (!(ux > 0 && uy > 0)) return { error: "The sheet has no scale." };
  return { points: pts.map(([x, y]) => [x * dims.w * ux, -y * dims.h * uy]), how };
}
