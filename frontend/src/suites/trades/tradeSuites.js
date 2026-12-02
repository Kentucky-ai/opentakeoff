// The exterior and specialty trade suites on the canvas (2026-11-20): which suite a condition belongs to, what it has
// measured, and the estimate rows its quantities become. Pure: no React, no fetch.
//
// The math is suiteMath.js (the open-source app's, verbatim); the rows mirror backend/suites/<suite>/rows() so the
// Assistant's roof_accessories / ceiling_grid / ... and the panel's "Figure" button write the same rows (same `source.row`
// ids, so either one updates what the other wrote). Siding and glazing figure from elevation RINGS on the sheet's scale:
// the panel hands those to the Assistant (siding_takeoff, glazing_takeoff), which reads the sheet.
import { concreteQuantities, concreteMetric, BAR_LB_PER_FT } from "./concreteMath.js";
import { laborTwin } from "../../lib/assemblies.js";
import { insulationQuantities, insulationRows } from "./insulationMath.js";
import { FEEDER_PREFIXES as MASONRY_FEEDERS, masonryMetric, masonryQuantities, openingReachesWallTop, openingWidth, parseJoint, parseMasonryUnit } from "./masonryMath.js";
import { averageEndArea, footingQuantities, isSiteworkFeeder, parseScaleFtPerIn, parseStation, sectionAreas, slabPavingQuantities, trenchQuantities, EG_TAG, FG_TAG } from "./siteworkMath.js";
import { parsePitch, roofQuantities, soffitQuantities, ceilingQuantities, parseCeilingModule, electricalRollup, plumbingRollup, sidingQuantities, glazingOpening } from "./suiteMath.js";
import { tx } from "../../i18n/index.js";

export const TRADE_SUITES = Object.freeze([
  { id: "roofing", label: tx("Roofing"), prefixes: ["RF-"], trades: ["roofing"], tool: "roof_accessories" },
  { id: "siding", label: tx("Siding"), prefixes: ["SD-"], trades: ["siding"], tool: "siding_takeoff" },
  { id: "soffit_fascia", label: tx("Soffit & fascia"), prefixes: ["SF-"], trades: [], prefixTrades: ["siding", "roofing"], tool: "soffit_fascia_takeoff" },
  { id: "glazing", label: tx("Glazing & storefront"), prefixes: ["GL-"], trades: ["glazing"], tool: "glazing_takeoff" },
  { id: "acoustical_ceilings", label: tx("Acoustical ceilings"), prefixes: ["ACT-"], trades: ["ceiling", "acoustical ceiling"], tool: "ceiling_grid" },
  { id: "electrical", label: tx("Electrical"), prefixes: ["E-", "FA-", "LV-"], trades: ["electrical", "lighting"], prefixTrades: ["fire alarm", "low voltage"], tool: "electrical_rollup" },
  { id: "plumbing", label: tx("Plumbing"), prefixes: ["P-"], trades: ["plumbing"], tool: "plumbing_rollup" },
  // the concrete card (concrete trade check 2026-11-21): a concrete condition's pour, rebar, forms, vapor retarder, finish
  { id: "concrete", label: tx("Concrete"), prefixes: [], trades: ["concrete"], tool: "concrete_card" },
  // insulation (Pass 2): batts, roof board and spray foam, with R-value and thickness on the row; figured on the card
  { id: "insulation", label: tx("Insulation"), prefixes: ["INS-"], trades: ["insulation"], tool: "insulation_card" },
  // masonry (OpenTakeoff #663): a wall condition's units, mortar, joint reinforcement, bars, grout and lintels
  { id: "masonry", label: tx("Masonry"), prefixes: ["M-WALL-"], trades: ["masonry"], tool: "masonry_card" },
  // sitework (open-source PR #671): cross-section average end area, trench, slab / paving, footing excavation. EW- / TR- / PV-
  // as the PR tags them (its FL- / EX- / UT- prefixes are left out: FL-1 is a flooring tag and EX- reads as "existing")
  { id: "sitework", label: tx("Sitework"), prefixes: ["EW-", "TR-", "PV-"], trades: ["sitework", "earthwork", "grading", "paving", "site", "civil", "utilities", "site utilities"], tool: "earthwork_takeoff" },
]);
const BY_ID = new Map(TRADE_SUITES.map((s) => [s.id, s]));
export const EDGE_TAGS = { eave: "RF-EAVE", rake: "RF-RAKE", ridge: "RF-RIDGE", hip: "RF-HIP", valley: "RF-VALLEY" };
const r2 = (n) => Math.round(n * 100) / 100;
const norm = (t) => String(t ?? "").toUpperCase().replace(/[\s-]+/g, "");

const tradeKey = (t) => String(t ?? "").toLowerCase().replace(/[_\s]+/g, " ").trim().replace(/s$/, "");   // "acoustical ceilings" is "acoustical ceiling"
/** The suite a condition's quantities belong to: the tag prefix (RF-EAVE on a General project is still a roof edge), but a
 *  condition that NAMES a trade keeps that trade: a paint condition P-1 is not plumbing, a storefront SF-1 is not soffit,
 *  a flooring RF-1 is not a roof. A prefix counts for a trade-less (or General) condition, or for that suite's own trades;
 *  otherwise the trade decides, else no suite. Roof edges and fixtures are measured, not figured: the card shows on the
 *  field / run. */
// The concrete card is for pours: a volume condition (slab, footing, pad, wall drawn as an area x depth) or counted pads. A
// concrete accessory condition (vapor retarder, gravel, edge forms measured on their own) already is its row: no card.
const CONCRETE_POURS = new Set(["volume", "count", "each"]);
export function conditionSuite(cond) {
  const id = suiteOf(cond);
  // the MEP rollups figure runs and counts: an area or volume condition (temporary power per SF, a trench in CY) under
  // an E- / P- tag has nothing for the card to figure, and showed conduit and wire inputs (trade check, electrical)
  if ((id === "electrical" || id === "plumbing") && ["area", "volume"].includes(cond?.measure_kind)) return null;
  // the section lines (EW-EG / EW-FG) feed the sections card of another condition; a counted structure has nothing to figure
  if (id === "sitework" && (isSiteworkFeeder(cond) || ["count", "each"].includes(cond?.measure_kind))) return null;
  // the concrete card figures pours: a concrete-tagged linear or count condition is not one (concrete trade check)
  if (id === "concrete" && !CONCRETE_POURS.has(String(cond?.measure_kind || ""))) return null;
  // the masonry card figures a wall: an area condition (surface runs or elevation faces). Its feeders (M-OPEN openings,
  // M-LINTEL counts, M-BB / M-CJ runs) are read by the wall's card, and a masonry linear or count condition is its own row.
  if (id === "masonry" && (!["", "area"].includes(String(cond?.measure_kind || ""))
    || MASONRY_FEEDERS.some((p) => String(cond?.finish_tag || "").trim().toUpperCase().startsWith(p)))) return null;
  return id;
}
// a General condition that says it is a floor finish (its flooring type, or its name / product) is never guessed into
// another trade by its tag prefix (beta.2 2026-11-21: RF-1 "Resilient Flooring" showed "Roofing quantities: Pitch, Ice &
// water"); the RF-EAVE / RF-RIDGE edge tags stay roof edges
const FLOOR_WORDS = /\b(floor|flooring|resilient|carpet|lvt|lvp|vct|vinyl|tile|terrazzo|epoxy|rubber|base|transition|tread|nosing|wood|sealed concrete|polished concrete)\b/i;
const saysFloor = (cond) => {
  const ft = String(cond?.flooring_type ?? "").trim().toLowerCase();
  if (ft && ft !== "unknown") return true;
  const words = [cond?.name, cond?.label, cond?.product, cond?.description, ...(cond?.buildup || []).slice(0, 3).map((r) => r?.item)].filter(Boolean).join(" ");
  return FLOOR_WORDS.test(words);
};
function suiteOf(cond) {
  const tag = String(cond?.finish_tag ?? "").trim().toUpperCase();
  const trade = tradeKey(cond?.trade);
  const named = trade && trade !== "general";
  const floorish = !named && saysFloor(cond) && !Object.values(EDGE_TAGS).includes(tag);
  for (const s of TRADE_SUITES) {
    if (!s.prefixes.some((p) => tag.startsWith(p))) continue;
    if (floorish) break;
    if (!named || [...s.trades, ...(s.prefixTrades || [])].map(tradeKey).includes(trade)) return s.id;
  }
  return named ? TRADE_SUITES.find((s) => s.trades.map(tradeKey).includes(trade))?.id ?? null : null;
}
export const suiteById = (id) => BY_ID.get(id);

const pending = (s) => s?.origin?.reviewed === false;
export function shapesOf(shapes, cond, roles, includePencil = true) {
  if (!cond) return [];
  return (shapes || []).filter((s) => s && s.condition_id === cond.id && roles.includes(s.measure_role || "floor_area")
    && (includePencil || !pending(s)));
}
// Which linear condition each roof edge is measured on (roofing trade check 2026-11-21: a company priced its edges on
// its own conditions, "MR-310 Eave trim", and the card read none of them, so it figured no drip edge and called a gable
// roof "no hips or valleys"). In order: the card's "none on this roof"; the role the estimator gave a condition
// (`edge_role`, any linear condition); the RF-EAVE ... tag; the one linear condition whose own name or item says that
// edge and no other (never a gutter or downspout), preferring the one with measured runs.
export const EDGE_ROLES = ["eave", "rake", "ridge", "hip", "valley", "wall"];
const ROLE_TAGS = { ...EDGE_TAGS, wall: "RF-WALL" };
const EDGE_WORDS = { eave: /\beaves?\b/i, rake: /\brakes?\b/i, ridge: /\bridges?\b/i, hip: /\bhips?\b/i, valley: /\bvalleys?\b/i,
  wall: /\b(head|side|step)\s*wall|\bwall flashing|\bstep flashing/i };
export function roofEdgeSources(conditions, inputs = {}, shapes = null) {
  const linear = (conditions || []).filter((c) => (c.measure_kind || "") === "linear");
  const words = (c) => [c.finish_tag, c.name, c.label, ...(c.buildup || []).map((r) => r.item)].filter(Boolean).join(" ");
  const out = {};
  for (const k of EDGE_ROLES) {
    if (inputs[`${k}_condition`] === "none") { out[k] = null; continue; }
    const roled = linear.find((c) => c.edge_role === k);
    if (roled) { out[k] = roled; continue; }
    const tagged = findCondition(conditions, ROLE_TAGS[k]);
    if (tagged) { out[k] = tagged; continue; }
    const hits = linear.filter((c) => {
      if (c.edge_role) return false;   // already given another role
      const t = words(c);
      return EDGE_WORDS[k].test(t) && !/gutter|downspout/i.test(t) && Object.entries(EDGE_WORDS).every(([o, re]) => o === k || !re.test(t));
    });
    // two candidates by name (the estimator's MR-320 Rake trim and an empty AI-RAKE): the one with measured runs
    const measured = shapes && hits.length > 1 ? hits.filter((c) => (shapes || []).some((x) => x.condition_id === c.id && x.measure_role === "linear")) : hits;
    out[k] = measured.length === 1 ? measured[0] : null;
  }
  return out;
}
/** A build-up row that carries a price: a cost item, a typed unit cost or a productivity rate. */
export const isPricedRow = (r) => !!(r && (r.cost_item_ref || r.productivity_ref || (r.unit_cost != null && r.unit_cost !== "")));
/** A roof edge measured only to feed the card: given a role while none of its rows priced anything (an agent's
 *  document-sourced placeholder row is not a price), or with no build-up at all. It stays out of the bid. */
