// Automatic Flooring metadata must not create material scope in another trade,
// or promote a reader's flagged fields before source review.
export function canSeedFlooringSpec(condition, schedule = null) {
  if (condition?.trade && condition.trade !== "flooring") return false;
  return !schedule?.needs_review && !["review", "rejected"].includes(schedule?.confidence)
    && !(schedule?.review_reasons || []).some((reason) => String(reason).startsWith("unverified:"));
}

// Build-up (supporting materials) shared helpers — the vocabulary + Sourcebook
// lookups behind a condition's c.buildup[] rows. Extracted verbatim from
// TakeoffCanvas.jsx so the docked TakeoffsPanel's materials editor and the
// canvas share ONE copy (no canvas↔panel import cycle). Pure, zero imports;
// none of the quantity math changed.

// roles a supporting material can take (the finish is its own line, managed separately)
// "attic_stock": maintenance material furnished to the owner — a percentage of what is INSTALLED,
// carried as its own row (coverage = base units per unit bought, e.g. 450 SF per SY at 2%).
// The order report figures it on the installed measure, never the wasted order.
export const BUILDUP_ROLES = ["", "adhesive", "primer", "self_leveler", "prep", "weld_rod", "trim", "base", "transition", "moisture_barrier", "membrane", "sealant", "labor", "sundry", "attic_stock"];
// "seam_lf" is the FIGURED seam length from the roll layout (lib/rollgoods.js seamLfForStrips) —
// what a heat-weld rod or a carpet seam tape is bought by. It is only non-zero on a roll-goods
// condition whose roll spec is set; unfigured, a row on it reads "needs a measure" rather than
// guessing a percentage of the perimeter (which is what it used to do).
// "band_lf" is the KERDI-BAND length the MEMBRANE cut plans figure (lib/membranes.js: butt seams
// when banded + the floor/wall plane change) — what a KERDI-BAND row is bought by, +10% then whole
// rolls like every consumable. 0 until a membrane row on the condition carries a roll profile.
// The stair bases (steps = risers, treads, nosing_lf, stair_sf, landing_sf, stringer_lf) read a
// stairs condition's flights drawn on the plan (lib/stairs.js → Measure.treads …).
export const BUILDUP_BASES = ["area_sf", "perimeter_lf", "wall_sf", "seam_lf", "band_lf", "count", "manual", "steps", "treads", "risers", "nosing_lf", "stair_sf", "landing_sf", "stringer_lf", "volume_cy", "formula"];

// ── which measure a row should read ──────────────────────
// EVERY basis in this file defaults to area_sf, and every assembly in the
// library is floor-shaped, so a WALL TILE condition — whose only measure is
// wall SF, traced with the Surface tool — populated three rows that read floor
// area, found none, and quantified NOTHING. Not the waterproofing the estimator added, not
// the tile, not the install labor: the rail said "— needs a measure" in grey
// and the estimate carried the lines with no quantity at all. A condition can
// only ever be measured in what its shapes measure, so the row should ask for
// THAT.
//
// Floor wins when a condition carries both (its walls are the incidental
// measure, and area_sf is what every existing row already reads — this never
// re-points a row that is already working). Nothing here guesses across an
// empty condition: with no shapes at all, area_sf stays the default it was.
export const BASIS_LABEL = { area_sf: "floor SF", wall_sf: "wall SF", perimeter_lf: "LF", count: "EA", seam_lf: "seam LF", band_lf: "band LF", manual: "manual", volume_cy: "CY", formula: "formula",
  steps: "steps (risers)", treads: "treads", risers: "risers", nosing_lf: "nosing LF", stair_sf: "stair SF", landing_sf: "landing SF", stringer_lf: "stringer LF" };

/** The basis a condition's OWN measures can answer. `q` is {sf, wall, lf, ea}
 *  — the canvas's railQty row or the panel's visRow, either spelling. */
