// Mark identity for the count takeoff (#count_marks, sweep_schedule_row).
// Pure — spans in, hits out — so the canvas and the MCP server cannot
// disagree about which drawn tag is which scheduled mark.
//
// Three failure modes this module kills, all measured on real HVAC sets
// before the rule was written:
//
//   1. SHORT-MARK OVERCOUNT. "P1" is a string prefix of "P10" and "P1A".
//      A matcher that starts-with, contains, or unanchored-regexes the
//      want into the have silently bills those longer marks as the short
//      one. Identity here is exact on the canonical key — a longer string
//      that merely starts with the want never answers.
//
//   2. TWIN-ALIAS DOUBLE-COUNT. Drafting writes "P-1" and "P1" (and "P 1")
//      for the same mark; CAD text extraction often emits both spellings
//      a few pixels apart on one device. Hyphen/space are not identity,
//      and two alias hits inside one text-height cluster are one instance.
//
//   3. SHARED BARE MARKS. A letter-only tag ("ET") that several qualified
//      siblings (ET-1, ET-2) could claim is genuinely ambiguous. Auto-
//      resolving it to the first sibling is how two real, separate devices
//      that share a bare mark get billed as one. The span answers for
//      nobody; the caller withholds or refuses. A UNIQUE bare prefix of a
//      single qualified mark may resolve — there is no second candidate.
//
//   4. COMPOUND RUN vs SHEET NUMBER. A plan label "R1 /C-11" is one
//      instance of R1 (the key, then '/' or whitespace, then more text in
//      the same run). A dotted numeric suffix is a sheet number ("S3.1",
//      "P1.01"), not that key. Any other non-alnum remainder is not a
//      compound hit — the separator is '/' or whitespace, nothing else.
//
// No corpus names, no tag literals, no sheet numbers. The rule is the
// shape of the identity, not a list of jobs it was measured on.

export interface MarkBox {
  str: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface MarkOcc {
  cx: number;
  cy: number;
  h: number;
  bbox: [number, number, number, number];
  text: string;
}

/** Cluster radius, in units of the hit's own text height. Alias twins of
 * one device sit well inside one lettering; abutting real instances of the
 * same mark sit farther (a second unit a few feet over). 2.2× is the same
 * constant label corroboration measured on true vs impostor pairs. */
export const MARK_CLUSTER_K = 2.2;

/** markKey's answers by the text asked: a sweep asks it of every text span on
 * every plan sheet for each mark it looks for, so the same strings come back
 * thousands of times. Bounded, emptied whole when full. */
const markKeys = new Map<string, string>();
const MARK_KEYS_KEPT = 200_000;

/** Canonical mark identity: case, whitespace, and hyphens are drafting
 * variation, not identity. "P-1", "P1", "P 1" collapse to "P1". Digits
 * stay, so "P1" and "P10" stay distinct. */
export function markKey(s: string): string {
  const raw = s || "";
  let key = markKeys.get(raw);
  if (key === undefined) {
    key = raw.trim().toUpperCase().replace(/[\s-]+/g, "");
    if (markKeys.size >= MARK_KEYS_KEPT) markKeys.clear();
    markKeys.set(raw, key);
  }
  return key;
}

export function marksEqual(a: string, b: string): boolean {
  const k = markKey(a);
  return k.length > 0 && k === markKey(b);
}

/** A letter-only key — the family name with no instance number. "ET",
 * "P", "US". Qualified marks carry a digit ("ET1", "P1", "US2"). */
const isBare = (k: string): boolean => /^[A-Z]+$/.test(k);

/** Collapse hyphen/space twins, first spelling wins (the schedule's own
 * writing). Empty tokens drop. */
export function dedupeMarks(marks: readonly string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const m of marks) {
    const k = markKey(m);
    if (!k || seen.has(k)) continue;
    seen.add(k);
    out.push((m || "").trim().toUpperCase().replace(/\s+/g, ""));
  }
  return out;
}

/** A compound instance: the scheduled key, then '/' or whitespace, then
 * more text in the SAME run ("R1 /C-11", "R1/C-11", "R1 C-11").
 *
 * A dotted numeric suffix is a sheet number ("S3.1", "P1.01"), not the
 * key. Any other non-alnum remainder is not a compound hit — "P10" and
 * "P1A" stay short-mark overcounts, "S3:1" is punctuation, not a join.
 * Exact equality is not a compound (the exact-alias path handles it). */