const SIDING_FEEDERS = new Set(["SD-OPEN", "SD-OSC", "SD-ISC"]);
/** The siding card's feeders (openings and corner runs, backend suites/siding.is_feeder): measured to feed the wall condition's rows. */
export const isSidingFeeder = (c) => String(c?.trade || "").toLowerCase() === "siding" && SIDING_FEEDERS.has(String(c?.finish_tag || "").toUpperCase().split(/\s+/).join(" "));
export const isMeasureOnly = (c) => (!!c?.edge_role && (!!c.measure_only || !(c.buildup || []).some(isPricedRow)))
  || ((isSidingFeeder(c) || isSiteworkFeeder(c)) && !(c.buildup || []).some(isPricedRow));

/** How many unreviewed suggestions (an AI proposal, a revision's carried takeoff) wait on the condition. */
export const pendingFor = (cond, shapes) => (cond ? (shapes || []).filter((s) => s && s.condition_id === cond.id && pending(s)).length : 0);
export function findCondition(conditions, ref) {
  if (!ref) return null;
  return (conditions || []).find((c) => c.id === ref) || (conditions || []).find((c) => norm(c.finish_tag) === norm(ref)) || null;
}
/** Plan SF (a pitched condition keeps plan_sf beside its sloped area), deducts subtracted. */
export const planSf = (shapes) => shapes.reduce((n, s) => n + (Number(s.computed?.plan_sf ?? s.computed?.area_sf) || 0) * (s.measure_role === "deduct" ? -1 : 1), 0);
/** Plan LF of edges (pitch and vertical legs left out: the math makes edges true itself). */
export const planLf = (shapes) => shapes.reduce((n, s) => n + (Number(s.computed?.plan_lf ?? s.computed?.perimeter_lf) || 0), 0);
/** Total LF of a conduit / pipe run: its drops and rises included. */
export const runLf = (shapes) => shapes.reduce((n, s) => n + (Number(s.computed?.perimeter_lf) || 0), 0);
export const count = (shapes) => shapes.reduce((n, s) => n + (Number(s.computed?.count) || 1), 0);
const mult = (c) => (Number(c?.multiplier) > 0 ? Number(c.multiplier) : 1);   // a decimal multiplier is kept (×1.5)

const row = (r, item, role, unit, qty, how) => ({ row: r, item, role, unit, qty, how });
const keep = (rows) => rows.filter((r) => r.qty && r.qty > 0);

// ── rows: the same as backend/suites/<suite>/__init__.py rows() ───────────
export function roofRows(q) {
  const t = q.edges_true_lf;
  const out = [
    row("covering", "Roof covering (squares, waste included)", "finish", "sq", q.squares_with_waste,
      `${q.sloped_sf} SF sloped at ${q.pitch} ÷ 100 × (1 + ${q.waste_pct}% ${q.waste_source})`),
    row("underlayment", "Underlayment", "material", "sf", q.underlayment_sf, `sloped roof area at ${q.pitch}`),
    row("drip_edge", "Drip edge", "material", "lf", q.drip_edge_lf, `eaves ${t.eave} + true rakes ${t.rake} LF`),
    row("starter", "Starter strip", "material", "lf", q.starter_lf, `eaves ${t.eave} LF`),
    row("ridge_cap", "Ridge / hip cap", "material", "lf", q.ridge_cap_lf, `ridges ${t.ridge} + true hips ${t.hip} LF`),
  ];
  if (t.valley > 0) out.push(row("valley", "Valley flashing / lining", "material", "lf", t.valley, `true valleys at ${q.pitch}`));
  if (q.ice_water_sf) out.push(row("ice_water", "Ice & water shield", "material", "sf", q.ice_water_sf, "eave and valley bands as stated"));
  return keep(out);
}
export function soffitRows(q) {
  const out = [
    row("soffit", "Soffit (order SF, waste included)", "finish", "sf", q.soffit_order_sf,
      `eaves ${q.eave_soffit_sf} + rakes ${q.rake_soffit_sf} + corners ${q.corner_sf} SF × (1 + ${q.waste_pct}%)`),
    row("fascia", "Fascia", "material", "lf", q.fascia_lf, "eaves + true rakes"),
    row("wall_receiver", "Soffit wall receiver / J", "material", "lf", q.wall_receiver_lf, "along the wall line"),
  ];
  if (q.vent?.vented_soffit_lf) out.push(row("vented_soffit", "Vented soffit (intake)", "material", "lf", q.vent.vented_soffit_lf,
    `${q.vent.intake_nfa_in2} in² intake NFA at ${q.vent.ratio}`));
  return keep(out);
}
export function ceilingRows(q) {
  const out = [
    row("tiles", "Lay-in ceiling tiles (order, waste included)", "finish", "ea", q.tiles_order,
      `${q.tiles} tiles at ${q.tile_sf} SF × (1 + ${q.waste_pct}% ${q.waste_source})`),
    row("main_runners", `Main runners (${q.main_piece_ft} ft)`, "material", "ea", q.main_runners,
      `${q.main_runner_lf} LF at ${q.main_spacing_ft} ft spacing (${q.main_piece_source})`),
    row("cross_tees_long", `Cross tees ${q.cross_tee_long_ft} ft`, "material", "ea", q.cross_tees_long, "average density"),
    row("cross_tees_short", `Cross tees ${q.cross_tee_short_ft} ft`, "material", "ea", q.cross_tees_short, "square module mid-bay tees"),
    row("wall_angle", "Wall angle / wall molding", "material", "lf", q.wall_angle_lf, "ceiling area perimeters"),
  ];
  if (q.hangers) out.push(row("hangers", "Hanger wires", "material", "ea", q.hangers, `every ${q.hanger_spacing_ft} ft along the mains`));
  return keep(out);
}
export function sidingRows(q) {
  const out = [
    row("siding", "Siding (order SF, waste included)", "finish", "sf", q.order_sf,
      `net ${q.net_sf} SF (gross ${q.gross_sf} − openings ${q.openings_sf}) × (1 + ${q.waste_pct}% ${q.waste_source})`
      + (q.pieces ? `; = ${q.pieces} lap pieces (${q.piece}) — a count of this same siding, not a second line to price` : "")),
    row("starter", "Siding starter strip", "material", "lf", q.starter_lf, "wall bottoms, doors cut out"),
    row("opening_trim", "J-channel / opening trim", "material", "lf", q.opening_trim_lf, "window 4 sides, door 3 sides"),
    row("outside_corner", "Outside corner trim", "material", "lf", q.outside_corner_lf, "SD-OSC, full height"),
    row("inside_corner", "Inside corner trim", "material", "lf", q.inside_corner_lf, "SD-ISC, full height"),
  ];
  return keep(out);
}
export function glazingRows(t) {
  return keep([
    row("glass", "Glass (SF, daylight)", "finish", "sf", t.glass_sf, `${t.lites} lites`),
    row("lites", "Glass lites", "material", "ea", t.lites, "bays × rows per opening"),
    row("mullion", "Mullions (vertical + horizontal)", "material", "lf", t.mullion_lf, `vertical ${t.vertical_mullion_lf} + horizontal ${t.horizontal_mullion_lf} LF`),
    row("frame_perimeter", "Frame perimeter", "material", "lf", t.perimeter_lf, "opening perimeters"),
    row("sealant", "Perimeter sealant", "material", "lf", t.sealant_lf, `perimeter × ${t.sealant_sides} bead(s)`),
  ]);
}
export const runRows = (r) => keep([
  row("wire", `Wire (${r.conductors} conductors x ${r.sets} set(s))`, "material", "lf", r.wire_lf,
    `${r.conduit_lf} LF conduit × ${r.conductors} × ${r.sets} × (1 + ${r.slack_pct}% slack)`),
  row("couplings", "Conduit couplings", "material", "ea", r.couplings, "one per conduit stick"),
  row("straps", "Conduit straps / supports", "material", "ea", r.straps, "per support spacing"),
]);
export const deviceRows = (d) => keep([row("boxes", "Device boxes", "material", "ea", d.boxes, "one per device"),
  row("plates", "Device plates", "material", "ea", d.plates, "one per device")]);
export const fixtureRows = (x) => keep([row("whips", "Fixture whips", "material", "lf", x.whip_lf, `${x.ea} × ${x.whip_ft} ft`)]);
export function pipeRows(p) {
  const out = [];
  if (p.hangers) out.push(row("hangers", "Pipe hangers", "material", "ea", p.hangers, `${p.lf} LF ÷ ${p.hanger_every_ft} ft`));
  if (p.fittings_allowance) out.push(row("fittings", "Fittings allowance", "material", "ea", p.fittings_allowance, `${p.fittings_per_100_lf} per 100 LF (an allowance)`));
  if (p.insulation_lf) out.push(row("insulation", "Pipe insulation", "material", "lf", p.insulation_lf, "the run's measured LF"));
  return out;
}

const num = (v) => (v === "" || v == null ? undefined : Number.isFinite(Number(v)) ? Number(v) : undefined);

export const CONCRETE_KINDS = [["slab", "Slab"], ["placement", "Footing / pad (area)"], ["footing", "Footing (run)"], ["pad", "Pads (counted)"], ["wall", "Wall (cast in place)"]];
export function concreteRows(q) {
  const rb = q.rebar;
  const out = [
    row("concrete", "Concrete (order CY, waste included)", "finish", "cy", q.order_cy,
      `${q.net_cy} CY net × (1 + ${q.waste_pct}% waste)`),
  ];
  if (rb) out.push(row("rebar", `Rebar${rb.bar_size ? ` #${rb.bar_size}` : ""} (lap included)`, "material", "lf", rb.lf,
    `${rb.how} + ${rb.lap_pct}% lap${q.lap_splice ? ` (${q.lap_splice.lap_in} in splices on ${q.lap_splice.stock_ft} ft bars)` : ""}${rb.lb != null ? ` = ${rb.lb} lb at ${BAR_LB_PER_FT[rb.bar_size]} lb/ft` : ""}`));
  if (q.kind === "slab") {
    out.push(row("edge_forms", "Slab edge forms", "material", "lf", q.edge_forms_lf, `${q.forms_rule || "one face (the slab edge)"}: the drawn outline's edge (a hole in the outline counts; a deduct shape does not)`));
    out.push(row("vapor_retarder", "Vapor retarder", "material", "sf", q.vapor_retarder_sf, "net slab area"));
    out.push(row("finish", "Slab finish", "material", "sf", q.finish_sf, "net slab area"));
    if (q.mesh_sf) out.push(row("mesh", "Welded wire fabric", "material", "sf", q.mesh_sf, q.mesh_rule));
    if (q.base_cy) out.push(row("base", "Base course (CY)", "material", "cy", q.base_cy, `net slab area × ${q.base_depth_in} in`));
  } else if (q.forms_sfca) {
    out.push(row("forms", "Forms (SFCA, contact area)", "material", "sfca", q.forms_sfca,
      q.kind === "wall" ? `2 × ${q.area_sf} SF face: ${q.forms_rule}` : `${q.forms_rule || "the outline × depth"} × depth`));
  }
  return keep(out);
}

