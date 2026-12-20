// Symbol-sweep review state — pure, so the commit arithmetic the bar, the
// review panel and commitSweep all show is ONE function, node-testable (the
// sheets.js / oneclick.js precedent).
//
// A sweep under review is {matches, withheld, labels?, accepted, dismissed,
// qIndex, excludedTags, seedCounted, ...}:
//   matches       placements past the commit bar — counted unless their label
//                 is excluded
//   withheld      QUESTIONS: one per physical spot (the worker clusters the
//                 readings of one near-miss), each answered accept / dismiss /
//                 left open; open and dismissed ones never commit
//   accepted      withheld indices answered yes
//   dismissed     withheld indices answered no
//   qIndex        the question the keyboard is on
//   excludedTags  drawn labels the estimator unticked: every match carrying
//                 that label stays out of the commit (the sibling-fixture
//                 answer in one click). NO_LABEL stands for "no label".
//   removedMatches match indices left out one by one (a false positive in a
//                 group of 40 no longer forces excluding the whole group)
import { tx } from "../i18n/index.js";

export const NO_LABEL = "∅";

/** The drawn label a placement carries, as a tag key. A worker result carries
 * `label` on each row; the exact-block path carries the aligned `labels`
 * array instead ([seed, ...matches, ...withheld]). */
export function matchTag(s, i) {
  const m = s.matches[i];
  const l = m?.label || s.labels?.[1 + i] || null;
  return (l && l.label) || NO_LABEL;
}

export function questionTag(s, i) {
  const q = s.withheld[i];
  const l = q?.label || s.labels?.[1 + s.matches.length + i] || null;
  return (l && l.label) || NO_LABEL;
}

/** "open" | "accepted" | "dismissed" */
export function questionState(s, i) {
  if (s.accepted?.includes(i)) return "accepted";
  if (s.dismissed?.includes(i)) return "dismissed";
  return "open";
}

/** Per-label groups over the matches, largest first. */
export function tagGroups(s) {
  const groups = [];
  for (let i = 0; i < s.matches.length; i++) {
    const tag = matchTag(s, i);
    const g = groups.find((x) => x.tag === tag);
    if (g) g.n += 1; else groups.push({ tag, n: 1 });
  }
  return groups.sort((a, b) => b.n - a.n);
}

/** Count markers already on the sheet (of the condition Keep writes to: countedPoints), in sheet px: the
 * matches, accepted questions and the boxed one that sit on one of them are
 * "already counted" — Keep leaves them out unless the estimator asks to count
 * them again (e2e 2026-11-20: three fixtures counted by hand, then a sweep kept
 * all six and the bid gate held the proposal on three double counts). A real
 * second instance cannot sit within one symbol's own half-size of the first,
 * so `radius` is half the boxed symbol's larger side (at least 4 px). */
export function symbolRadius(seedRect) {
  if (!Array.isArray(seedRect) || seedRect.length < 2) return 8;
  const [[x0, y0], [x1, y1]] = seedRect;
  return Math.max(4, Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0)) / 2);
}

/** The count markers (sheet px) a sweep's matches are checked against: those of the condition the sweep keeps into
 * (`condId`; none for a condition Keep will make). The same condition at one spot is a double count (the bid gate's
 * overlap_guard); another condition there is another item: a door, its frame and its hardware set are counted at the
 * same opening. Checked against every condition, a frame sweep left out every frame whose door was counted. */
export function countedPoints(shapes, key, dims, condId) {
  if (!condId || !dims?.w) return [];
  return (shapes || []).filter((x) => x.sheet_id === key && x.measure_role === "count" && x.condition_id === condId)
    .flatMap((x) => (x.verts_norm || []).map((v) => [v[0] * dims.w, v[1] * dims.h]));
}

export function markCounted(s, points, radius) {
  const near = (at) => Array.isArray(at) && (points || []).some((p) => Math.hypot(p[0] - at[0], p[1] - at[1]) <= radius);
  const counted = {
    seed: !!s.seed?.center && near(s.seed.center),
    matches: s.matches.map((m, i) => (near(m.at) ? i : -1)).filter((i) => i >= 0),
    withheld: s.withheld.map((q, i) => (near(q.at) ? i : -1)).filter((i) => i >= 0),
  };
  return { ...s, counted, recount: false };
}

/** The rows whose `at` (sheet px) sits on no existing count point: the
 * cross-sheet Keep's filter, sheet by sheet. */
export function notYetCounted(rows, points, radius) {
  return rows.filter((m) => !(points || []).some((p) => Math.hypot(p[0] - m.at[0], p[1] - m.at[1]) <= radius));
}