export function compoundTagOcc(have: string, want: string): boolean {
  const raw = (have || "").trim().toUpperCase();
  const w = markKey(want);
  if (!w || !raw) return false;
  let i = 0, k = 0;
  while (i < raw.length && k < w.length) {
    const ch = raw[i];
    if (ch === "-" || /\s/.test(ch)) { i++; continue; }
    if (ch !== w[k]) return false;
    i++; k++;
  }
  if (k < w.length) return false;
  while (i < raw.length && raw[i] === "-") i++;
  if (i >= raw.length) return false;
  const rest = raw.slice(i);
  if (/^\.\d/.test(rest)) return false;
  if (!/^[\/\s]/.test(rest)) return false;
  const more = rest.replace(/^[\/\s]+/, "");
  if (/^\.\d/.test(more)) return false;
  return /[A-Z0-9]/.test(more);
}

/** Does the drawn text `have` uniquely answer for scheduled mark `want`,
 * given the rest of the mark vocabulary?
 *
 * Exact alias (hyphen/space-insensitive) always answers — unless `have`
 * is a BARE family name and the vocab carries qualified siblings of it
 * (shared bare mark: never auto-resolve). A compound run of the key
 * ("R1 /C-11") answers. A longer string that merely starts with `want`
 * never answers (short-mark overcount). A bare prefix of `want` answers
 * only when no other vocab mark shares that prefix. */
export function spanAnswersFor(have: string, want: string, vocab: readonly string[]): boolean {
  const h = markKey(have);
  const w = markKey(want);
  if (!h || !w) return false;

  if (h === w) {
    if (isBare(h) && vocab.some((v) => {
      const k = markKey(v);
      return k !== h && k.startsWith(h);
    })) return false;
    return true;
  }

  if (compoundTagOcc(have, want)) return true;

  // short-mark overcount: "P10" / "P1A" must not answer for "P1"
  if (h.startsWith(w)) return false;

  // bare prefix of want: "ET" → "ET1" only when that extension is unique
  if (w.startsWith(h) && isBare(h)) {
    const conflict = vocab.some((v) => {
      const k = markKey(v);
      return k !== w && (k === h || k.startsWith(h));
    });
    return !conflict;
  }
  return false;
}

/** A duct or neck size an air device's label can lead with: one side, inches
 * marked or not (12", 24), then a second side (12" X 10", 24x24) or a round
 * mark (15"ø, 10"Ø, 8" DIA.). */
const LABEL_SIZE = String.raw`\d{1,3}(?:\s*(?:"|''|”|″|IN\.?))?`;
const SIZE_LED_LABEL = new RegExp(
  String.raw`^\s*(?:${LABEL_SIZE}\s*[Xx×]\s*${LABEL_SIZE}|${LABEL_SIZE}\s*(?:Ø|ø|⌀|φ|DIA\.?))\s+(\S.*?)\s*$`,
);

/** What an air device's label letters after its size (#363): RG for
 * 12" X 10" RG, CD-3 for 15"ø CD-3; null for text that does not lead with a
 * size. A schedule of air devices names its types, and plans letter each
 * device with its type, often after its size; the size is not the mark. Only a
 * caller reading an air device schedule's marks asks it: a size before other
 * text is mostly a duct's (24x12 SA), which names no mark. */
export function sizeLedRemainder(have: string): string | null {
  const m = SIZE_LED_LABEL.exec(have || "");
  return m ? m[1] : null;
}

/** Is the drawn text `have` a bare prefix of scheduled mark `want` — letters
 * only, shorter than the mark, the mark beginning with them ("E" or "EF" for
 * EF-1)? It is the one kind of span spanAnswersFor lets answer for a mark
 * other than the mark itself (or its compound run), and only while no other
 * vocab mark shares it; a caller whose vocab is not every mark the drawings
 * could carry, or that needs the mark itself, can hold such a span to more. */
export function isBarePrefix(have: string, want: string): boolean {
  const h = markKey(have);
  const w = markKey(want);
  return h.length > 0 && h !== w && isBare(h) && w.startsWith(h);
}