// a wall by default when drawn as surface runs, or as runs under a C-WALL tag; a C-WALL drawn as a plan footprint keeps its
// placement (area x depth, every edge formed): the person picks "Wall" for a face traced on an elevation
const WALL_TAG = /^C-?WALL/i;
function figureConcrete(out, cond, shapes, inputs, metric = false) {
  const inc = inputs.include_pencil !== false, n = mult(cond);
  const area = shapesOf(shapes, cond, ["floor_area", "deduct"], inc), lin = shapesOf(shapes, cond, ["linear"], inc), cnt = shapesOf(shapes, cond, ["count"], inc);
  const surf = shapesOf(shapes, cond, ["surface_area"], inc);
  const depthFt = Number(cond?.params?.depth_ft) > 0 ? Number(cond.params.depth_ft) : undefined;
  const counted = ["count", "each"].includes(cond?.measure_kind);
  const kind = inputs.kind || (counted || (cnt.length && !area.length && !surf.length) ? "pad" : surf.length || (WALL_TAG.test(String(cond?.finish_tag || "")) && lin.length && !area.length) ? "wall"
    : lin.length && !area.length ? "footing" : depthFt && depthFt > 1 ? "placement" : "slab");
  const needs = [];
  const bar = { bar_size: inputs.bar_size, spacing_x_in: num(inputs.spacing_x_in), spacing_y_in: num(inputs.spacing_y_in), lap_pct: num(inputs.lap_pct), bars: num(inputs.bars),
    lap_in: num(inputs.lap_in), stock_ft: num(inputs.stock_ft) };
  let q;
  const figure = (args) => { try { return concreteQuantities(args); } catch (e) { needs.push(String(e.message || e)); return null; } };
  if (kind === "wall") {
    // a cast wall (OpenTakeoff #662 C-WALL): surface runs at the wall height, faces traced on an elevation, or plain runs x the
    // typed height; deducts come off. Rebar edges per face: 2 x (length + height).
    let face = 0, perim = 0;
    for (const s of surf) {
      const len = Number(s.computed?.perimeter_lf) || 0, a = Number(s.computed?.area_sf) || 0;
      face += a; perim += 2 * (len + (len > 0 ? a / len : 0));
    }
    const faces = area.filter((s) => s.measure_role !== "deduct");
    face += planSf(area);
    perim += faces.reduce((a, s) => a + (Number(s.computed?.perimeter_lf) || 0), 0);
    const height = num(inputs.height_ft);
    if (lin.length && !height) { needs.push(tx("{{tag}} is drawn as runs: type the wall height from the wall section.", { tag: cond.finish_tag || tx("This condition") })); return { ...out, kind, needs }; }
    if (lin.length) { face += runLf(lin) * height; perim += lin.reduce((a, s) => a + 2 * ((Number(s.computed?.perimeter_lf) || 0) + height), 0); }
    const area_sf = Math.max(0, face) * n, thickness_in = num(inputs.thickness_in) ?? (depthFt ? depthFt * 12 : undefined);
    if (!(area_sf > 0)) { needs.push(tx("{{tag}} has no wall measured: draw surface runs at the wall height, the faces on an elevation, or runs with a height.", { tag: cond.finish_tag || tx("This condition") })); return { ...out, kind, needs }; }
    if (!thickness_in) { needs.push(tx("Wall thickness from the section or wall schedule.")); return { ...out, kind, needs }; }
    q = figure({ kind, area_sf, perimeter_lf: perim * n, rebar_perimeter_lf: perim * n, thickness_in, curtains: num(inputs.curtains), waste_pct: num(inputs.waste_pct), ...bar });
    if (!q) return { ...out, kind, needs };
  } else if (kind === "slab" || kind === "placement") {
    const area_sf = Math.max(0, planSf(area)) * n;
    const perimeter_lf = area.filter((s) => s.measure_role !== "deduct").reduce((a, s) => a + (Number(s.computed?.perimeter_lf) || 0), 0) * n;
    const form_perimeter_lf = area.reduce((a, s) => a + (Number(s.computed?.perimeter_lf) || 0), 0) * n;   // holes are formed too
    const thickness_in = num(inputs.thickness_in) ?? (depthFt ? depthFt * 12 : undefined);
    if (!(area_sf > 0)) { needs.push(`${cond.finish_tag || "This condition"} has no measured area.`); return { ...out, kind, needs }; }
    if (!thickness_in) { needs.push(kind === "slab" ? "Slab thickness from the section or slab schedule." : "Depth from the footing schedule or section."); return { ...out, kind, needs }; }
    const mesh = kind === "slab" ? { mesh_roll_width_ft: num(inputs.mesh_roll_width_ft), mesh_lap_in: num(inputs.mesh_lap_in), base_depth_in: num(inputs.base_depth_in) } : {};
    if (kind === "slab" && (mesh.mesh_roll_width_ft === undefined) !== (mesh.mesh_lap_in === undefined)) needs.push(tx("Welded wire needs the roll width and the side lap: not figured."));
    if (kind === "slab" && (mesh.mesh_roll_width_ft === undefined || mesh.mesh_lap_in === undefined)) { delete mesh.mesh_roll_width_ft; delete mesh.mesh_lap_in; }
    q = figure({ kind, area_sf, perimeter_lf, form_perimeter_lf, thickness_in, waste_pct: num(inputs.waste_pct), ...bar, ...mesh });
    if (!q) return { ...out, kind, needs };
  } else if (kind === "footing") {
    const run_lf = runLf(lin) * n;
    const width_in = num(inputs.width_in), depth_in = num(inputs.depth_in) ?? (depthFt ? depthFt * 12 : undefined);
    if (!(run_lf > 0)) { needs.push(`${cond.finish_tag || "This condition"} has no measured run: draw the footing as a line.`); return { ...out, kind, needs }; }
    if (!width_in || !depth_in) { needs.push("Footing width and depth from the footing schedule or section."); return { ...out, kind, needs }; }
    q = figure({ kind, run_lf, width_in, depth_in, waste_pct: num(inputs.waste_pct), ...bar });
    if (!q) return { ...out, kind, needs };
    if (bar.spacing_x_in && !bar.bars) needs.push("A continuous footing's bars are a count (\"Bars in the run\"), not a spacing.");
  } else {
    const c = count(cnt) * n;
    const length_ft = num(inputs.length_ft), width_ft = num(inputs.width_ft), depth_ft = num(inputs.depth_ft) ?? depthFt;
    if (!(c > 0)) { needs.push(`${cond.finish_tag || "This condition"} has no counted pads.`); return { ...out, kind, needs }; }
    if (!length_ft || !width_ft || !depth_ft) { needs.push("Pad length, width and depth from the footing schedule."); return { ...out, kind, needs }; }
    q = figure({ kind, count: c, length_ft, width_ft, depth_ft, waste_pct: num(inputs.waste_pct), ...bar });
    if (!q) return { ...out, kind, needs };
  }
  if (num(inputs.waste_pct) === undefined) needs.push("No waste typed: 0% carried. Type your pour waste.");
  if (q.rebar && num(inputs.lap_pct) === undefined && bar.lap_in === undefined) needs.push("No lap typed: 0% carried. Type the lap allowance (laps per the spec).");
  if (bar.lap_in !== undefined && num(inputs.lap_pct) !== undefined) needs.push(tx("Both a lap % and a splice length typed: the {{v1}} in splice is used.", { v1: bar.lap_in }));
  if (q.lap_splice && bar.stock_ft === undefined) needs.push(tx("No bar length typed: 20 ft bars carried for the splices (suite allowance)."));
  if (!q.rebar && kind !== "footing" && (bar.spacing_x_in || bar.spacing_y_in)) needs.push("Rebar needs the spacing both ways.");
  if (q.rebar && !q.rebar.bar_size) needs.push("No bar size: the weight is not figured (type #3 to #11).");
  const facts = q.rebar?.lb != null ? [`Rebar weight: ${q.rebar.lb} lb (#${q.rebar.bar_size} at ${BAR_LB_PER_FT[q.rebar.bar_size]} lb/ft)`] : [];
  if (q.rebar?.pieces) facts.push(tx("Rebar pieces: {{pieces}} ({{stock}} ft bars)", { pieces: q.rebar.pieces, stock: q.lap_splice.stock_ft }));
  if (q.edge_form_sfca) facts.push(tx("Slab edge form contact: {{sf}} SF (edge × thickness)", { sf: q.edge_form_sfca }));
  if (metric) {
    const m = concreteMetric(q);
    facts.push(tx("Metric: {{net}} m³ net, {{order}} m³ ordered", { net: m.net_m3, order: m.order_m3 })
      + (m.rebar_kg != null ? tx(", rebar {{kg}} kg", { kg: m.rebar_kg }) : "") + (m.forms_m2 != null ? tx(", forms {{m2}} m²", { m2: m.forms_m2 }) : ""));
  }
  return { ...out, kind, quantities: q, rows: concreteRows(q), needs: [...needs, ...q.not_figured], facts };
}

// ── masonry (OpenTakeoff #663, masonry_takeoff): the same rows as backend/suites/masonry rows() ─────────────────────────
export function masonryRows(q, unitLabel = "") {
  const out = [row("units", `Masonry units${unitLabel ? ` ${unitLabel}` : ""} (order count, waste included)`, "finish", "ea", q.unit_count_order,
    `${q.net_sf} SF net x ${q.units_per_sf} per SF = ${q.unit_count} units x (1 + ${q.waste_pct}% waste)`)];
  if (q.mortar_cf) out.push(row("mortar", "Mortar", "material", "cf", q.mortar_cf, `${q.unit_count} units / 100 x ${q.mortar_cf_per_100_units} CF`));
  if (q.joint_reinforcement_lf) out.push(row("joint_reinforcement", "Joint reinforcement", "material", "lf", q.joint_reinforcement_lf,
    `every ${q.joint_reinforcement_spacing_in} in up the wall, below the top course`));
  if (q.vertical_bar_lf) out.push(row("vertical_bars", "Vertical bars", "material", "lf", q.vertical_bar_lf, `${q.vertical_bar_spacing_in} in on center, gross face`));
  if (q.grout_cf) out.push(row("grout", "Grout", "material", "cf", q.grout_cf, `cells ${q.grout_spacing_in} in on center, gross face`));
  return keep(out);
}

/** The openings condition a masonry wall's card reads: the one picked on the card, "none", else the M-OPEN condition. */
export function masonryOpeningsCondition(cond, conditions, inputs = {}) {
  if (inputs.openings_condition === "none") return null;
  const c = findCondition(conditions, inputs.openings_condition || "M-OPEN");
  return c && c.id !== cond?.id ? c : null;
}