/** How many of what Keep would write are already counted (0 with recount on). */
export function alreadyCounted(s) {
  const c = s.counted;
  if (!c) return 0;
  const off = new Set(s.excludedTags || []);
  const gone = new Set(s.removedMatches || []);
  return (c.seed && s.seedCounted ? 1 : 0)
    + c.matches.filter((i) => !off.has(matchTag(s, i)) && !gone.has(i)).length
    + c.withheld.filter((i) => (s.accepted || []).includes(i)).length;
}

/** Exactly what Keep writes: the seed (when counted), every match whose label
 * is not excluded and that the estimator did not leave out one by one
 * (removedMatches — a click on its tile, audit #61), every accepted question. */
export function commitRows(s) {
  const off = new Set(s.excludedTags || []);
  const gone = new Set(s.removedMatches || []);
  const skip = s.counted && !s.recount ? s.counted : { seed: false, matches: [], withheld: [] };
  const twiceM = new Set(skip.matches), twiceQ = new Set(skip.withheld);
  const matches = s.matches.filter((_, i) => !off.has(matchTag(s, i)) && !gone.has(i) && !twiceM.has(i));
  const accepted = (s.accepted || []).filter((i) => !twiceQ.has(i)).map((i) => s.withheld[i]).filter(Boolean);
  const out = s.matches.filter((_, i) => off.has(matchTag(s, i)) || gone.has(i)).length;
  return { seed: !!s.seedCounted && !skip.seed, matches, accepted, excluded: out };
}

export function commitCount(s) {
  const r = commitRows(s);
  return (r.seed ? 1 : 0) + r.matches.length + r.accepted.length;
}

/** The next OPEN question from `from` in direction dir (±1), wrapping; `from`
 * itself when no other question is open. */
export function nextOpen(s, from, dir = 1) {
  const n = s.withheld.length;
  for (let k = 1; k <= n; k++) {
    const j = (((from + dir * k) % n) + n) % n;
    if (questionState(s, j) === "open") return j;
  }
  return from;
}

/** Answer the current question and move to the next open one. */
export function answerQuestion(s, verdict) {
  const i = s.qIndex ?? 0;
  if (!s.withheld[i] || questionState(s, i) !== "open") return s;
  const next = {
    ...s,
    accepted: verdict === "accepted" ? [...(s.accepted || []), i] : (s.accepted || []),
    dismissed: verdict === "dismissed" ? [...(s.dismissed || []), i] : (s.dismissed || []),
  };
  return { ...next, qIndex: nextOpen(next, i, 1) };
}

/** Click on a question's ring: yes ↔ open (a dismissed one comes back as yes). */
export function toggleQuestion(s, i) {
  const acc = s.accepted || [], dis = (s.dismissed || []).filter((k) => k !== i);
  return { ...s, qIndex: i, accepted: acc.includes(i) ? acc.filter((k) => k !== i) : [...acc, i], dismissed: dis };
}

/** Leave one match out of the count, or count it again. */
export function toggleMatch(s, i) {
  const gone = s.removedMatches || [];
  return { ...s, removedMatches: gone.includes(i) ? gone.filter((k) => k !== i) : [...gone, i] };
}

export function toggleTag(s, tag) {
  const ex = s.excludedTags || [];
  return { ...s, excludedTags: ex.includes(tag) ? ex.filter((t) => t !== tag) : [...ex, tag] };
}

/** Whether a held question is low-confidence (weak/partial score, distorted bounds, density overlap, or heavy extra
 * linework) rather than a clean close match. */
export function isLowConfidenceQuestion(q) {
  if (!q) return true;
  if (q.hold === "bounds" || q.hold === "density") return true;
  if (Number(q.extra) > 0.35) return true;
  const s = Number(q.score);
  return Number.isFinite(s) && s < 0.85;
}

/** Dismiss every currently open question in one click (preserving any already accepted). */
export function dismissAllOpen(s) {
  const acc = new Set(s.accepted || []);
  const dis = new Set(s.dismissed || []);
  let changed = false;
  for (let i = 0; i < s.withheld.length; i++) {
    if (!acc.has(i) && !dis.has(i)) { dis.add(i); changed = true; }
  }
  return changed ? { ...s, dismissed: [...dis].sort((a, b) => a - b) } : s;
}