export function conditionBasis(q) {
  const sf = Number(q?.sf ?? q?.floor_sf) || 0;
  const wall = Number(q?.wall ?? q?.wall_sf) || 0;
  const lf = Number(q?.lf) || 0;
  const ea = Number(q?.ea) || 0;
  if (sf > 0) return "area_sf";
  if (wall > 0) return "wall_sf";
  if (lf > 0) return "perimeter_lf";
  if (ea > 0) return "count";
  return "area_sf";
}

/** The measure unit a basis is counted in — ONLY for rows priced in the measure
 *  itself. A row bought by the gal/tube/bag keeps its purchase unit; its
 *  coverage is what converts, and overwriting it would order square feet of
 *  adhesive. */
const MEASURE_UNITS = new Set(["sf", "lf", "ea", ""]);
// Only the three bases that ARE a measure have a unit to impose. `manual` and
// `seam_lf` do not: a manual row is bought in whatever its own line says (the
// JOLLY trim is LF of stated edge), and forcing it to the measure's unit turns
// sticks of trim into square feet.
const BASIS_UNIT = { area_sf: "sf", wall_sf: "sf", perimeter_lf: "lf", count: "ea", volume_cy: "cy" };
export const basisUnit = (basis) => BASIS_UNIT[basis] || "";
export const unitForBasis = (basis, currentUnit) => {
  const u = basisUnit(basis);
  if (!u) return currentUnit;
  return MEASURE_UNITS.has(String(currentUnit || "").trim().toLowerCase()) ? u : currentUnit;
};

// ── Sourcebook (Spec a product onto a buildup row) ────────────────────────────
// Grout consumption — mirrors backend sourcebook.grout_coverage_sf_per_bag (the
// TDS-validated Mapei formula). Linear in joint width, so it stays exact across
// the whole 1/32"–1/2" joint input range.
const GROUT_DENSITY = 8.33;
export const GROUT_JOINT_MIN = 1 / 32, GROUT_JOINT_MAX = 0.5;
export const GROUT_DEFAULTS = { tile_l_in: 12, tile_w_in: 24, tile_t_in: 0.375, joint_in: 0.125, bag_lbs: 25 };
export function groutCoverageSfPerBag(g) {
  const { tile_l_in: L, tile_w_in: W, tile_t_in: T, joint_in: J, bag_lbs: B } = g || {};
  if (!(L > 0) || !(W > 0) || !(T > 0) || !(J > 0) || !(B > 0)) return 0;
  return B / (((L + W) / (L * W)) * T * J * GROUT_DENSITY);
}

// ── the same rate, on a row measured in LINEAR feet (tile base) ───────────────
// A grout or mortar spread rate is consumed per SQUARE FOOT of the surface being set.
// A base row is measured in LF, so the SF rate has to be divided by the base's FACE SF
// per LF before it can be this row's `coverage` — and face SF per LF IS the height in
// feet (a 6" base is 0.5 SF of face for every LF of run). That identity is the whole
// conversion, and it is why this reads `height_ft` off the CONDITION instead of asking
// for a height a second time. Written in unconverted, the takeoff engine divides LF by
// an SF rate: 500 LF of tile base at 512 sf/bag ordered ONE bag of grout.
export const baseFaceSfPerLf = (heightFt) => (Number(heightFt) > 0 ? Number(heightFt) : 0);

// On a linear row the grout geometry's "tile" is the BASE PIECE. Its height is
// tile_l_in, and it DEFAULTS to the base height off the condition rather than being
// typed a second time — that default is the catalog-cove and field-cut case (one course
// spanning the base), and deriving it is what keeps the two numbers from drifting.
//
// It stays editable for the one case that breaks the single-course identity:
// MULTI-COURSE base. A 6" band of 2×2 mosaic is three courses, with two interior
// horizontal joints the single-course model can't see — read as one 6"×2" piece it
// understates the grout by a third. So a piece height BELOW the base height is honoured
// as-is; at or above it (or unset), the base height wins.
//
// tile_w_in is always the estimator's: the piece WIDTH, and for field-cut base the
// parent tile dimension the installer did NOT rip.
export function groutParamsForRow(g, basis, heightFt) {
  const p = { ...(g || {}) };
  const hIn = Number(heightFt) > 0 ? Number(heightFt) * 12 : 0;
  if (basis !== "perimeter_lf" || !hIn) return p;
  const pieceH = Number(p.tile_l_in);
  if (!(pieceH > 0) || pieceH >= hIn) p.tile_l_in = hIn;
  return p;
}
// Courses in the base — 1 unless the estimator states a shorter piece. Display only:
// a fractional last course is a CUT (waste), never more grout.
export const baseCourses = (g, heightFt) => {
  const hIn = Number(heightFt) > 0 ? Number(heightFt) * 12 : 0;
  const pieceH = Number(g?.tile_l_in);
  return hIn && pieceH > 0 && pieceH < hIn ? hIn / pieceH : 1;
};