function figureMasonry(out, cond, conditions, shapes, inputs, ctx = {}) {
  const inc = inputs.include_pencil === true, n = mult(cond), metric = !!ctx.metric;
  const tag = cond.finish_tag || tx("This condition");
  const needs = [];
  const unitText = String(inputs.unit ?? "").trim();
  if (!unitText) { needs.push(tx("Unit face from the plans or the wall type: 16x8 (nominal, joint included), or 400x200mm. Never guessed.")); return { ...out, needs }; }
  let face = parseMasonryUnit(unitText, metric);
  if (!face) { needs.push(tx("\"{{unit}}\" is not a unit face this card reads: type it as the plans print it, 16x8 or 400x200mm.", { unit: unitText })); return { ...out, needs }; }
  if (face.mm && face.length_in < 2) { needs.push(tx("\"{{unit}}\" reads as a {{len}} mm long unit on this metric project: if it is in inches, type 16x8in.", { unit: unitText, len: r2(face.length_in * 25.4) })); return { ...out, needs }; }
  if (!face.mm && face.length_in > 48) { needs.push(tx("\"{{unit}}\" reads as a {{len}} in long unit: if it is in mm, type 400x200mm.", { unit: unitText, len: r2(face.length_in) })); return { ...out, needs }; }
  const jointText = String(inputs.joint ?? "").trim();
  if (jointText) {
    const j = parseJoint(jointText, metric);
    if (j == null || j > 1) { needs.push(tx("Mortar joint \"{{joint}}\" is not usable: type it in inches (3/8) or mm (10mm), up to 1 in.", { joint: jointText })); return { ...out, needs }; }
    face = { ...face, length_in: face.length_in + j, height_in: face.height_in + j };
  }
  const height = num(inputs.height_ft);
  const spacing = num(inputs.joint_reinf_in), bar = num(inputs.bar_spacing_in), gs = num(inputs.grout_spacing_in), ga = num(inputs.grout_cell_in2);
  if ((gs === undefined) !== (ga === undefined)) needs.push(tx("Grout needs both the grouted cell spacing and each cell's area: not figured."));
  const grout = gs !== undefined && ga !== undefined;
  const follows = spacing !== undefined || bar !== undefined || grout;
  const surf = shapesOf(shapes, cond, ["surface_area"], inc), faceShapes = shapesOf(shapes, cond, ["floor_area"], inc);
  let gross = 0, finishOpen = 0;
  const runs = [], widths = [], faces = [], unscaled = [];
  for (const s of surf) {
    const c = s.computed || {}, len = Number(c.perimeter_lf) || 0;
    const g = c.wall_sf != null ? Number(c.wall_sf) : (Number(c.area_sf) || 0) + (Number(c.openings_sf) || 0);
    gross += g; finishOpen += Number(c.openings_sf) || 0;
    for (const o of c.openings || []) if (Number(o?.w_ft) > 0) widths.push(Number(o.w_ft));
    runs.push({ length_lf: len, height_ft: Number(s.height_ft) || (len > 0 ? g / len : 0) });
  }
  const ring = (s) => (typeof ctx.ringFt === "function" ? ctx.ringFt(s) : null);
  for (const s of faceShapes) {
    const a = Number(s.computed?.plan_sf ?? s.computed?.area_sf) || 0;
    gross += a;
    const r = ring(s);
    if (r && r.length >= 3) faces.push({ sheet: s.sheet_id, ring: r });
    if (follows && height) runs.push({ length_lf: a / height, height_ft: height });
  }
  if (follows && faceShapes.length && !height) { needs.push(tx("{{tag}} has a face drawn as an area: type the wall height (from the section) for the reinforcing, bars and grout that follow it.", { tag })); return { ...out, needs }; }
  if (!(gross > 0)) { needs.push(tx("{{tag}} has no wall measured: draw surface runs at the wall height, or the faces on an elevation.", { tag })); return { ...out, needs }; }
  const openC = masonryOpeningsCondition(cond, conditions, inputs);
  const opens = [...shapesOf(shapes, cond, ["deduct"], inc), ...shapesOf(shapes, openC, ["floor_area", "deduct"], inc)];
  const openingSf = finishOpen + opens.reduce((a, s) => a + (Number(s.computed?.plan_sf ?? s.computed?.area_sf) || 0), 0);
  let full = 0;
  for (const s of opens) {
    const r = ring(s);
    if (!r || r.length < 3) { unscaled.push(s.id); continue; }
    if (openingReachesWallTop(r, faces.filter((f) => f.sheet === s.sheet_id).map((f) => f.ring)) === true) full += 1;
    else widths.push(openingWidth(r));
  }
  let q;
  try {
    q = masonryQuantities({ gross_sf: gross * n, openings_sf: openingSf * n, unit_length_in: face.length_in, unit_height_in: face.height_in,
      waste_pct: num(inputs.waste_pct), mortar_cf_per_100_units: num(inputs.mortar_cf_per_100), runs: runs.map((r) => ({ ...r, length_lf: r.length_lf * n })),
      joint_reinf_spacing_in: spacing, vertical_bar_spacing_in: bar, grout_spacing_in: grout ? gs : undefined, grout_cell_area_in2: grout ? ga : undefined,
      opening_widths_ft: Array.from({ length: n }, () => widths).flat(), full_height_openings: full * n, lintel_bearing_in: num(inputs.lintel_bearing_in) });
  } catch (e) { needs.push(String(e.message || e)); return { ...out, needs }; }
  if (!(q.net_sf > 0)) { needs.push(tx("{{tag}} has no wall face left after its openings: check the openings sit on this wall.", { tag })); return { ...out, quantities: q, needs }; }
  if (num(inputs.waste_pct) === undefined) needs.push(tx("No waste typed: the 5% suite allowance is carried. Type your unit waste."));
  if (unscaled.length) needs.push(tx("{{n}} opening(s) have no usable scale: their SF is deducted, their lintels are not figured.", { n: unscaled.length }));
  const facts = [tx("Wall: {{gross}} SF gross − {{open}} SF openings = {{net}} SF net; {{per}} units per SF ({{len}} × {{h}} in face)",
    { gross: q.gross_sf, open: q.openings_sf, net: q.net_sf, per: q.units_per_sf, len: r2(face.length_in), h: r2(face.height_in) }),
  tx("Units: {{count}} before waste, {{order}} ordered ({{waste}}% {{source}})", { count: q.unit_count, order: q.unit_count_order, waste: q.waste_pct, source: q.waste_pct === 5 && num(inputs.waste_pct) === undefined ? tx("suite allowance") : tx("stated") })];
  if (openC) facts.push(tx("Openings on {{tag}}: {{count}} traced", { tag: openC.finish_tag || openC.id, count: shapesOf(shapes, openC, ["floor_area", "deduct"], inc).length }));
  if (q.lintels) facts.push(tx("Lintels: {{count}} at {{lengths}} ft ({{total}} LF, {{bearing}} in bearing each side)", { count: q.lintels.count, lengths: q.lintels.lengths_ft.join(", "), total: q.lintels.total_lf, bearing: q.lintels.bearing_in }));
  if (q.full_height_openings) facts.push(tx("{{count}} opening(s) run to the top of the wall: no lintel", { count: q.full_height_openings.count }));
  const lintelC = inputs.lintel_condition ? findCondition(conditions, inputs.lintel_condition) : null;
  if (lintelC) {
    const counted = count(shapesOf(shapes, lintelC, ["count"], inc)) * mult(lintelC), take = widths.length * n;
    if (counted !== take) needs.push(tx("{{counted}} lintels counted on {{tag}} against {{take}} openings that take one: settle the difference (a lintel over a pair of openings, an opening not traced).", { counted, tag: lintelC.finish_tag || lintelC.id, take }));
    else facts.push(tx("Lintels counted on {{tag}}: {{counted}}, one per opening that takes one", { tag: lintelC.finish_tag || lintelC.id, counted }));
  }
  for (const [ref, label] of [["M-BB", tx("Bond beams")], ["M-CJ", tx("Control joints")]]) {
    const c = findCondition(conditions, ref);
    if (c) facts.push(tx("{{label}} ({{tag}}): {{lf}} LF as traced", { label, tag: c.finish_tag, lf: r2(planLf(shapesOf(shapes, c, ["linear"], inc)) * mult(c)) }));
  }
  if (metric) {
    const m = masonryMetric(q);
    facts.push(tx("Metric: {{net}} m² net, {{per}} units per m²", { net: m.net_m2, per: m.units_per_m2 })
      + (m.mortar_m3 != null ? tx(", mortar {{v}} m³", { v: m.mortar_m3 }) : "") + (m.grout_m3 != null ? tx(", grout {{v}} m³", { v: m.grout_m3 }) : "")
      + (m.lintel_lengths_m ? tx(", lintels {{v}} m", { v: m.lintel_lengths_m.join(", ") }) : ""));
  }
  return { ...out, quantities: q, rows: masonryRows(q, unitText), needs: [...needs, ...q.not_figured.map((t) => tx("Not figured: {{what}}", { what: t }))], facts };
}

/** Which insulation the condition is: a typed kind, else INS-BATT / INS-BOARD / INS-SPRAY by tag, else a linear condition is batts. */
export function insulationKind(cond, inputs = {}) {
  if (inputs.kind) return inputs.kind;
  const tag = String(cond?.finish_tag || "").toUpperCase();
  if (tag.startsWith("INS-BOARD") || tag.startsWith("RI-")) return "roof_board";
  if (tag.startsWith("INS-SPRAY")) return "spray_foam";
  return cond?.measure_kind === "linear" || tag.startsWith("INS-BATT") ? "wall_batt" : "roof_board";
}
function figureInsulation(out, cond, shapes, inputs) {
  const inc = inputs.include_pencil === true, n = mult(cond), kind = insulationKind(cond, inputs);
  const needs = [];
  const area = shapesOf(shapes, cond, ["floor_area", "area", "deduct"], inc), lin = shapesOf(shapes, cond, ["linear"], inc);
  const gross = area.filter((s) => s.measure_role !== "deduct");
  const pitchRaw = inputs.pitch != null && inputs.pitch !== "" ? inputs.pitch : cond?.pitch_rise ?? cond?.params?.pitch_rise;
  const pitch = pitchRaw != null && pitchRaw !== "" ? parsePitch(pitchRaw) : undefined;
  if (pitchRaw != null && pitchRaw !== "" && pitch == null) needs.push(`Roof pitch "${pitchRaw}" is not one this tool reads (6/12, 1/4" per ft, 2%).`);
  const args = { kind, height_ft: num(inputs.height_ft), pitch: pitch ?? undefined, thickness_in: num(inputs.thickness_in), r_value: num(inputs.r_value), waste_pct: num(inputs.waste_pct) };
  if (kind === "wall_batt") {
    const lf = runLf(lin) * n;
    if (!(lf > 0)) { needs.push(`${cond.finish_tag || "This condition"} has no measured wall run: draw the walls as a line.`); return { ...out, kind, needs }; }
    args.lf = lf; args.openings_sf = num(inputs.openings_sf) ?? 0;
  } else {
    const plan = planSf(area);
    if (!(gross.length && plan > 0)) { needs.push(`${cond.finish_tag || "This condition"} has no measured area.`); return { ...out, kind, needs }; }
    args.area_sf = plan * n;
    // the card's area already has the condition's deduct shapes taken off (planSf); the math gets plan area as typed
  }
  // the card applies the slope from the pitch: a condition multiplier beside it would count the slope twice, so nothing is
  // figured until the estimator sets the multiplier to 1 (one click on the card)
  if (kind === "roof_board" && pitch != null && Math.abs(n - 1) > 1e-9) {
    return { ...out, kind, multiplierConflict: n, needs: [...needs, `This condition also has a ×${n} multiplier, so slope would count twice.`] };
  }
  const q = insulationQuantities(args);
  needs.push(...q.needs.map((w) => ({ "wall height (typed, or the wall type's)": "Wall height, ft: from the wall type or the sections.", "pitch (rise per 12)": "Roof pitch: read the slope callout (6/12, 1/4\" per ft); none printed, raise an RFI.", "thickness (in)": "Foam thickness, in, from the detail or spec." }[w] || w)));
  if (q.needs.length) return { ...out, kind, quantities: q, needs };
  if (q.r_value == null) needs.push("No R-value typed: the rows print without one. Type the R-value from the wall type, assembly or spec.");
  if (kind !== "spray_foam" && q.thickness_in == null) needs.push("No thickness typed: the rows print without one.");
  if (num(inputs.waste_pct) === undefined) needs.push("No waste typed: 10% suite allowance carried. Type your waste.");
  return { ...out, kind, quantities: q, rows: insulationRows(q), needs };
}