/** Dismiss only the currently open low-confidence questions in one click, leaving close matches open to inspect. */
export function dismissLowConfidenceOpen(s) {
  const acc = new Set(s.accepted || []);
  const dis = new Set(s.dismissed || []);
  let changed = false;
  for (let i = 0; i < s.withheld.length; i++) {
    if (!acc.has(i) && !dis.has(i) && isLowConfidenceQuestion(s.withheld[i])) { dis.add(i); changed = true; }
  }
  if (!changed) return s;
  const next = { ...s, dismissed: [...dis].sort((a, b) => a - b) };
  const cur = s.qIndex ?? 0;
  return questionState(next, cur) === "open" ? next : { ...next, qIndex: nextOpen(next, cur, 1) };
}

/** Exclude every drawn-tag group except `keepTag` in one click. */
export function onlyTag(s, keepTag) {
  const tags = tagGroups(s).map((g) => g.tag).filter((t) => t !== keepTag);
  return { ...s, excludedTags: tags };
}

/** Plain-English disclosure lines for auto-filtered mismatches and suppressed low-confidence noise. */
export function sweepFilterSummary(s) {
  const lines = [];
  const fl = s?.filteredLettering;
  if (fl && fl.count > 0) {
    const top = Object.entries(fl.labels || {})
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 5)
      .map(([k]) => k);
    const sample = top.length ? ` (${top.join(", ")}${Object.keys(fl.labels || {}).length > top.length ? "…" : ""})` : "";
    lines.push(tx("Skipped {{n}} same-shape {{noun}} with other labels{{sample}}", {
      n: fl.count,
      noun: fl.count === 1 ? tx("tag") : tx("tags"),
      sample,
    }));
  }
  if (s?.filteredInterior > 0) {
    lines.push(tx("Skipped {{n}} same-outline {{noun}} with different interior markings", {
      n: s.filteredInterior,
      noun: s.filteredInterior === 1 ? tx("symbol") : tx("symbols"),
    }));
  }
  const hiddenNoise = (s?.suppressedLowConfidence || 0) + (s?.fillPattern || 0) + (s?.offPenPattern || 0);
  if (hiddenNoise > 0) {
    lines.push(tx("Hid {{n}} low-confidence or background look-alikes", { n: hiddenNoise }));
  }
  return lines;
}

/** A canvas-worker answer (canvasSweep.ts) in this app's review shape. The
 * aligned `labels` array is kept so every reader of [seed, ...matches,
 * ...withheld] labels keeps working. */
export function fromWorker(out) {
  const withheld = out.questions.map(({ state: _state, ...q }) => q);
  return {
    seed: {
      center: out.seed.center,
      segments: out.seed.segments,
      length_px: out.seed.length_px,
      ...(out.seed.word ? { word: out.seed.word } : {}),
      ...(out.seed.cropped ? { cropped: out.seed.cropped } : {}),
    },
    matches: out.matches,
    withheld,
    candidates: { considered: out.considered ?? 0, dropped: out.dropped ?? 0 },
    complete: out.complete !== false,
    ...(out.filtered_lettering ? { filteredLettering: out.filtered_lettering } : {}),
    ...(out.filtered_interior ? { filteredInterior: out.filtered_interior } : {}),
    ...(out.off_pen_pattern ? { offPenPattern: out.off_pen_pattern } : {}),
    ...(out.fill_pattern ? { fillPattern: out.fill_pattern } : {}),
    ...(out.suppressed_low_confidence ? { suppressedLowConfidence: out.suppressed_low_confidence } : {}),
    ...(out.transformCompetition ? { transformCompetition: out.transformCompetition } : {}),
    labels: [out.seed.label || null, ...out.matches.map((m) => m.label || null), ...withheld.map((q) => q.label || null)],
  };
}