// Coverage in the ROW'S OWN basis units per package: area_sf → sf/bag straight off the
// formula, perimeter_lf → lf/bag. NULL means "cannot be figured yet" — no geometry, or a
// linear row on a condition with no height. Callers must then leave `coverage` untouched
// and flag it; writing 0 silently zeroes the line in the buy list and every export.
export function groutCoverageForRow(g, basis, heightFt) {
  const sfPerBag = groutCoverageSfPerBag(groutParamsForRow(g, basis, heightFt));
  if (!(sfPerBag > 0)) return null;
  if (basis !== "perimeter_lf") return sfPerBag;
  const face = baseFaceSfPerLf(heightFt);
  return face > 0 ? sfPerBag / face : null;
}
// Small rates keep two decimals so a mosaic-scale coverage (2.49 sf/bag) doesn't round
// away up to 20% of the order — and never floors to 0. (OT's groutDerivedFields rule.)
export const roundCoverage = (v) => (v >= 10 ? Math.round(v) : Math.round(v * 100) / 100);
export const groutCoverageUnit = (basis) => (basis === "perimeter_lf" ? "lf" : "sf");

// A BASE grout row's rate depends on four inputs and only three live on the row — the
// fourth, the base height, lives on the CONDITION. So this row can go stale with nothing
// on it changing: set the height (or change it), and the stored coverage still reflects
// the old one. An area row can't drift this way and always reads clean.
//
// Returns the coverage this row's geometry NOW derives, or null when it already agrees
// (or can't be figured). Deliberately not an auto-correct: silently rewriting a rate the
// estimator typed is the other failure, and it moves money on a live bid. Same call OT
// makes in coverage.js groutRateStale — the two must stay in step.
export function groutCoverageStale(r, heightFt) {
  if (!r || (r.basis || "area_sf") !== "perimeter_lf") return null;
  const g = { ...GROUT_DEFAULTS, ...(r.grout || {}) };
  const cov = groutCoverageForRow(g, r.basis, heightFt);
  if (!cov) return null;
  const want = roundCoverage(cov);
  return Math.abs((Number(r.coverage) || 0) - want) > 1e-9 ? want : null;
}

// ── sealant: a rate derived from the BEAD, same shape as the grout rate ───────
// Mirrors backend sourcebook.sealant_coverage_lf_per_tube. A cartridge holds a known
// volume and a W × D bead consumes W × D × 12 in³ per LF, so the LF/tube nobody had a
// vendor table for is simply arithmetic: 10.1 oz = 18.2 in³ → 97 LF at 1/8"×1/8",
// against a published ~105 LF for the 10.5 oz tube. Depth defaults to the width — a
// tooled sanitary joint at a change of plane is square. 0 on any bad input, so the
// caller flags instead of writing a coverage that zeroes the line.
const FL_OZ_IN3 = 1.80469;
export const SEALANT_DEFAULTS = { cartridge_fl_oz: 10.1, bead_w_in: 0.125 };
export function sealantCoverageLfPerTube(s) {
  const oz = Number(s?.cartridge_fl_oz), w = Number(s?.bead_w_in);
  const d = Number(s?.bead_d_in) > 0 ? Number(s.bead_d_in) : w;
  if (!(oz > 0) || !(w > 0) || !(d > 0)) return 0;
  return (oz * FL_OZ_IN3) / (w * d * 12);
}
const TIER_ORDER = { good: 0, better: 1, best: 2 };
// products offered for a condition: matching flooring type, defaults first, then tier ladder
export function sourcebookProductsFor(sb, ft) {
  if (!sb || !ft || ft === "unknown") return [];
  const all = (sb.vendors || []).flatMap((v) => v.products || []);
  return all
    // `universal` products are not tied to a finish at all — a waterproofing membrane
    // is substrate work that goes under wall tile, floor tile, or the LVT in a
    // locker-room shower. Type-filtering them meant the one
    // thing an estimator needs to be able to add to ANYTHING was offered on tile only.
    .filter((p) => p.universal || (p.flooring_types || []).includes(ft))
    .sort((a, b) =>
      ((b.default_for || []).includes(ft) ? 1 : 0) - ((a.default_for || []).includes(ft) ? 1 : 0)
      || (TIER_ORDER[a.tier] ?? 9) - (TIER_ORDER[b.tier] ?? 9) || a.name.localeCompare(b.name));
}
export const sourcebookProduct = (sb, key) =>
  key ? (sb?.vendors || []).flatMap((v) => v.products || []).find((p) => p.key === key) : null;