// The ranges the Assistant's routes enforce (backend/trade_suites_api.py request models), so the panel and the
// Assistant refuse the same typed values: [label, min, max, integer?, minExclusive?]. A typed value outside its range
// (a -50% waste, a hanger every 0 ft, 2.5 conductors) is named as a question and nothing is figured from it.
const LIMITS = {
  waste_pct: ["Waste %", 0, 50], ice_eave_ft: ["Ice & water at eaves", 0, 20], ice_valley_ft: ["Ice & water in valleys", 0, 20],
  overhang_in: ["Soffit depth", 0, 120, false, true], rake_overhang_in: ["Rake soffit depth", 0, 120, false, true],
  outside_corners: ["Outside corners", 0, 500, true], hanger_spacing_ft: ["Hanger spacing", 0, 20, false, true],
  main_piece_ft: ["Main runner piece", 0, 40, false, true], conductors: ["Conductors", 1, 50, true], sets: ["Sets", 1, 50, true],
  slack_pct: ["Slack %", 0, 50], coupling_every_ft: ["Conduit stick", 0, 40, false, true], strap_every_ft: ["Support spacing", 0, 40, false, true],
  whip_ft: ["Whip", 0, 100, false, true], hanger_every_ft: ["Hanger spacing", 0, 40, false, true],
  fittings_per_100_lf: ["Fittings per 100 LF", 0, 200, false, true], schedule_qty: ["Schedule QTY", 0, 100000, true],
  exposure_in: ["Lap exposure", 0, 24, false, true], piece_length_ft: ["Piece length", 0, 40, false, true],
  outside_corner_lf: ["Outside corner LF", 0, 1e6], inside_corner_lf: ["Inside corner LF", 0, 1e6],
  sightline_in: ["Sightline", 0, 24], sealant_sides: ["Sealant beads", 1, 2, true],
  thickness_in: ["Thickness", 0, 120, false, true], height_ft: ["Wall height", 0, 100, false, true], r_value: ["R-value", 0, 100, false, true], spacing_x_in: ["Bar spacing (one way)", 0, 48, false, true],
  spacing_y_in: ["Bar spacing (other way)", 0, 48, false, true], lap_pct: ["Lap %", 0, 100], width_in: ["Footing width", 0, 240, false, true],
  depth_in: ["Footing depth", 0, 240, false, true], length_ft: ["Pad length", 0, 100, false, true], width_ft: ["Pad width", 0, 100, false, true],
  depth_ft: ["Pad depth", 0, 20, false, true], bars: ["Bars in the run", 1, 50, true],
  // concrete (OpenTakeoff #662): cast walls, splice laps, welded wire, base course
  curtains: ["Curtains", 1, 2, true], lap_in: ["Lap splice", 0, 240], stock_ft: ["Bar length", 0, 60, false, true],
  mesh_roll_width_ft: ["Welded wire roll width", 0, 20, false, true], mesh_lap_in: ["Welded wire side lap", 0, 60],
  base_depth_in: ["Base course depth", 0, 48, false, true],
  // masonry (OpenTakeoff #663)
  mortar_cf_per_100: ["Mortar per 100 units", 0, 100, false, true], joint_reinf_in: ["Joint reinforcement spacing", 0, 96, false, true],
  bar_spacing_in: ["Vertical bar spacing", 0, 240, false, true], grout_spacing_in: ["Grouted cell spacing", 0, 240, false, true],
  grout_cell_in2: ["Grout per cell", 0, 200, false, true], lintel_bearing_in: ["Lintel bearing", 0, 48],
  // sitework (the same ranges as backend EarthworkBody)
  swell_pct: ["Swell %", 0, 100], shrink_pct: ["Shrink %", 0, 100], max_gap_ft: ["Longest gap between stations", 0, 10000, false, true],
  tr_width_ft: ["Trench width", 0, 50, false, true], tr_depth_ft: ["Trench depth", 0, 50, false, true], bedding_in: ["Bedding depth", 0, 60],
  pipe_od_in: ["Pipe OD", 0, 240], base_thickness_in: ["Subbase thickness", 0, 60], tons_per_cy: ["Tons per CY", 0, 5, false, true],
  ftg_width_ft: ["Footing width", 0, 50, false, true], ftg_depth_ft: ["Footing depth", 0, 20, false, true], working_space_ft: ["Working space", 0, 20],
  excavation_depth_ft: ["Excavation depth", 0, 50, false, true],
};
// The math names its missing inputs by the Assistant's parameter ("pass ice_water.eave_ft"); the card names them by its fields.
const FIELD_LABEL = { "ice_water.eave_ft": tx("Ice & water at eaves, ft"), "ice_water.valley_ft": tx("Ice & water in valleys, ft"), rake_overhang_in: tx("Rake soffit depth, in"),
  pitch: tx("Pitch"), hanger_spacing_ft: tx("Hanger spacing, ft"), hanger_every_ft: tx("Hanger spacing, ft") };
/** Why a typed module is not read, with the unit it probably wants (never applied: the person types it). */
export function moduleQuestion(text) {
  const m = /^\s*(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)\s*$/i.exec(String(text));
  const hint = m ? (Math.max(+m[1], +m[2]) >= 100 ? `${m[1]}x${m[2]}mm` : Math.max(+m[1], +m[2]) > 10 ? `${m[1]}in x ${m[2]}in` : null) : null;
  return tx("\"{{text}}\" is not a lay-in module: give its unit (2x2, 2x4, 24in x 48in, 600x600mm){{v1}}", { text, v1: hint ? `. Did you mean ${hint}? Type it with its unit.` : "." });
}
/** A not_figured sentence in the card's words (a parameter name becomes the field to fill). */
export const cardWords = (text) => String(text).replace(/pass ([a-z_.]+)/g, (all, name) => (FIELD_LABEL[name] ? tx("type \"{{v1}}\" above", { v1: FIELD_LABEL[name] }) : all));
/** The typed inputs that are not usable, as sentences (empty when every typed value is in range). */
export function invalidInputs(inputs = {}) {
  const out = [];
  for (const [k, [label, lo, hi, integer, exclusive]] of Object.entries(LIMITS)) {
    const raw = inputs[k];
    if (raw === "" || raw == null) continue;
    const v = Number(raw);
    const ok = Number.isFinite(v) && (exclusive ? v > lo : v >= lo) && v <= hi && (!integer || Number.isInteger(v));
    if (!ok) out.push(`${label}: "${raw}" is not usable — enter ${integer ? "a whole number" : "a number"} ${exclusive ? "above" : "from"} ${lo}${exclusive ? "" : ` to ${hi}`}${exclusive ? ` and up to ${hi}` : ""}.`);
  }
  return out;
}

/** Figure one condition's trade quantities from what the canvas measured and the inputs the person typed.
 *  @returns {{suite, tool, quantities?, rows: object[], needs: string[], sources?: object}} — rows empty with needs set
 *  when a document input is missing (never a guess). */
export function figureCondition(cond, conditions, shapes, inputs = {}, ctx = {}) {
  const suite = conditionSuite(cond);
  const S = suiteById(suite);
  const out = { suite, tool: S?.tool, rows: [], needs: [] };
  if (!S) return out;
  const bad = invalidInputs(inputs);
  if (bad.length) { out.needs.push(...bad); return out; }
  if (suite === "siding" || suite === "glazing") {
    const ringFt = ctx.ringFt;
    if (typeof ringFt !== "function") { out.needs.push(`${S.label} figures from the elevation outlines on the sheet's scale: set the sheet scale first.`); return out; }
    return suite === "siding" ? figureSiding(out, cond, conditions, shapes, inputs, ringFt) : figureGlazing(out, cond, shapes, inputs, ringFt);
  }
  if (suite === "concrete") return figureConcrete(out, cond, shapes, inputs, !!ctx.metric);
  if (suite === "masonry") return figureMasonry(out, cond, conditions, shapes, inputs, ctx);
  if (suite === "insulation") return figureInsulation(out, cond, shapes, inputs);
  if (suite === "sitework") return figureSitework(out, cond, conditions, shapes, inputs, ctx);
  // the card figures accepted takeoff, as the estimate counts it; suggestions only when asked (doors trade check)
  const inc = inputs.include_pencil === true;
  if (suite === "roofing") {
    const pitch = inputs.pitch != null && inputs.pitch !== "" ? parsePitch(inputs.pitch) : parsePitch(cond.pitch_rise ?? cond.params?.pitch_rise ?? null);
    if (pitch == null) {
      out.needs.push(inputs.pitch != null && inputs.pitch !== "" ? `Roof pitch "${inputs.pitch}" is not one this tool reads (6/12, 1/4" per ft, 2%).`
        : "Roof pitch: read the slope callout (6/12, 1/4\" per ft); none printed, raise an RFI.");
      return out;
    }
    const field = shapesOf(shapes, cond, ["floor_area", "deduct"], inc);
    const plan_sf = planSf(field) * mult(cond);
    if (!(plan_sf > 0)) { out.needs.push(`${cond.finish_tag || "This condition"} has no measured roof area.`); return out; }
    const edges = {}, sources = { plan_sf: { shapes: field.length, value: r2(plan_sf) } };
    const from = roofEdgeSources(conditions, inputs, shapes);
    for (const [k, tag] of Object.entries(EDGE_TAGS)) {
      const c = from[k];
      edges[k] = c ? planLf(shapesOf(shapes, c, ["linear"], inc)) * mult(c) : 0;
      sources[k] = c ? { condition: c.finish_tag, value: r2(edges[k]) } : { condition: null, value: 0, note: tx("no {{tag}} condition", { tag }) };
    }
    if (from.wall) { const wallLf = planLf(shapesOf(shapes, from.wall, ["linear"], inc)) * mult(from.wall); sources.wall = { condition: from.wall.finish_tag, value: r2(wallLf) }; }
    const ice = { ...(num(inputs.ice_eave_ft) ? { eave_ft: num(inputs.ice_eave_ft) } : {}), ...(num(inputs.ice_valley_ft) ? { valley_ft: num(inputs.ice_valley_ft) } : {}) };
    const q = roofQuantities({ pitch, plan_sf, edges, waste_pct: num(inputs.waste_pct), ...(Object.keys(ice).length ? { ice_water: ice } : {}) });
    return { ...out, quantities: q, sources, rows: roofRows(q), needs: q.not_figured.map(cardWords) };
  }
  if (suite === "soffit_fascia") {
    const overhang = num(inputs.overhang_in);
    if (!overhang) { out.needs.push("Soffit depth (wall face to fascia) from the wall section or eave detail."); return out; }
    const eaveC = findCondition(conditions, inputs.eave_condition || "RF-EAVE");
    const eave = planLf(shapesOf(shapes, eaveC, ["linear"], inc)) * mult(eaveC);
    const rakeC = findCondition(conditions, inputs.rake_condition || "RF-RAKE");
    const rake = planLf(shapesOf(shapes, rakeC, ["linear"], inc)) * mult(rakeC);
    const pitch = inputs.pitch != null && inputs.pitch !== "" ? parsePitch(inputs.pitch)
      : parsePitch(rakeC?.pitch_rise ?? findCondition(conditions, "RF-FIELD")?.pitch_rise ?? null);
    const q = soffitQuantities({ eave_lf: eave, rake_plan_lf: rake, overhang_in: overhang, rake_overhang_in: num(inputs.rake_overhang_in),
      ...(pitch != null ? { pitch } : {}), outside_corners: num(inputs.outside_corners), waste_pct: num(inputs.waste_pct) });
    if (!(eave + rake > 0)) out.needs.push("No eave or rake LF: measure RF-EAVE / RF-RAKE first.");
    return { ...out, quantities: q, rows: q.soffit_sf > 0 ? soffitRows(q) : [], needs: [...out.needs, ...q.not_figured.map(cardWords)] };
  }
  if (suite === "acoustical_ceilings") {
    const mod = inputs.module ? parseCeilingModule(inputs.module, !!inputs.metric) : null;
    if (!mod) { out.needs.push(inputs.module ? moduleQuestion(inputs.module)
      : "Lay-in module from the RCP legend (2x2, 2x4, 24in x 48in, 600x600mm)."); return out; }
    const sh = shapesOf(shapes, cond, ["floor_area", "deduct"], inc);
    const area = Math.max(0, planSf(sh)) * mult(cond);
    const perim = sh.filter((s) => s.measure_role !== "deduct").reduce((n, s) => n + (Number(s.computed?.perimeter_lf) || 0), 0) * mult(cond);
    let q;
    try { q = ceilingQuantities({ area_sf: area, perimeter_lf: perim, module_w_ft: mod.w_ft, module_l_ft: mod.l_ft,
      hanger_spacing_ft: num(inputs.hanger_spacing_ft), main_piece_ft: num(inputs.main_piece_ft), waste_pct: num(inputs.waste_pct) }); }
    catch (e) { out.needs.push(String(e.message || e)); return out; }
    if (!(area > 0)) out.needs.push("No ceiling area measured on this condition.");
    return { ...out, quantities: q, rows: area > 0 ? ceilingRows(q) : [], needs: [...out.needs, ...q.not_figured.map(cardWords)] };
  }
  if (suite === "electrical") {
    const lin = shapesOf(shapes, cond, ["linear"], inc), cnt = shapesOf(shapes, cond, ["count"], inc);
    const tag = cond.finish_tag || cond.id;
    const coupling = num(inputs.coupling_every_ft) || 10, strap = num(inputs.strap_every_ft) || 10;
    const isFixture = /^E-FIX/i.test(tag) || num(inputs.whip_ft) != null;
    const q = electricalRollup({
      runs: lin.length ? [{ tag, conduit_lf: runLf(lin) * mult(cond), conductors: num(inputs.conductors) || 3, sets: num(inputs.sets) || 1,
        slack_pct: num(inputs.slack_pct) ?? 10 }] : [],
      devices: cnt.length && !isFixture ? [{ tag, ea: count(cnt) * mult(cond) }] : [],
      fixtures: cnt.length && isFixture ? [{ tag, ea: count(cnt) * mult(cond), whip_ft: num(inputs.whip_ft) || 6 }] : [],
      coupling_every_ft: coupling, strap_every_ft: strap });
    const rows = [...q.runs.flatMap(runRows), ...q.devices.flatMap(deviceRows), ...q.fixtures.flatMap(fixtureRows)];
    const needs = [];
    if (!lin.length && !cnt.length) needs.push("Nothing measured on this condition yet.");
    if (lin.length && num(inputs.coupling_every_ft) == null) needs.push("Couplings at a 10 ft stick (allowance): override with the product's length.");
    if (lin.length && num(inputs.strap_every_ft) == null) needs.push("Straps every 10 ft (allowance): override with the spec / code spacing.");
    if (isFixture && cnt.length && num(inputs.whip_ft) == null) needs.push("Whips at 6 ft each (allowance): override with the spec's whip length.");
    return { ...out, quantities: q, rows, needs };
  }
  if (suite === "plumbing") {
    const lin = shapesOf(shapes, cond, ["linear"], inc), cnt = shapesOf(shapes, cond, ["count"], inc);
    const tag = cond.finish_tag || cond.id;
    const q = plumbingRollup({
      pipes: lin.length ? [{ tag, lf: runLf(lin) * mult(cond), hanger_every_ft: num(inputs.hanger_every_ft),
        fittings_per_100_lf: num(inputs.fittings_per_100_lf), insulate: !!inputs.insulate }] : [],
      fixtures: cnt.length ? [{ tag, counted: count(cnt) * mult(cond), ...(num(inputs.schedule_qty) != null ? { schedule_qty: num(inputs.schedule_qty) } : {}) }] : [] });
    return { ...out, quantities: q, rows: q.pipes.flatMap(pipeRows), needs: [...q.needs_you, ...q.not_figured.map(cardWords),
      ...(!lin.length && !cnt.length ? ["Nothing measured on this condition yet."] : [])] };
  }
  return out;
}