// ── plain words for the review (audit #61) ──────────────────────────────────
// The engine writes a precise, quantified reason for every held match ("matched
// 71% of the seed's linework (commit bar 92%) — missing the 31 px vertical…").
// That is the right record for the trace and the agent; the estimator gets the
// same verdict in plain words, and never a raw percentage (bands are never scores,
// lib/reviewState.js).
const PLAIN = [
  // the same outline with other lettering inside (canvasSweep.ts reviewPlacements, hold "lettering"), and its
  // siblings held for size, fill and pen: each one says plainly how it differs from the one boxed
  [/same outline numbered "/i, "Same shape, but numbered differently — probably another keynote or device"],
  [/same outline lettered "/i, "Same shape, but lettered differently — probably another device"],
  [/without the seed's (number|lettering)/i, "Same shape, but without the number or letters the one you boxed has"],
  [/drawn at [\d.]+x the seed's size/i, "Same shape at a different size — usually a different symbol"],
  [/fill or shading the seed/i, "Same outline, filled or shaded differently — maybe an emergency, existing or other variant"],
  [/different line weight/i, "Same outline with a different line weight. Check whether this is a separate system."],
  [/drawn in a different pen/i, "Drawn lighter or darker than the one you boxed — maybe existing, demolition or another system"],
  [/centred on text-layer lettering/i, "It sits on text, not on a symbol"],
  [/larger reference shape/i, "A bigger symbol also matches here — it is probably that one"],
  [/already claims this same occurrence/i, "Another match already claims this tag — probably the same one read twice"],
  [/carries no "[^"]*" tag/i, "No tag next to it — an unlabeled one, or a symbol other devices share"],
  [/within one symbol's own footprint/i, "Too close to another match to be a separate one"],
  [/without the seed's (?:number|lettering)/i, "Same outline, but missing the number or lettering inside the one you boxed"],
  [/slightly different interior detail/i, "Same outline, but the markings inside look slightly different"],
  [/different pen/i, "Same shape drawn lighter or darker (existing, demolition, or another layer)"],
  [/dark fill or shading/i, "Same outline, but with shading the one you boxed doesn't have"],
  [/without the fill or shading/i, "Same outline, without the shading the one you boxed has"],
  [/drawn at [0-9.]+x/i, "Same shape drawn at a different size"],
  [/stretch|shear/i, "It matches only when stretched or skewed — maybe a different device drawn alike"],
  [/extra linework/i, "It has extra lines the one you boxed doesn't — maybe a different type"],
  [/widen|loose|RMS/i, "The lines only roughly follow the one you boxed"],
  [/of the seed/i, "Only part of it matches the one you boxed — a variant, or other lines cross it"],
];
export function plainSweepReason(reason) {
  const r = String(reason || "");
  let out = "It doesn't match the one you boxed closely enough to count without a look";
  for (const [re, words] of PLAIN) if (re.test(r)) { out = words; break; }
  return /tag is drawn beside it/i.test(r) ? tx("{{out}}; its tag is drawn beside it", { out }) : out;
}

// The engine's refusals are exact ("No vector segments sit fully inside the seed rect…") — the record for the agent.
// On the canvas the estimator gets what to do next, in plain words.
const REFUSALS = [
  [/No vector segments sit fully inside/i, "Nothing drawn sits wholly inside your box — box one whole symbol, a little larger than it."],
  [/holds \d+ segments — that is a region/i, "That box holds an area, not one symbol — box a single symbol."],
  [/no closed body|too generic|too little geometry/i, "That shape is too simple to tell apart from other lines — box the whole symbol, body and all."],
  [/size ratio|different scale|target sheet/i, "That sheet is drawn at a different scale — box an example on that sheet itself."],
  [/No committed scale/i, "Set this sheet's scale first."],
];
export function plainSweepRefusal(text) {
  const t = String(text || "");
  for (const [re, words] of REFUSALS) if (re.test(t)) return words;
  return t.replace(/the seed rect/gi, "your box").replace(/\bseed\b/gi, "boxed symbol").replace(/vector segments?/gi, "drawn lines");
}

/** How close a held match is, in words. */
export function matchWord(score) {
  const s = Number(score);
  if (!Number.isFinite(s)) return tx("Possible match");
  return s >= 0.85 ? tx("Close match") : s >= 0.6 ? tx("Partial match") : tx("Weak match");
}

/** "7 found: 5 sure, 2 to check" — the one count the review shows. `sure` is what
 *  Keep writes without a question (the boxed one when counted, every match not left
 *  out); `open` the questions still unanswered. */
export function sweepTally(s) {
  const r = commitRows(s);
  const twice = s.recount ? 0 : alreadyCounted(s);
  const sure = (r.seed ? 1 : 0) + r.matches.length;
  const open = s.withheld.filter((_, i) => questionState(s, i) === "open").length;
  const found = (s.seedCounted ? 1 : 0) + s.matches.length + s.withheld.length;
  const out = r.excluded;
  const parts = [`${sure} sure`, `${open} to check`];
  if (r.accepted.length) parts.push(`${r.accepted.length} you added`);
  if (out) parts.push(`${out} left out`);
  if (twice) parts.push(`${twice} already counted`);
  const counted = s.counted ? alreadyCounted({ ...s, recount: false }) : 0;
  return { found, sure, open, added: r.accepted.length, out, counted, text: tx("{{found}} found: {{parts2}}", { found, parts2: parts.join(", ") }) };
}

export function reopenQuestion(s, i) {
  return { ...s, qIndex: i, accepted: (s.accepted || []).filter(j=>j!==i), dismissed: (s.dismissed || []).filter(j=>j!==i) };
}