// Best-effort finish-tag / description → flooring_type inference. Shared by the canvas
// condition bar (naming a condition sets its type + auto-populates) and the Scope
// "Add as condition" button. Order matters — most specific first (carpet tile before
// carpet, LVT before VCT, generic "tile" last so it doesn't eat "carpet tile").
// Accessory profiles come FIRST: the accessory word beats the material word —
// "rubber base" is base, "marble threshold" is transition. Base and transitions
// are their own linear-measured trades whatever they're made of (measurePolicy.js
// keys off these types), so the material must never eat the accessory.
// Wall tile + shower/Kerdi resolve to ceramic (Division-9 tile work — never excluded).
const TAG_TYPE_RULES = [
  [/transition|reducer|threshold|schluter/i, "transition"],
  [/cove\s*base|wall\s*base|(^|[^a-z])base([^a-z]|$)/i, "base"],
  [/porcelain/i, "porcelain"],
  [/terrazzo/i, "terrazzo"],
  [/\bstone\b|marble|granite|travertine|slate/i, "stone"],
  [/carpet\s*(tile|plank)|\bcpt\b|modular\s*carpet/i, "carpet_tile"],
  [/carpet|broadloom/i, "carpet"],
  [/\blvt\b|\blvp\b|luxury\s*vinyl|vinyl\s*plank/i, "lvt"],
  [/\bvct\b|vinyl\s*compos/i, "vct"],
  [/sheet\s*vinyl|vinyl\s*sheet|linoleum|\blino\b/i, "sheet_vinyl"],
  [/rubber/i, "rubber"],
  [/hardwood|\bwood\b|engineered/i, "hardwood"],
  [/epoxy|resinous|mma\b/i, "epoxy"],
  [/polished\s*concrete/i, "polished_concrete"],
  [/stair|tread|nosing/i, "stairs"],
  [/ceramic|(^|[^a-z])ct([^a-z]|$)|floor\s*tile|wall\s*tile|shower|kerdi|\btile\b/i, "ceramic"],
];
export function inferFlooringType(tag) {
  const t = (tag || "").trim();
  if (!t) return "";
  for (const [re, ft] of TAG_TYPE_RULES) if (re.test(t)) return ft;
  return "";
}