/** The sentence that says why a covering row was not added beside the condition's own finish row. */
export const heldFinishWhy = (item, qty, unit, how, existing) =>
  tx("The condition already has its own finish row \"{{existing}}\": adding \"{{item}}\" would count the covering twice. Set that row to {{qty}} {{unit22}} ({{how}}), or remove it and add again.", { existing, item, qty, unit22: String(unit).toUpperCase(), how });

/** What applying `rows` to the condition's build-up does: new rows to add, rows this suite wrote to update, unchanged, and
 *  held. A row is "ours" by source {suite, tool, row}, the same key the Assistant's routes match on. A finish row is HELD
 *  (never added) while the condition carries a finish row of its own: two covering lines would double the order. */
// The company-list item a card row prices from (plumbing trade check 2026-11-21: hangers and a fittings allowance went in
// unpriced, with no labor, beside a library that had the hanger and its labor). One material item whose name says it; two
// or more (an elbow and a tee for "fittings") is a choice for the estimator, never a guess.
const PRICE_WORDS = { hangers: /hanger/i, fittings: /fitting/i, insulation: /insulat/i };
function listItemFor(rowKey, items, unit = "") {
  const word = PRICE_WORDS[rowKey];
  if (!word || !items?.length) return null;
  // and bought in the row's unit: "insulation at hanger saddles" per LF is not a hanger each
  const hits = items.filter((x) => (x.category || "material") === "material" && word.test(String(x.name || ""))
    && (!unit || !x.unit || String(x.unit).toLowerCase() === String(unit).toLowerCase()));
  return hits.length === 1 ? hits[0] : null;
}

// The card's inputs as the condition keeps them (they ride autosave; they were lost on reload), with what is being typed
// on top.
export const savedTradeInputs = (cond, live = {}) => ({ ...(cond?.trade_inputs || {}), ...(live || {}) });

// Pricing a card row from the cost list (coordinator decision 2026-11-21, doors trade check): `picks` maps a figured row
// ("sealant") to a cost-list item id, the same items the condition's "Price with" offers. A picked row carries that item's
// cost_item_ref, and the item's labor twin (lib/assemblies laborTwin) comes with it as its own row at the same quantity,
// as a list-priced condition's lines do. A pick whose unit is not the row's ("SF" on an "LF" row) is not applied: it is
// named in `mismatched` instead. With no picks the rows are written unpriced, as before.
const unitWord = (u) => ({ each: "ea", sqft: "sf", "sq ft": "sf", lnft: "lf", "ln ft": "lf" }[String(u ?? "").trim().toLowerCase()] || String(u ?? "").trim().toLowerCase());
// A row the person leaves out ("Leave out of the estimate"): a unit-priced window already carries its glass and frame, so
// the card's "Glass lites" and "Frame perimeter" would reach the estimate as lines with no price (doors trade check
// 2026-11-21). A left-out row is neither added nor updated; one written before stays until removed.
export const LEAVE_OUT = "leave_out";

export function rowPrice(row, pick, items = []) {
  if (pick === LEAVE_OUT) return { leaveOut: true };
  const item = pick ? (items || []).find((x) => x.id === pick) : null;
  if (!item) return null;
  if (unitWord(item.unit || "ea") !== unitWord(row.unit)) return { mismatch: `${item.code || item.name} is priced per ${String(item.unit || "ea").toUpperCase()}; "${row.item}" is figured in ${String(row.unit).toUpperCase()}: not applied.` };
  const labor = item.category === "labor" ? null : laborTwin(item, items);
  return { item, labor };
}

