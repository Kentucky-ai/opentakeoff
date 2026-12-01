// WALL TRIM PROFILES — which Schluter (or tile) profile finishes each kind of wall-tile EDGE,
// read from the documents with a citation, and how many sticks and corner pieces that buys.
// Pure; no prices (codes and piece TYPES only — the catalog feed stays gitignored).
//
// Decision Q8-A: a profile comes from the spec / legend / finish schedule
// when the documents NAME it ("Schluter-JOLLY at outside corners", RONDEC, DILEX-EHK/AHK,
// SCHIENE, KERDI-BOARD niche, RENO transitions). Otherwise it is a DECISION — cited multiple
// choice, recommended option carried — never a silent default.
//
// Three pieces live here:
//   1. PROFILE_FAMILIES — what each family is for (edge kinds), its corner / end pieces, its stick.
//   2. classifyMention / assignWallProfiles — document text → family per (condition, edge kind),
//      in priority order: estimator override > tag-scoped document > job-wide document > decision.
//   3. stickPlan — the stick cut plan (best-fit decreasing, a piece is never spliced unless it
//      is longer than one stick) and the corner / end piece counts.

import { normTag } from "../../../lib/tags.js";

// Schluter's standard profile length is 2.5 m, listed as 8' 2-1/2" (= 8.2021 ft); the
// default is that stick. Several families also come in 10'
// (the /300 codes) — a family's stick can be overridden per job; the default is the 2.5 m.
export const SCHLUTER_STICK_FT = 2.5 / 0.3048;
export const STICK_LABEL = `8'2½" (2.5 m)`;

// ── EDGE KINDS ─────────────────────────────────────────────────────────────────────────────
// Every edge of a tiled face gets one kind (wallModel.js). `trim: true` kinds are exposed tile
// edges — they need a finished edge (a profile, a bullnose piece or a miter) and raise a
// decision when no document names one. `trim: false` kinds are changes of plane / frames: the
// default is sealant (a movement joint, TCNA EJ171) and no decision is raised, but a document
// that names a profile for them (a DILEX cove at the floor, an inside-corner profile) is honored.
export const EDGE_KINDS = {
  outside_corner: { trim: true, orient: "v", label: "outside corner", plural: "outside corners" },
  exposed_end: { trim: true, orient: "v", label: "exposed end", plural: "exposed ends" },
  top_exposed: { trim: true, orient: "h", label: "top edge (wainscot)", plural: "top edges (wainscot)" },
  // a band that starts above the floor with nothing under it (a wall stack, 2026-09-28)
  bottom_exposed: { trim: true, orient: "h", label: "bottom edge (band above the floor)", plural: "bottom edges (bands above the floor)" },
  niche_edge: { trim: true, orient: "*", label: "niche edge", plural: "niche edges" },
  bench_edge: { trim: true, orient: "*", label: "bench edge", plural: "bench edges" },
  curb_edge: { trim: true, orient: "h", label: "curb edge", plural: "curb edges" },
  opening_edge: { trim: true, orient: "*", label: "window / cased opening edge", plural: "window / cased-opening edges" },
  inside_corner: { trim: false, orient: "v", label: "inside corner", plural: "inside corners" },
  bottom_floor: { trim: false, orient: "h", label: "floor line", plural: "floor lines" },
  bottom_tub: { trim: false, orient: "h", label: "tub / pan line", plural: "tub lines" },
  niche_inside: { trim: false, orient: "*", label: "niche inside corner", plural: "niche inside corners" },
  opening_frame: { trim: false, orient: "*", label: "door frame", plural: "door frames" },
  top_ceiling: { trim: false, orient: "h", label: "ceiling line", plural: "ceiling lines" },
  // where one band of a wall stack meets the next (TL-2 under a TL-4 band): tile to tile, grouted —
  // no profile and no sealant unless the documents call for one there
  band_joint: { trim: false, orient: "h", label: "band joint (tile to tile)", plural: "band joints", noDefault: true },
};
export const TRIM_EDGE_KINDS = Object.keys(EDGE_KINDS).filter((k) => EDGE_KINDS[k].trim);
// the exposed-edge kinds a generic "edge trim" / legend-row mention covers