// ── unit of measure ──────────────────────────────────────────────────────────
// One canonical spelling per unit. Plansets, schedules and hand-typed rows write
// the same unit a dozen ways ("SY", "sq yd", "SQ. YDS.", "LN FT"), and every
// consumer downstream keys off the STRING — UNIT_PER_BASE's `area_sf|sy`
// conversion, the bid-sheet unit column, the PO. An unrecognized spelling doesn't
// warn, it just silently skips the conversion: a 900 SF carpet job orders 900 SY.
// So normalize once, here, and look up on the normalized value.
// Keys are POST-normalization spellings (punctuation already collapsed to single
// spaces), so "SQ. FT." needs no entry of its own — it arrives as "sq ft". Kept
// byte-for-byte in step with takeoff.py _UNIT_ALIASES; test_uom_parity.py fails if
// either side gains an entry the other lacks.
const UNIT_ALIASES = {
  sf: "sf", sqft: "sf", "sq ft": "sf", sft: "sf",
  "square foot": "sf", "square feet": "sf", ft2: "sf",
  sfca: "sf",   // square feet of contact area: how concrete price lists sell forming
  lf: "lf", lnft: "lf", "ln ft": "lf", "lin ft": "lf", "linear ft": "lf",
  "linear foot": "lf", "linear feet": "lf", lft: "lf",
  ft: "lf", foot: "lf", feet: "lf", "lineal ft": "lf", "lineal foot": "lf", "lineal feet": "lf",
  sq: "sq", square: "sq",   // a roofing / siding square (100 SF); "squares" arrives depluralized
  sy: "sy", syd: "sy", sqyd: "sy", "sq yd": "sy",
  "square yard": "sy", "square yards": "sy", yd2: "sy",
  ea: "ea", each: "ea", pc: "ea", pcs: "ea", unit: "ea",
  gal: "gal", gallon: "gal", pail: "pail", bag: "bag", box: "box",
  sheet: "sheet", roll: "roll", tube: "tube", carton: "carton",
  "cy": "cy",
  "cubic yard": "cy",
  "cubic yards": "cy",
  "yd3": "cy",
  "cf": "cf",
  "cubic foot": "cf",
  "cubic feet": "cf",
  "ft3": "cf",
  "m": "m",
  "meter": "m",
  "metre": "m",
  "m2": "m2",
  "m²": "m2",
  "square meter": "m2",
  "square metre": "m2",
  "m3": "m3",
  "m³": "m3",
  "cubic meter": "m3",
  "cubic metre": "m3",
};
// lowercase, collapse whitespace/punctuation runs, then try the alias table four
// ways: as-is, depluralized, despaced, and both ("SQ. YDS." → "sq yds" → "sq yd";
// "S.Y." → "s y" → "sy"). The despaced pass is what catches letter-by-letter
// abbreviations, which plansets write constantly. Unknown units pass through
// cleaned but unchanged — never invented, because a wrong unit beats no unit only
// in the sense that it silently corrupts the bid.
export function normUnit(u) {
  const t = String(u || "").toLowerCase().replace(/[.\s_-]+/g, " ").trim();
  if (!t) return "";
  const bare = t.replace(/ /g, "");
  return UNIT_ALIASES[t] || UNIT_ALIASES[t.replace(/s$/, "")]
    || UNIT_ALIASES[bare] || UNIT_ALIASES[bare.replace(/s$/, "")] || t;
}

// The unit + measure basis a condition's PRIMARY material line takes, per flooring
// type. MIRRORS the `role: finish` (or principal material) line in
// backend/modules/estimator_guide/assemblies/<type>.yaml — test_uom_parity.py pins
// the two together so they cannot drift. Used when a finish line has to be minted
// without a recipe fetch (unknown type, or the waste control minting one): that
// path used to hardcode sf/area_sf, so broadloom carpet came out SF instead of SY
// and wall base came out SF instead of LF.
export const FINISH_UOM = {
  carpet: { unit: "sy", basis: "area_sf" },          // roll goods sell by the yard
  base: { unit: "lf", basis: "perimeter_lf" },       // all base is linear ft
  transition: { unit: "lf", basis: "perimeter_lf" },
};
export const finishUom = (ft) => FINISH_UOM[ft] || { unit: "sf", basis: "area_sf" };

// Which buildup role carries the SPEC'd product for a condition. Field goods have a
// `role: finish` line; base and transition conditions don't (their recipe's principal
// material IS the specified product — "Wall base", "Schluter RENO-TK"). Without this
// the schedule's spec landed on a phantom finish row nobody orders from, and the row
// that DOES get ordered kept its generic recipe name.
const PRIMARY_ROLE_BY_TYPE = { base: "base", transition: "transition" };
export const primaryRole = (ft) => PRIMARY_ROLE_BY_TYPE[ft] || "finish";
// The row the spec belongs on: the type's primary role, else any finish row.
// Null when the buildup has neither (a labor-only stairs condition).
export const primarySpecRow = (rows, ft) => {
  const want = primaryRole(ft);
  return (rows || []).find((r) => r.role === want) || (rows || []).find((r) => r.role === "finish") || null;
};
// Does this flooring type's assembly own a `role: finish` line at all? base /
// transition / stairs don't — minting one for them creates an unorderable SF ghost
// line beside the real material.
export const hasFinishLine = (ft) => primaryRole(ft) === "finish" && ft !== "stairs";