export function planRowWrites(cond, suite, tool, rows, opts = {}) {
  // `opts` is { picks, items }, or the company's item list alone (plumbing's call). A material row the person picked no
  // item for takes the one list item whose name says it, in the row's unit (plumbing: listItemFor); two or more is a
  // choice for the estimator, never a guess.
  const { picks: chosen = {}, items = [] } = Array.isArray(opts) ? { items: opts } : (opts || {});
  const picks = { ...(chosen || {}) };
  for (const r of rows) if (picks[r.row] == null && r.role === "material") { const it = listItemFor(r.row, items, r.unit); if (it) picks[r.row] = it.id; }
  const buildup = cond?.buildup || [];
  const mine = new Map(buildup.filter((r) => r?.source?.suite === suite && r?.source?.tool === tool).map((r) => [r.source.row, r]));
  const foreign = buildup.filter((r) => r && !(r.source?.suite === suite && r.source?.tool === tool));
  // Concrete (coordinator 2026-11-21): the ready-mix row is proposed for every pour unless the condition already carries a PRICED
  // concrete item: then it is held and says "priced by <item>". An unpriced placeholder finish row holds nothing: a silently missing
  // pour is a bid error. Every other trade keeps holding against any finish row of its own.
  const priced = (r) => Boolean(r.cost_item_ref) || [r.unit_cost, r.unit_price, r.price, r.material_cost].some((v) => Number(v) > 0);
  const foreignFinish = foreign.find((r) => r.role === "finish" && (suite !== "concrete" || priced(r)));
  const nameKey = (t) => String(t ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const byName = new Map(foreign.filter((r) => nameKey(r.item)).map((r) => [nameKey(r.item), r]));
  const add = [], update = [], same = [], held = [], mismatched = [], left = [];
  // a picked row's labor twin is written as "<row>:labor"; it is figured whenever its row is priced with a labor item
  const prices = new Map(rows.map((r) => [r.row, rowPrice(r, picks?.[r.row], items)]));
  for (const [k, pr] of prices) if (pr?.mismatch) mismatched.push({ row: k, why: pr.mismatch });
  const figured = new Set(rows.flatMap((r) => (prices.get(r.row)?.labor ? [r.row, `${r.row}:labor`] : [r.row])));
  // rows this suite wrote that the inputs no longer figure (ice & water dropped, the valley removed): still in the build-up
  const stale = [...mine.entries()].filter(([k]) => !figured.has(k)).map(([, r]) => ({ key: r.key, item: r.item, qty: r.manual_qty }));
  for (const r of rows) {
    const old = mine.get(r.row);
    const source = { suite, tool, row: r.row, how: r.how };
    if (prices.get(r.row)?.leaveOut) { left.push(r.row); continue; }
    const twin = !old ? byName.get(nameKey(r.item)) : null;
    if (twin) held.push({ row: r.row, item: r.item, qty: r.qty, unit: r.unit,
      why: tx("The condition already has a row named \"{{item}}\": adding \"{{item2}}\" would count it twice. Set that row to {{qty}} {{unit22}} ({{how}}), or remove it and add again.", { item: twin.item, item2: r.item, qty: r.qty, unit22: String(r.unit).toUpperCase(), how: r.how }) });
    else if (!old && r.role === "finish" && foreignFinish) held.push({ row: r.row, item: r.item, qty: r.qty, unit: r.unit, why: suite === "concrete"
      ? tx("Priced by {{v1}}: this condition already carries a priced concrete item, so \"{{item}}\" is held ({{qty}} {{unit22}}, {{how}}).", { v1: foreignFinish.item || tx("its own concrete item"), item: r.item, qty: r.qty, unit22: String(r.unit).toUpperCase(), how: r.how })
      : heldFinishWhy(r.item, r.qty, r.unit, r.how, foreignFinish.item || "finish") });
    else {
      const pr = prices.get(r.row);
      const priced = pr && !pr.mismatch ? pr : null;
      // the row's own price: the picked item's, else what it already carries (a pick is never undone by leaving it blank)
      const ref = priced ? { cost_item_ref: priced.item.id, cost_category: priced.item.category || "material" } : {};
      if (!old) add.push({ item: r.item, role: r.role, unit: r.unit, basis: "manual", manual_qty: r.qty, waste_pct: 0, waste_src: "condition",
        waste_note: "Any waste is figured into the quantity (see spec).", spec: r.how.slice(0, 300), src: "manual", source, ...ref });
      else if (Math.abs((Number(old.manual_qty) || 0) - r.qty) < 1e-6 && (!priced || old.cost_item_ref === priced.item.id)) same.push(old.key);
      else update.push({ key: old.key, patch: { manual_qty: r.qty, spec: r.how.slice(0, 300), source, ...ref } });
      if (priced?.labor) {
        const lrow = `${r.row}:labor`, lold = mine.get(lrow), lsource = { suite, tool, row: lrow, how: r.how };
        const lref = { cost_item_ref: priced.labor.id, cost_category: "labor" };
        if (!lold) add.push({ item: priced.labor.name || `${r.item} labor`, role: "labor", unit: r.unit, basis: "manual", manual_qty: r.qty, waste_pct: 0,
          waste_src: "condition", spec: r.how.slice(0, 300), src: "manual", source: lsource, ...lref });
        else if (Math.abs((Number(lold.manual_qty) || 0) - r.qty) < 1e-6 && lold.cost_item_ref === priced.labor.id) same.push(lold.key);
        else update.push({ key: lold.key, patch: { manual_qty: r.qty, spec: r.how.slice(0, 300), source: lsource, ...lref } });
      }
    }
  }
  return { add, update, same, held, stale, mismatched, left };
}

// What a card calls a shape: its condition's tag and its place in drawing order ("SD-OPEN opening 2").
function shapeName(id, shapes, conditions, word, fallbackIndex) {
  const s = (shapes || []).find((x) => x.id === id);
  const c = s && (conditions || []).find((x) => x.id === s.condition_id);
  if (!c) return `${word[0].toUpperCase()}${word.slice(1)} ${fallbackIndex + 1}`;
  const mine = (shapes || []).filter((x) => x.condition_id === c.id);
  return `${c.finish_tag || word} ${word} ${mine.findIndex((x) => x.id === id) + 1}`;
}

// ── siding and glazing: from outlines on the sheet's scale (the canvas hands in ringFt(shape) -> feet, or null unscaled) ─────
const idSet = (v) => new Set(Array.isArray(v) ? v : String(v ?? "").split(",").map((x) => x.trim()).filter(Boolean));

function figureSiding(out, cond, conditions, shapes, inputs, ringFt) {
  const inc = inputs.include_pencil === true;
  const doors = idSet(inputs.doors), n = mult(cond);
  const walls = [], openings = [], unscaled = [];
  const take = (s, kind) => {
    const ring = ringFt(s);
    if (!ring || ring.length < 3) { unscaled.push(s.id); return; }
    if (kind === "wall") walls.push({ id: s.id, ring, sheet: s.sheet_id, n });
    else openings.push({ id: s.id, ring, sides: doors.has(s.id) ? 3 : 4, sheet: s.sheet_id, n: kind === "wallopen" ? n : mult(openC) });
  };
  const openC = findCondition(conditions, inputs.openings_condition || "SD-OPEN");
  for (const s of shapesOf(shapes, cond, ["floor_area", "surface_area", "deduct"], inc)) take(s, s.measure_role === "deduct" ? "wallopen" : "wall");
  for (const s of shapesOf(shapes, openC, ["floor_area", "deduct"], inc)) take(s, "open");
  const corner = (typed, ref) => { const t = num(typed); if (t !== undefined) return t; const c = findCondition(conditions, ref); return planLf(shapesOf(shapes, c, ["linear"], inc)) * mult(c); };
  const q = sidingQuantities({ walls, openings, outside_corner_lf: corner(inputs.outside_corner_lf, "SD-OSC"), inside_corner_lf: corner(inputs.inside_corner_lf, "SD-ISC"),
    waste_pct: num(inputs.waste_pct), exposure_in: num(inputs.exposure_in), piece_length_ft: num(inputs.piece_length_ft) });
  const needs = [];
  if (unscaled.length) needs.push(`${unscaled.length} shape(s) have no usable scale (a sheet with no scale, or a shape crossing a viewport scale's edge): left out.`);
  if (!walls.length) needs.push(`${cond.finish_tag || "This condition"} has no wall faces traced on a scaled elevation.`);
  if (!(num(inputs.exposure_in) && num(inputs.piece_length_ft))) needs.push('Lap pieces need the exposure and piece length (spec / product): not figured.');
  const ground = openings.filter((o) => o.sides === 4 && walls.some((w) => w.sheet === o.sheet && Math.abs(Math.max(...o.ring.map((p) => p[1])) - Math.max(...w.ring.map((p) => p[1]))) <= 0.5
    && Math.min(...o.ring.map((p) => p[0])) < Math.max(...w.ring.map((p) => p[0])) && Math.max(...o.ring.map((p) => p[0])) > Math.min(...w.ring.map((p) => p[0])))).map((o) => o.id);
  // a person reads "SD-OPEN opening 2", never the shape's id (doors trade check 2026-11-21)
  const openName = new Map(openings.map((o, i) => [o.id, shapeName(o.id, shapes, conditions, "opening", i)]));
  if (q.idle_openings?.length) needs.push(`${q.idle_openings.length} opening(s) cut nothing: outside every sided wall on their sheet, or already inside another opening. They take no SF off the siding and get no trim.`);
  if (ground.length) needs.push(`${ground.length} opening(s) stand on a wall's bottom line (doors?): ${ground.map((id) => openName.get(id)).join(", ")}. Tick the doors below (3 trim sides, starter cut out) or leave them as windows.`);
  return { ...out, quantities: q, rows: walls.length ? sidingRows(q) : [], needs,
    choices: { doors: openings.map((o) => ({ id: o.id, name: openName.get(o.id), sf: q.openings.find((x) => x.id === o.id)?.sf, onGround: ground.includes(o.id), door: o.sides === 3 })) } };
}

function figureGlazing(out, cond, shapes, inputs, ringFt) {
  const inc = inputs.include_pencil === true, n = mult(cond);
  const sightline = num(inputs.sightline_in) ?? 2, sides = num(inputs.sealant_sides) === 1 ? 1 : 2;
  const grid = inputs.grid || {}, frames = [], defaulted = [], needs = [], names = new Map();
  // a person reads "GL-SF1 frame 2" (the condition's tag, in drawing order), never the shape's id (doors trade check 2026-11-21)
  shapesOf(shapes, cond, ["floor_area", "surface_area"], inc).forEach((s, i) => names.set(s.id, `${cond.finish_tag || "Frame"} frame ${i + 1}`));
  for (const s of shapesOf(shapes, cond, ["floor_area", "surface_area"], inc)) {
    const name = names.get(s.id);
    const ring = ringFt(s);
    if (!ring || ring.length < 3) { needs.push(`${name} is on a sheet with no scale: left out.`); continue; }
    const g = grid[s.id];
    for (const k of ["bays", "rows"]) if (g?.[k] !== undefined && g[k] !== "" && !(Number.isInteger(Number(g[k])) && Number(g[k]) >= 1 && Number(g[k]) <= 200)) { needs.push(`${name}: ${k} "${g[k]}" is not a whole number from 1 to 200.`); }
    const bays = Math.max(1, Math.trunc(num(g?.bays) || 0)) || 1, rows = Math.max(1, Math.trunc(num(g?.rows) || 0)) || 1;
    if (!(num(g?.bays) && num(g?.rows))) defaulted.push(name);
    frames.push(glazingOpening({ id: s.id, ring, bays, rows, sightline_in: sightline, sealant_sides: sides }));
  }
  if (defaulted.length) needs.push(`${defaulted.length} frame(s) have no bays x rows: taken as 1 x 1 (${defaulted.slice(0, 6).join(", ")}). Read each grid off the elevation.`);
  if (num(inputs.sightline_in) === undefined) needs.push('Sightline not given: 2" carried (the suite\'s stated allowance); take it from the spec.');
  for (const f of frames) if (!f.rectangular) needs.push(`${names.get(f.id)} is not a rectangle: lites and mullions are figured on its bounding box.`);
  const sum = (k) => frames.reduce((a, f) => a + f[k], 0) * n;
  const t = { frames: frames.length * n, frame_sf: r2(sum("frame_sf")), lites: sum("lites"), glass_sf: r2(sum("glass_sf")),
    vertical_mullion_lf: r2(sum("vertical_mullion_lf")), horizontal_mullion_lf: r2(sum("horizontal_mullion_lf")), perimeter_lf: r2(sum("perimeter_lf")),
    sealant_lf: r2(sum("sealant_lf")), sealant_sides: sides, sightline_in: sightline };
  t.mullion_lf = r2(t.vertical_mullion_lf + t.horizontal_mullion_lf);
  return { ...out, quantities: t, rows: frames.length ? glazingRows(t) : [], needs,
    choices: { frames: frames.map((f) => ({ id: f.id, name: names.get(f.id), width_ft: f.width_ft, height_ft: f.height_ft, lites: f.lites, lite_dlo: f.lite_dlo, glass_sf: f.glass_sf })) } };
}

// ── sitework (open-source PR #671) ─────────────────────────────────────────
export const SITEWORK_KINDS = [["sections", tx("Cross sections (average end area)")], ["trench", tx("Trench")], ["slab_paving", tx("Slab / paving")], ["footing", tx("Footing excavation")]];
/** The sitework mode of a condition: what was picked, else by what it measures (a run: trench, a footing tag: footing; an
 *  area: paving under PV-, else cross sections). */
export function siteworkKind(cond, inputs = {}) {
  if (inputs.kind) return inputs.kind;
  const tag = String(cond?.finish_tag || "").toUpperCase();
  if (cond?.measure_kind === "linear") return /FTG|FOOT/.test(tag) ? "footing" : "trench";
  return tag.startsWith("PV-") ? "slab_paving" : "sections";
}
export function siteworkRows(kind, q) {
  const out = [];
  if (kind === "sections") {
    const t = q.totals;
    out.push(row("cut", "Excavation (cut), bank CY", "material", "cy", t.cut_bcy, "average end area over the stations, cut only"),
      row("fill", "Embankment (fill), compacted CY", "material", "cy", t.fill_ccy, "average end area over the stations, fill only"));
    const shrinkNote = t.shrink_pct ? ` (fill × (1 + ${t.shrink_pct}% shrink))` : "";
    if (t.export_bcy > 0) out.push(row("export", t.swell_pct ? "Export excess cut, loose CY" : "Export excess cut, bank CY", "material", "cy",
      t.swell_pct ? t.export_lcy : t.export_bcy, `cut ${t.cut_bcy} BCY less fill ${t.fill_bank_bcy} BCY${shrinkNote}${t.swell_pct ? `, × (1 + ${t.swell_pct}% swell)` : ""}`));
    if (t.import_bcy > 0) out.push(row("import", "Import borrow, bank CY", "material", "cy", t.import_bcy, `fill ${t.fill_bank_bcy} BCY${shrinkNote} less cut ${t.cut_bcy} BCY`));
  } else if (kind === "trench") {
    out.push(row("trench", "Trench excavation", "material", "cy", q.trench_cy, `${q.length_lf} LF × width × depth`),
      row("bedding", "Pipe bedding", "material", "cy", q.bedding_cy, "trench width × bedding depth"),
      row("backfill", "Trench backfill", "material", "cy", q.backfill_cy, "trench less bedding and the pipe"),
      row("spoil", q.swell_pct ? "Excess spoil, loose CY" : "Excess spoil, bank CY", "material", "cy", q.swell_pct ? q.spoil_lcy : q.spoil_bcy,
        `bedding + pipe displacement${q.swell_pct ? ` × (1 + ${q.swell_pct}% swell)` : ""}`));
  } else if (kind === "slab_paving") {
    out.push(row("surface", "Paving surface", "material", "sy", q.surface_sy, "area ÷ 9"));
    if (q.paving_cy) out.push(row("paving", "Paving / slab volume", "material", "cy", q.paving_cy, "area × thickness"),
      row("edge_forms", "Edge forms (SFCA)", "material", "sfca", q.edge_forms_sfca, "the outline × thickness"));
    if (q.subbase_cy) out.push(row("subbase", "Aggregate subbase", "material", "cy", q.subbase_cy, "area × base thickness"));
    if (q.subbase_tons) out.push(row("subbase_tons", "Aggregate subbase (tons)", "material", "ton", q.subbase_tons, "subbase CY × tons per CY"));
  } else if (kind === "footing") {
    out.push(row("excavation", "Footing excavation", "material", "cy", q.excavation_cy, "run × (width + working space both sides) × depth"),
      row("concrete", "Footing concrete", "material", "cy", q.concrete_cy, "run × width × depth"),
      row("forms", "Footing forms (SFCA)", "material", "sfca", q.forms_sfca, "both faces of the run"),
      row("backfill", "Footing backfill", "material", "cy", q.backfill_cy, "excavation less the footing"));
  }
  return keep(out);
}

/** The typed station rows the card keeps (trade_inputs.stations): blank rows are skipped; a typed number that does not
 *  read is named. */
export function typedStations(list) {
  const stations = [], needs = [];
  for (const s of list || []) {
    if (!s || ["station", "cut_sf", "fill_sf", "printed_cut_cy", "printed_fill_cy"].every((k) => s[k] == null || String(s[k]).trim() === "")) continue;
    const bad = ["cut_sf", "fill_sf", "printed_cut_cy", "printed_fill_cy"].filter((k) => s[k] != null && String(s[k]).trim() !== "" && !(Number.isFinite(Number(s[k])) && Number(s[k]) >= 0));
    if (bad.length) { needs.push(tx("Station {{v1}}: \"{{v2}}\" is not a number of 0 or more.", { v1: s.station || "?", v2: s[bad[0]] })); continue; }
    if (s.cut_sf == null || String(s.cut_sf).trim() === "" || s.fill_sf == null || String(s.fill_sf).trim() === "") { needs.push(tx("Station {{v1}}: type both end areas (cut and fill; 0 where there is none).", { v1: s.station || "?" })); continue; }
    stations.push({ station: String(s.station ?? "").trim(), cut_sf: Number(s.cut_sf), fill_sf: Number(s.fill_sf),
      ...(num(s.printed_cut_cy) != null ? { printed_cut_cy: num(s.printed_cut_cy) } : {}),
      ...(num(s.printed_fill_cy) != null ? { printed_fill_cy: num(s.printed_fill_cy) } : {}), source: "typed" });
  }
  return { stations, needs };
}

/** Traced stations: each EW-EG existing-ground line paired with the EW-FG proposed-grade line of the same station label,
 *  measured on the section's two scales. Anything unpaired, unlabelled or twice-labelled is named, never guessed. */
export function tracedStations(conditions, shapes, inputs, lineFt) {
  const inc = inputs.include_pencil !== false;
  const egC = findCondition(conditions, inputs.eg_condition || EG_TAG), fgC = findCondition(conditions, inputs.fg_condition || FG_TAG);
  const eg = shapesOf(shapes, egC, ["linear"], inc), fg = shapesOf(shapes, fgC, ["linear"], inc);
  const needs = [], stations = [], lines = [];
  if (!eg.length && !fg.length) return { stations, needs, lines, eg: egC, fg: fgC };
  const hx = String(inputs.h_scale ?? "").trim(), vx = String(inputs.v_scale ?? "").trim();
  const ftX = hx ? parseScaleFtPerIn(hx) : null, ftY = vx ? parseScaleFtPerIn(vx) : null;
  if (hx && ftX == null) needs.push(tx("Horizontal scale \"{{v1}}\" does not read: type it as printed (1\"=10', 1:120).", { v1: hx }));
  if (vx && ftY == null) needs.push(tx("Vertical scale \"{{v1}}\" does not read: type it as printed (1\"=5', 1:60).", { v1: vx }));
  if (!!hx !== !!vx) needs.push(tx("Type both section scales (horizontal and vertical), or neither to use the sheet's own."));
  if (needs.length) return { stations, needs, lines, blocked: true, eg: egC, fg: fgC };
  if (typeof lineFt !== "function") return { stations, needs: [tx("Traced section lines need the canvas: open the section sheet.")], lines, blocked: true, eg: egC, fg: fgC };
  const typed = ftX != null ? { x: ftX, y: ftY } : null;
  const groups = new Map();
  const roleName = { eg: tx("existing-ground"), fg: tx("proposed-grade") };
  const add = (s, role) => {
    const lab = String(s.label ?? "").trim(), ft = parseStation(lab);
    if (ft == null) { needs.push(lab ? tx("A {{v1}} line is labelled \"{{v2}}\", which does not read as a station (14+50).", { v1: roleName[role], v2: lab }) : tx("A {{v1}} line has no station label: select it and give it its station (Label, e.g. 14+50).", { v1: roleName[role] })); return; }
    const key = Math.round(ft * 100) / 100;
    const g = groups.get(key) || { station: lab, feet: ft, eg: [], fg: [] };
    g[role].push(s);
    groups.set(key, g);
  };
  for (const s of eg) add(s, "eg");
  for (const s of fg) add(s, "fg");
  const how = new Set();
  for (const g of [...groups.values()].sort((a, b) => a.feet - b.feet)) {
    if (g.eg.length !== 1 || g.fg.length !== 1) {
      needs.push(g.eg.length > 1 || g.fg.length > 1
        ? tx("Station {{v1}} has {{v2}} existing-ground and {{v3}} proposed-grade lines: keep one of each.", { v1: g.station, v2: g.eg.length, v3: g.fg.length })
        : tx("Station {{v1}} has no {{v2}} line yet.", { v1: g.station, v2: g.eg.length ? roleName.fg : roleName.eg }));
      continue;
    }
    const a = lineFt(g.eg[0], typed), b = lineFt(g.fg[0], typed);
    const err = a?.error || b?.error;
    if (err) { needs.push(tx("Station {{v1}}: {{v2}}", { v1: g.station, v2: err })); continue; }
    if (a.how !== b.how) { needs.push(tx("Station {{v1}}: its two lines are on sheets with different scales.", { v1: g.station })); continue; }
    how.add(a.how);
    const area = sectionAreas(a.points, b.points);
    if (area.error) { needs.push(tx("Station {{v1}}: {{v2}}", { v1: g.station, v2: area.error })); continue; }
    lines.push({ station: g.station, ...area });
    stations.push({ station: g.station, cut_sf: area.cut_sf, fill_sf: area.fill_sf, source: "traced" });
  }
  return { stations, needs, lines, how: [...how], eg: egC, fg: fgC, blocked: needs.length > 0 };
}

function figureSitework(out, cond, conditions, shapes, inputs, ctx) {
  const kind = siteworkKind(cond, inputs), inc = inputs.include_pencil !== false, n = mult(cond), needs = [], facts = [];
  const tag = cond?.finish_tag || tx("This condition");
  let q;
  if (kind === "sections") {
    const typed = typedStations(inputs.stations);
    const traced = tracedStations(conditions, shapes, inputs, ctx.lineFt);
    needs.push(...typed.needs, ...traced.needs);
    const all = [...typed.stations, ...traced.stations];
    const base = { ...out, kind, traced };
    if (typed.needs.length || traced.blocked) return { ...base, needs };
    if (all.length < 2) { needs.push(tx("Average end area needs two stations or more: type each station's cut and fill end areas, or trace its existing-ground (EW-EG) and proposed-grade (EW-FG) lines and label them with the station.")); return { ...base, needs }; }
    q = averageEndArea(all, { max_gap_ft: num(inputs.max_gap_ft), swell_pct: num(inputs.swell_pct), shrink_pct: num(inputs.shrink_pct) });
    if (q.errors) return { ...base, needs: [...needs, ...q.errors] };
    if (n !== 1) needs.push(tx("This condition has a ×{{v1}} multiplier: the card does not apply it to cross sections (each station is its own).", { v1: n }));
    for (const s of q.skipped_segments) needs.push(tx("No volume between {{v1}} and {{v2}}: {{v3}}. A missing station between them? Add it, or raise the longest gap if they are one run.", { v1: s.from_station, v2: s.to_station, v3: s.reason }));
    if (traced.how?.includes("uniform")) facts.push(tx("Traced sections are measured at the sheet's one scale (no vertical exaggeration). If the section prints a different vertical scale, type both scales."));
    if (traced.how?.includes("axes")) facts.push(tx("Traced sections are measured on the sheet's horizontal & vertical scales."));
    if (traced.how?.includes("typed")) facts.push(tx("Traced sections are measured at {{v1}} horizontal, {{v2}} vertical.", { v1: inputs.h_scale, v2: inputs.v_scale }));
    if (q.checks.printed_cut_total_cy != null) facts.push(tx("{{v1}} of {{v2}} stations match the printed CY within 1 CY.", { v1: q.checks.matching_stations, v2: q.checks.total_stations }));
    facts.push(tx("Cut {{v1}} BCY and fill {{v2}} CCY are kept separate (never netted).", { v1: q.totals.cut_bcy, v2: q.totals.fill_ccy }));
    if (num(inputs.shrink_pct) === undefined && q.totals.fill_ccy > 0) needs.push(tx("No shrink typed: fill carried at 0% (compacted CY = bank CY). Type the soil's shrink % from the geotechnical report."));
    if (num(inputs.swell_pct) === undefined && q.totals.export_bcy > 0) needs.push(tx("No swell typed: the export is in bank CY. Type the swell % to haul it in loose CY."));
    return { ...base, quantities: q, rows: siteworkRows(kind, q), needs, facts };
  }
  if (kind === "trench" || kind === "footing") {
    const lin = shapesOf(shapes, cond, ["linear"], inc);
    const run = runLf(lin) * n;
    if (!(run > 0)) { needs.push(tx("{{v1}} has no measured run: draw it as a line.", { v1: tag })); return { ...out, kind, needs }; }
    if (kind === "trench") {
      const w = num(inputs.tr_width_ft), d = num(inputs.tr_depth_ft);
      if (!w || !d) { needs.push(tx("Trench width and depth, ft, from the trench detail.")); return { ...out, kind, needs }; }
      q = trenchQuantities({ length_lf: run, width_ft: w, depth_ft: d, bedding_in: num(inputs.bedding_in) ?? 0, pipe_od_in: num(inputs.pipe_od_in) ?? 0, swell_pct: num(inputs.swell_pct) ?? 0 });
      if (q.error) return { ...out, kind, needs: [q.error] };
      if (num(inputs.pipe_od_in) === undefined) needs.push(tx("No pipe OD typed: no pipe displacement taken from the backfill."));
      if (num(inputs.swell_pct) === undefined) needs.push(tx("No swell typed: the spoil is in bank CY."));
    } else {
      const w = num(inputs.ftg_width_ft), d = num(inputs.ftg_depth_ft);
      if (!w || !d) { needs.push(tx("Footing width and depth, ft, from the footing schedule or section.")); return { ...out, kind, needs }; }
      q = footingQuantities({ run_lf: run, width_ft: w, depth_ft: d, working_space_ft: num(inputs.working_space_ft) ?? 0, excavation_depth_ft: num(inputs.excavation_depth_ft) });
      if (q.error) return { ...out, kind, needs: [q.error] };
      if (num(inputs.working_space_ft) === undefined) needs.push(tx("No working space typed: excavated to the footing's width."));
    }
  } else {
    const area = shapesOf(shapes, cond, ["floor_area", "deduct"], inc);
    const area_sf = Math.max(0, planSf(area)) * n;
    const perimeter_lf = area.filter((s) => s.measure_role !== "deduct").reduce((a, s) => a + (Number(s.computed?.perimeter_lf) || 0), 0) * n;
    if (!(area_sf > 0)) { needs.push(tx("{{v1}} has no measured area.", { v1: tag })); return { ...out, kind, needs }; }
    q = slabPavingQuantities({ area_sf, perimeter_lf, thickness_in: num(inputs.thickness_in), base_thickness_in: num(inputs.base_thickness_in), tons_per_cy: num(inputs.tons_per_cy) });
    if (!num(inputs.thickness_in)) needs.push(tx("No paving thickness typed: volume and edge forms not figured (from the paving section)."));
    if (num(inputs.base_thickness_in) && !num(inputs.tons_per_cy)) needs.push(tx("No tons per CY typed: subbase tons not figured (the aggregate supplier's or the spec's)."));
  }
  return { ...out, kind, quantities: q, rows: siteworkRows(kind, q), needs, facts };
}