// ── FAMILIES ───────────────────────────────────────────────────────────────────────────────
// pieces: which pre-made junction pieces the family SELLS (piece TYPES from the Schluter USA
// 2026-04-01 list's Type facet — JOLLY "Out Corner" EV/J…, RONDEC "In Corner" I/…, "Out Corner"
// E/…, "2-Leg Out/In Corner" E2L/I2L…, "End Cap" EK/…, QUADEC "In/Out Corner" EV/Q…). A junction
// the family has no piece for is mitered / butted in the field (counted, no piece).
//   in_turn   — a horizontal trim run turning an INSIDE vertical corner (wainscot top)
//   out_turn  — a horizontal trim run turning an OUTSIDE vertical corner (3-way with the corner trim)
//   inplane   — two trim runs meeting at 90° in the wall's plane (niche frame, wainscot top at an end)
//   end       — a trim run that stops free (at a door frame) — an end cap where one exists
// uses: the edge kinds the family is FOR (a mention with no location words applies to these).
const EDGE_PROTECTION = ["outside_corner", "exposed_end", "top_exposed", "bottom_exposed", "niche_edge", "bench_edge", "curb_edge", "opening_edge"];
// families a document may put AT A BAND JOINT (a divider strip between two tiles) — only when the
// sentence says so (a band joint is never in a family's generic uses)
const BAND_JOINT_FAMILIES = new Set(["JOLLY", "RONDEC", "QUADEC", "SCHIENE", "FINEC", "DECO", "DESIGNLINE", "METAL_EDGE"]);
export const PROFILE_FAMILIES = {
  JOLLY: { label: "Schluter-JOLLY", schluter: true, uses: EDGE_PROTECTION,
    pieces: { out_turn: "JOLLY outside corner (EV/J…)" } },
  RONDEC: { label: "Schluter-RONDEC", schluter: true, uses: EDGE_PROTECTION,
    pieces: { in_turn: "RONDEC inside corner (I/…)", out_turn: "RONDEC outside corner (E/…)",
      inplane: "RONDEC 2-leg outside corner (E2L/…)", end: "RONDEC end cap (EK/…)" } },
  QUADEC: { label: "Schluter-QUADEC", schluter: true, uses: EDGE_PROTECTION,
    pieces: { in_turn: "QUADEC inside/outside corner (EV/Q…)", out_turn: "QUADEC inside/outside corner (EV/Q…)" } },
  SCHIENE: { label: "Schluter-SCHIENE", schluter: true, uses: EDGE_PROTECTION, pieces: {} },
  FINEC: { label: "Schluter-FINEC", schluter: true, uses: EDGE_PROTECTION, pieces: {} },
  DECO: { label: "Schluter-DECO", schluter: true, uses: EDGE_PROTECTION, pieces: {} },
  DESIGNLINE: { label: "Schluter-DESIGNLINE", schluter: true, uses: EDGE_PROTECTION, pieces: {} },
  "DILEX-EHK": { label: "Schluter-DILEX-EHK", schluter: true, uses: ["inside_corner"], pieces: {} },
  "DILEX-AHK": { label: "Schluter-DILEX-AHK", schluter: true, uses: ["bottom_floor", "inside_corner"], pieces: {} },
  "DILEX-HKW": { label: "Schluter-DILEX-HKW", schluter: true, uses: ["bottom_floor", "inside_corner"], pieces: {} },
  "DILEX-HKU": { label: "Schluter-DILEX-HKU", schluter: true, uses: ["bottom_floor", "inside_corner"], pieces: {} },
  "DILEX-EKE": { label: "Schluter-DILEX-EKE", schluter: true, uses: ["inside_corner"], pieces: {} },
  DILEX: { label: "Schluter-DILEX", schluter: true, uses: ["inside_corner", "bottom_floor"], pieces: {} },
  BULLNOSE: { label: "Bullnose tile (matching)", schluter: false, uses: EDGE_PROTECTION, pieces: {} },
  // mentions recorded but never applied to a wall edge: floor transitions, niche / bench bodies
  RENO: { label: "Schluter-RENO", schluter: true, uses: [], floorOnly: true, pieces: {} },
  "KERDI-BOARD-SN": { label: "Schluter-KERDI-BOARD-SN niche", schluter: true, uses: [], product: "niche", pieces: {} },
  "KERDI-BOARD-ZSA": { label: "Schluter-KERDI-BOARD-ZSA", schluter: true, uses: [], product: "board", pieces: {} },
  "DESIGN-NICHE": { label: "Schluter-DESIGN-NICHE", schluter: true, uses: [], product: "niche", pieces: {} },
  "KERDI-BOARD-SB": { label: "Schluter-KERDI-BOARD-SB bench", schluter: true, uses: [], product: "bench", pieces: {} },
  // "metal edge strip" with no product named (a spec calls for one generically)
  METAL_EDGE: { label: "metal edge strip (product not named)", schluter: false, generic: true, uses: EDGE_PROTECTION, pieces: {} },
};
export const PICKABLE_FAMILIES = ["JOLLY", "RONDEC", "QUADEC", "SCHIENE", "FINEC", "BULLNOSE", "DILEX-EHK", "DILEX-AHK", "DILEX-HKW", "SEALANT"];
export const familyLabel = (f) => (f === "SEALANT" ? "sealant (no profile)" : PROFILE_FAMILIES[f]?.label || f);
export const familyBuysSticks = (f) => !!PROFILE_FAMILIES[f]?.schluter && !PROFILE_FAMILIES[f]?.product;