// Should a spec-carrying finish row be minted for this condition when its buildup has none? Never when the condition's
// measure cannot supply the row's basis (a linear run has no area: the row came out an unquantified line at the $1.00
// placeholder, which blocks the readiness gate), and never beside a base / transition row that already is the principal
// material. The measure is the condition's own (measure_kind), else what its material rows take off.
export function shouldMintPrimary(cond, rows, ft) {
  if (primarySpecRow(rows, ft) || !hasFinishLine(ft)) return false;
  const material = (rows || []).filter((r) => r && r.role && r.role !== "labor");
  if (material.some((r) => r.role === "base" || r.role === "transition")) return false;
  const kind = cond?.measure_kind === "each" ? "count" : cond?.measure_kind
    || (material.length && material.every((r) => r.basis === "perimeter_lf" || String(r.unit || "").toLowerCase() === "lf") ? "linear"
      : material.length && material.every((r) => r.basis === "count" || String(r.unit || "").toLowerCase() === "ea") ? "count" : "");
  const { basis } = finishUom(ft);
  if (kind === "linear" && basis !== "perimeter_lf") return false;
  if (kind === "count" && basis !== "count") return false;
  return true;
}

// The parser's finish-schedule CATEGORY (model.FinishScheduleRow.type — a controlled
// vocab the extractor fills from the document) → flooring_type. This is READ from the
// schedule, not guessed from a tag, so it wins over inferFlooringType: an opaque tag
// like "RB-1" or "F-3" carries no keyword, but its row's category does.
const SCHEDULE_TYPE_TO_FLOORING = {
  carpet: "carpet_tile",        // bare "carpet" is ambiguous; modular is the common case
  tile: "ceramic",
  vct: "vct",
  resilient: "lvt",
  transition: "transition",
  base: "base",
};
export const flooringFromScheduleType = (t) =>
  SCHEDULE_TYPE_TO_FLOORING[String(t || "").toLowerCase().trim()] || "";

// Drop material_groups entries that point at build-up rows which are not there.
//
// `populateInto` used to resolve a group's item_ids through the merge keyMap with
// a `|| k` fallback, so a recipe row that was PRUNED during the merge left its
// group referencing a key that no longer existed. The rail resolves item_ids and
// silently skips what it cannot find, so those rows rendered as nothing at all —
// no header, no warning. A ceramic-tile condition lost Tile Base and Substrate
// Prep this way; a carpet condition lost three more, and neither reached the bid.
//
// The mint path is fixed, but every project saved before that carries the dangling
// refs on disk, so repair them at load. Pure and idempotent: a clean condition is
// returned unchanged (same object identity), so this costs nothing on a good doc
// and cannot itself dirty a condition that had no problem.
export function repairMaterialGroups(cond) {
  const groups = cond?.material_groups;
  if (!Array.isArray(groups) || !groups.length) return cond;
  const keys = new Set((cond.buildup || []).map((b) => b?.key).filter(Boolean));
  let changed = false;
  const next = [];
  for (const g of groups) {
    const item_ids = (g.item_ids || []).filter((k) => keys.has(k));
    if (item_ids.length !== (g.item_ids || []).length) changed = true;
    if (!item_ids.length) { changed = true; continue; }   // nothing left to name
    const selected = item_ids.includes(g.selected) ? g.selected : item_ids[0];
    if (selected !== g.selected) changed = true;
    next.push({ ...g, item_ids, selected });
  }
  if (!changed) return cond;
  return { ...cond, material_groups: next.length ? next : undefined };
}