/** The letters a mark's family is written with, up to its first digit or
 * separator: "ET" for ET-1, "AHU" for AHU-A, "WHSE" for WHSE-AHU-1, none for
 * 1-VAV-1. A drafter's shorthand for the one unit of a family is these
 * letters whole ("ET" for the only ET-1); a part of them ("E" for EF-1, "DO"
 * for DOAS-1) is no mark's shorthand. */
export function markLetters(want: string): string {
  return /^[A-Z]+/.exec((want || "").trim().toUpperCase())?.[0] ?? "";
}

/** Words a spelled-out name carries that its abbreviation's letters skip
 * ("CFM" for CUBIC FEET PER MINUTE). */
const ABBREVIATION_CONNECTORS = new Set(["OF", "AND", "&", "PER", "THE", "FOR", "TO", "WITH"]);

/** Is the span an abbreviations list's entry rather than a tag: its text a
 * family's bare letters, two or more, and the words lettered next after it
 * on its line, a column's gap away at most (8 text heights), spelling them
 * out ("VFD  VARIABLE FREQUENCY DRIVE", "WH = WALL HYDRANT")? A drafter's
 * shorthand for the one unit of a family is lettered at the unit, never
 * followed by what its letters stand for. The spelled-out name is read
 * across the spans that continue it at word spacing (1.5 text heights). */
export function isAbbreviationEntry(span: MarkBox, spans: readonly MarkBox[]): boolean {
  const letters = markKey(span.str);
  if (letters.length < 2 || !/^[A-Z]+$/.test(letters)) return false;
  const h = Math.max(span.y1 - span.y0, 1);
  const cy = (span.y0 + span.y1) / 2;
  const after = spans
    .filter((o) => o !== span && Math.abs((o.y0 + o.y1) / 2 - cy) < 0.5 * h && o.x0 >= span.x1 - 1)
    .sort((a, b) => a.x0 - b.x0);
  const words: string[] = [];
  let end = span.x1;
  for (const o of after) {
    if (o.x0 - end > (words.length ? 1.5 : 8) * h) break;
    words.push(...o.str.toUpperCase().split(/[^A-Z0-9&]+/).filter(Boolean));
    end = Math.max(end, o.x1);
  }
  const initials = (ws: string[]) => ws.map((w) => w[0]).join("");
  return initials(words).startsWith(letters)
    || initials(words.filter((w) => !ABBREVIATION_CONNECTORS.has(w))).startsWith(letters);
}

/** Every drawn occurrence of `want` on the sheet, after alias clustering.
 * Twin spellings of the same mark sitting on one device collapse to one
 * hit (the longer original text wins). Far-apart alias spellings stay
 * two instances — two devices, two counts. */
export function pickMarkHits(
  spans: readonly MarkBox[],
  want: string,
  vocab: readonly string[],
): MarkOcc[] {
  const raw: MarkOcc[] = [];
  for (const sp of spans) {
    if (!spanAnswersFor(sp.str, want, vocab)) continue;
    const cx = (sp.x0 + sp.x1) / 2;
    const cy = (sp.y0 + sp.y1) / 2;
    const h = Math.max(sp.y1 - sp.y0, 6);
    raw.push({
      cx, cy, h,
      bbox: [sp.x0, sp.y0, sp.x1, sp.y1],
      text: (sp.str || "").trim(),
    });
  }
  raw.sort((a, b) => a.cy - b.cy || a.cx - b.cx);

  const kept: MarkOcc[] = [];
  const used = new Set<number>();
  for (let i = 0; i < raw.length; i++) {
    if (used.has(i)) continue;
    let best = raw[i];
    const ri = MARK_CLUSTER_K * best.h;
    for (let j = i + 1; j < raw.length; j++) {
      if (used.has(j)) continue;
      const d = Math.hypot(raw[j].cx - best.cx, raw[j].cy - best.cy);
      const rj = MARK_CLUSTER_K * raw[j].h;
      if (d > Math.max(ri, rj)) continue;
      used.add(j);
      // prefer the longer original spelling ("P-1" over "P1") — more of
      // the drawn identity, same canonical key
      if (raw[j].text.replace(/\s/g, "").length > best.text.replace(/\s/g, "").length) {
        best = raw[j];
      }
    }
    kept.push(best);
  }
  return kept;
}