// Longest names first: DILEX-AHK before DILEX, KERDI-BOARD-SN before KERDI.
const FAMILY_PATTERNS = [
  ["KERDI-BOARD-SN", /KERDI[-\s]?BOARD[-\s]?SN/],
  ["KERDI-BOARD-ZSA", /KERDI[-\s]?BOARD[-\s]?ZSA/],
  ["KERDI-BOARD-SB", /KERDI[-\s]?BOARD[-\s]?SB/],
  ["DESIGN-NICHE", /DESIGN[-\s]?NICHE/],
  ["DILEX-EHK", /DILEX[-\s]?EHK/],
  ["DILEX-AHK", /DILEX[-\s]?AHK/],
  ["DILEX-HKW", /DILEX[-\s]?HKW/],
  ["DILEX-HKU", /DILEX[-\s]?HKU/],
  ["DILEX-EKE", /DILEX[-\s]?EKE/],
  ["DILEX", /\bDILEX\b/],
  ["JOLLY", /\bJOLLY\b/],
  ["RONDEC", /\bRONDEC\b/],
  ["QUADEC", /\bQUADEC\b/],
  ["SCHIENE", /\bSCHIENE\b/],
  ["FINEC", /\bFINEC\b/],
  ["DESIGNLINE", /\bDESIGNLINE\b/],
  ["DECO", /SCHL[UÜ]TER[\s,'"-]*DECO\b/],
  ["RENO", /\bRENO[-\s]?(?:T|U|V|TK|RAMP|AEU|AETK)?\b/],
  ["BULLNOSE", /\bBULL[\s-]?NOSE\b/],
  ["METAL_EDGE", /\bMETAL EDGE (?:STRIPS?|TRIM)\b|\bEDGE (?:TRIM|STRIP|PROTECTION)S?\b|\bTERMINATION STRIP/],
];
// where on the wall a sentence puts its profile — location words → edge kinds
const TARGET_WORDS = [
  [/\b(?:OUTSIDE|EXTERNAL|EXTERIOR|OUT)\s+CORNERS?\b|@\s*EXTERNAL|\bARRIS/, ["outside_corner"]],
  [/\b(?:INSIDE|INTERNAL|INTERIOR|IN)\s+CORNERS?\b/, ["inside_corner"]],
  [/WAINSCOT|TOP OF (?:THE )?(?:TILE|WAINSCOT|WALL TILE)|TILE ENDS|WHERE TILE (?:ENDS|STOPS|TERMINATES)|EXPOSED (?:TILE )?EDGE|CUT EDGE|EDGE OF (?:THE )?TILE|TERMINATION|TO PAINT|PAINTED WALL|AND PAINT|DRYWALL|GYP(?:SUM)? BOARD/, ["top_exposed", "exposed_end"]],
  [/\bNICHES?\b/, ["niche_edge"]],
  [/\bCURBS?\b|\bTHRESHOLD OF SHOWER\b/, ["curb_edge"]],
  [/\bBENCH(?:ES)?\b/, ["bench_edge"]],
  [/\bWINDOWS?\b|\bJAMBS?\b|CASED OPENING/, ["opening_edge"]],
  [/\bCOVE\b|WALL[\s/-]*(?:TO[\s-]*)?FLOOR|FLOOR[\s/-]*(?:TO[\s-]*)?WALL|FLOOR LINE/, ["bottom_floor"]],
  [/BETWEEN (?:THE )?(?:WALL )?TILES?\b|BETWEEN (?:TILE )?(?:TYPES|BANDS|FINISHES)|TILE[\s-]TO[\s-]TILE|(?:ACCENT|FEATURE|DECORATIVE|LISTELLO|BORDER|HERRINGBONE) (?:TILE )?(?:BAND|STRIPE|LINER)|CHANGES? (?:OF|IN) (?:WALL )?TILE/, ["band_joint"]],
];
// a sentence about FLOORS (transition strips, floor tile edges, thresholds) — not a wall edge
const FLOOR_CONTEXT = /FLOOR TILE|TRANSITION STRIP|TRANSITIONS? (?:BETWEEN|FROM|TO) (?!.*WALL TILE)|THRESHOLD|CHANGES? IN FLOOR|FLOOR COVERING|CARPET|\bLVT\b|\bVCT\b|\bRESILIENT\b|STRIP CAP|WALL BASE|TILE BASE|\bBASE\b(?! OF)/;
// words that make a sentence about WALL tile even when it also says "floor" or "base"
const WALL_CONTEXT = /WALL TILE|WAINSCOT|SHOWER|SURROUND|BACKSPLASH|\bWT[-\s]?\d|(?:OUTSIDE|INSIDE|EXTERNAL|INTERNAL|EXTERIOR) CORNER|NICHE|CURB|BENCH|WHERE TILE ENDS|HEIGHT OF (?:THE )?WALL/;

const up = (s) => String(s || "").toUpperCase().replace(/[’`]/g, "'");

// One document mention → { family, variant, targets[], floor, generic, specs } or null.
// `text` is the sentence / schedule row; the tag scoping is done by the caller.
export function classifyMention(text) {
  const t = up(text);
  let family = null, variant = "";
  for (const [fam, re] of FAMILY_PATTERNS) {
    const m = t.match(re);
    if (m) { family = fam; variant = m[0].trim(); break; }
  }
  if (!family) return null;
  // a DILEX variant named as "DILEX" + a known suffix elsewhere in the sentence
  const targets = new Set();
  for (const [re, kinds] of TARGET_WORDS) if (re.test(t)) kinds.forEach((k) => targets.add(k));
  const def = PROFILE_FAMILIES[family];
  // a floor sentence with no wall words is a floor mention ("CUT FLOOR TILE W/ SCHLUTER
  // STRIP CAP JOLLY" is the BASE cap; a spec section "edging and transition strips for floor tile")
  const floor = !!def.floorOnly || (FLOOR_CONTEXT.test(t) && !WALL_CONTEXT.test(t));
  // keep only targets the family can serve; none named → the family's own uses (a generic mention)
  const own = [...targets].filter((k) => def.uses.includes(k) || (k === "band_joint" && BAND_JOINT_FAMILIES.has(family)));
  const generic = own.length === 0;
  const specs = {};
  const size = t.match(/(\d+(?:\.\d+)?)\s*MM\b|\b(\d{1,2}\/\d{1,2})\s*(?:"|IN\b|INCH)/);
  if (size) specs.size = size[1] ? `${size[1]} mm` : `${size[2]}"`;
  const code = t.match(/\b(?:A|AE|AC|E|AT|J|Q|RO|PRO)\d{2,3}[A-Z]{1,5}\b/);
  if (code) specs.code = code[0];
  const fin = t.match(/\b(MATTE WHITE|MATTE BLACK|STONE GREY|DARK ANTHRACITE|IVORY|BRUSHED NICKEL|BRUSHED CHROME|BRUSHED STAINLESS|SATIN (?:NICKEL|ANODIZED)|CLEAR ANODIZED|BRUSHED BRASS|ANTIQUE BRONZE|POLISHED CHROME|STAINLESS STEEL|PVC)\b/);
  if (fin) specs.finish = fin[1];
  return { family, variant, targets: generic ? def.uses.slice() : own, generic, floor, specs };
}

// Which condition tags a mention is SCOPED to: a finish-schedule row's own tag, or tags that
// appear in the mention's text / its legend row that name a condition on this job.
export function mentionTags(m, condTags) {
  // condTags: every finish tag on the job (walls, floors, base, schedule rows) — a mention scoped
  // to a BASE tag is that base's, never a job-wide wall mention
  const out = new Set();
  if (m.tag) out.add(normTag(m.tag));
  const hay = up(`${m.text || ""} ${m.row_text || ""}`).replace(/[\s._]+/g, "");
  for (const tag of condTags) {
    const k = normTag(tag);
    if (k && k.length >= 3 && hay.replace(/-/g, "").includes(k)) out.add(k);
  }
  return [...out];
}

/**
 * Resolve the profile of every (condition, edge kind) that occurs on the walls.
 *   need:      [{ condId, tag, kinds:Set|[] }] — the edge kinds each condition's faces carry
 *   mentions:  [{ id, text, row_text?, tag?, source: "finish_schedule"|"spec"|"product"|"text",
 *                 ref, sheet_id?, bbox_norm?, highlights?, page? }]
 *   overrides: { [condId]: { [kind]: family } }  — the estimator's own pick (ink)
 *   hints:     { [condId]: family }              — a build-up trim row that names a family
 * → { byCond: { [condId]: { [kind]: Resolution } }, decisions: [...] }
 * Resolution = { family|null, source: "estimator"|"document"|"decision", scope: "tag"|"job"|null,
 *   citations: [mention…], conflict?: [family…], carried?: family, specs? }
 */
export function assignWallProfiles(need, mentions = [], overrides = {}, hints = {}, jobTags = []) {
  const condTags = [...new Set([...need.map((n) => n.tag), ...jobTags].filter(Boolean))];
  const classified = [];
  for (const m of mentions || []) {
    const c = classifyMention(`${m.text || ""}`);
    if (!c || c.floor || !c.targets.length) continue;
    classified.push({ ...m, ...c, tags: mentionTags(m, condTags) });
  }
  // A legend sheet often DESCRIBES a schedule row in its own words, with the tag in a graphic
  // bubble the text layer does not carry (an interior-design legend: "SCHLUTER-DILEX-AHK ALUMINUM
  // COVE PROFILE FOR WALL INSIDE CORNERS…" is TR-2's row, the clubhouse restrooms). Read as
  // job-wide it put a clubhouse cove on every unit tub's inside corners. A tagless mention of the
  // same family whose words are mostly the words of a tag-scoped row is that row's description:
  // it takes the row's scope.
  const scoped = classified.filter((m) => m.tags.length);
  for (const m of classified) {
    if (m.tags.length) continue;
    const mt = descTokens(m.text);
    let best = null, score = 0;
    for (const t of scoped) {
      if (t.family !== m.family) continue;
      const tt = descTokens(t.text);
      // Jaccard, so a short plan note ("DILEX-AHK at all inside corners") is never absorbed by a
      // long row that happens to contain its few words
      const inter = [...mt].filter((w) => tt.has(w)).length;
      const o = inter / Math.max(1, new Set([...mt, ...tt]).size);
      if (o > score) { score = o; best = t; }
    }
    if (best && score >= 0.5) { m.tags = best.tags.slice(); m.scoped_from = best.ref || best.id || ""; }
  }
  const byCond = {};
  for (const n of need) {
    const key = normTag(n.tag);
    const out = (byCond[n.condId] = {});
    for (const kind of n.kinds) {
      const ov = overrides?.[n.condId]?.[kind];
      if (ov) { out[kind] = { family: ov, source: "estimator", scope: null, citations: [] }; continue; }
      // priority tiers: tag-scoped specific, tag-scoped generic, job-wide specific, job-wide generic
      const tiers = [
        classified.filter((m) => m.tags.includes(key) && !m.generic && m.targets.includes(kind)),
        classified.filter((m) => m.tags.includes(key) && m.generic && m.targets.includes(kind)),
        classified.filter((m) => !m.tags.length && !m.generic && m.targets.includes(kind)),
        classified.filter((m) => !m.tags.length && m.generic && m.targets.includes(kind)),
      ];
      const hit = tiers.find((t) => t.length);
      if (!hit && EDGE_KINDS[kind]?.noDefault) { out[kind] = { family: null, source: "none", scope: null, citations: [] }; continue; }
      if (!hit) {
        out[kind] = { family: null, source: EDGE_KINDS[kind]?.trim ? "decision" : "default", scope: null, citations: [],
          ...(EDGE_KINDS[kind]?.trim ? {} : { family: "SEALANT" }) };
        continue;
      }
      const scope = tiers.indexOf(hit) < 2 ? "tag" : "job";
      const fams = [...new Set(hit.map((m) => m.family))];
      const named = fams.filter((f) => !PROFILE_FAMILIES[f]?.generic);
      if (named.length === 1) {
        const cites = hit.filter((m) => m.family === named[0]);
        out[kind] = { family: named[0], source: "document", scope, citations: cites, specs: cites.find((m) => Object.keys(m.specs).length)?.specs || {} };
      } else if (named.length > 1) {
        out[kind] = { family: null, source: "decision", scope, citations: hit, conflict: named };
      } else {
        // only a generic "metal edge strip" — the documents want a profile but name none
        out[kind] = { family: null, source: "decision", scope, citations: hit, genericOnly: true };
      }
    }
  }
  return { byCond, classified };
}

// the words that say what a profile row IS (family, material, where) — not its boilerplate
const DESC_STOP = new Set(["SCHLUTER", "SYSTEMS", "NOTE", "GC", "TO", "VERIFY", "SIZE", "AND", "OR", "THE", "FOR", "OF", "AT", "WITH", "W", "SEE", "ALL", "COORDINATE", "NEEDED"]);
function descTokens(s) {
  return new Set((up(s).match(/[A-Z]{2,}/g) || []).filter((w) => !DESC_STOP.has(w)));
}

// ── STICKS ─────────────────────────────────────────────────────────────────────────────────
// A trim piece is cut from ONE stick unless it is longer than a stick (then it takes whole sticks
// plus a remainder piece, butted on a connector). Pieces are packed best-fit decreasing, so two
// 4' verticals share an 8'2½" stick and a 6' top piece leaves a 2'2½" drop that a niche side can
// use. Cut plan, not net + %: the drop IS the waste (the roll-goods rule, CLAUDE.md).
export function stickPlan(piecesFt, stickFt = SCHLUTER_STICK_FT, kerfFt = 0) {
  const EPS = 1e-6;
  const cut = [];
  let spliced = 0;
  for (const L0 of piecesFt) {
    let L = Number(L0) || 0;
    if (!(L > EPS)) continue;
    while (L > stickFt + EPS) { cut.push(stickFt); L -= stickFt; spliced++; }
    cut.push(L);
  }
  cut.sort((a, b) => b - a);
  const bins = [];
  for (const p of cut) {
    let best = -1, left = Infinity;
    for (let i = 0; i < bins.length; i++) {
      const room = stickFt - bins[i].used - (bins[i].cuts.length ? kerfFt : 0);
      if (room + EPS >= p && room - p < left) { best = i; left = room - p; }
    }
    if (best < 0) { bins.push({ used: p, cuts: [p] }); }
    else { bins[best].used += p + (bins[best].cuts.length ? kerfFt : 0); bins[best].cuts.push(p); }
  }
  const netFt = cut.reduce((n, p) => n + p, 0);
  return { sticks: bins.length, netFt, dropFt: bins.length * stickFt - netFt, pieces: cut.length, spliced,
    naiveSticks: netFt > EPS ? Math.ceil(netFt / stickFt - 1e-9) : 0, bins };
}
