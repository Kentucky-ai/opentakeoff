// Adapted from Kentucky AI research @ e019c60, opentakeoff/web/src/lib/assemblies/scheduleNotes.ts.
// Apache-2.0, Copyright Kentucky AI and contributors. Premium retains source boxes for every note.
// ASSEMBLIES goal, WP2 — the numbered notes a schedule prints with its grid
// ("NOTES: 1. PROVIDE VFD FOR EACH FAN. 2. …"), and the attribute values
// they state for the rows that cite them.
//
// SHOULD THIS BE ON THE SHARED PATH? Yes. Both surfaces hold the sheet's
// text spans (mcp/src/pdf.ts textSpans; the browser's pdf.js text layer) —
// the same spans the sheet graph is built from, in the same image-px space
// as a table's region — and what a schedule's notes say about a unit (a VFD,
// a BACnet interface, the glycol in its loop) is schedule truth.
//
// Where the notes are: a "NOTES:" label just past the table's last row, in
// the table's own reading frame (a sheet drawn at a quarter turn runs its
// text down the page, so "below" is a different device direction), then the
// lines that follow it without a gap, split at their note numbers. Nothing
// is read from a note except a small set of formulaic statements; anything
// else stays in the note.

export interface NoteSpan { str: string; x0: number; y0: number; x1: number; y1: number; rot?: number }
export type Box = [number, number, number, number];
export interface ScheduleNote { id: string; text: string; bbox: Box; text_original: string }

/** Device box → reading-frame box [u0, v0, u1, v1] for text at `rot`
 * (degrees clockwise in device space, y down): u runs along the text, v down
 * the page as the text reads. */
export function frameBox([x0, y0, x1, y1]: Box, rot: number): Box {
  switch (((rot % 360) + 360) % 360) {
    case 90: return [y0, -x1, y1, -x0];
    case 180: return [-x1, -y1, -x0, -y0];
    case 270: return [-y1, x0, -y0, x1];
    default: return [x0, y0, x1, y1];
  }
}

/** A notes label: NOTES, GENERAL / SCHEDULE / KEYED NOTES, REMARKS:, or one
 * that names its table and ends in a colon ("NOTES FOR AIR HANDLING UNIT:"). */
const LABEL_HEAD = String.raw`(?:(?:(?:GENERAL|SCHEDULE|KEYED)\s+)?NOTES?(?:\s+FOR\s+[A-Z0-9][^:]*:)?\s*:?|REMARKS\s*:)`;
const NOTES_LABEL = new RegExp(`^${LABEL_HEAD}$`, "i");
const LABEL_PREFIX = new RegExp(`^\\s*${LABEL_HEAD}\\s*`, "i");
/** The heading of a legend printed under the notes that is not notes: the
 * numbered accessories a row's ACCESSORIES column cites ("ACCESSORIES:",
 * "1) BACKDRAFT DAMPER 2) THERMOSTAT …"). */
const ACCESSORY_LIST = /^(?:[A-Z]+\s+)?ACCESSOR(?:Y|IES)(?:\s+LEGEND)?\s*:?$/i;
const NOTE_NUMBER = /^\s*(?:\(?\s*(\d{1,3}|[A-Z])\s*[.)]|NOTE\s+(\d{1,3}|[A-Z])\s*[:.-]|([*†‡]+))(?:\s+|$)/i;
/** The heading of a list printed beside the notes that is not notes
 * (alternate makes): a line of its own that ends in the word. A note's own
 * text that names makers ("1. APPROVED ALTERNATE MANUFACTURERS: B&G, …")
 * follows its number on the line, so it is no heading. */
const OTHER_LIST = /\bMANUFACTURERS?\s*:?\s*$/i;

interface Framed { box: Box; str: string }

/** The numbered notes printed with a table (`region`, the sheet graph's
 * table region, same space as the spans; `spans` may be the whole page's).
 * The region often contains the notes block itself. The block starts at a
 * NOTES label below the table's header band — at its left edge, or else a
 * "NOTES:" within its width — and runs until a gap; its notes may be set in
 * several columns, and neither a list of alternate manufacturers beside them
 * nor a legend to their left is part of it. `others` are the regions of the
 * sheet's other tables: their text is never these notes (one under the notes
 * ends them; one beside them ends the block's width). Empty when the table
 * prints none. */
export function scheduleNotes(spans: readonly NoteSpan[], region: Box, others: readonly Box[] = [], headers: readonly Box[] = []): ScheduleNote[] {
  // The table's reading rotation: the one most of its own text runs at.
  const inside = spans.filter((s) => s.x0 >= region[0] - 1 && s.x1 <= region[2] + 1 && s.y0 >= region[1] - 1 && s.y1 <= region[3] + 1);
  const count = new Map<number, number>();
  for (const s of inside) count.set(s.rot ?? 0, (count.get(s.rot ?? 0) ?? 0) + 1);
  const rot = [...count.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? 0;
  const framed: Framed[] = spans.filter((s) => (s.rot ?? 0) === rot).map((s) => ({ box: frameBox([s.x0, s.y0, s.x1, s.y1], rot), str: s.str.trim() })).filter((s) => s.str);
  const [ru0, rv0, ru1, rv1] = frameBox(region, rot);
  const heights = framed.filter((s) => s.box[0] >= ru0 && s.box[2] <= ru1 && s.box[1] >= rv0 && s.box[3] <= rv1).map((s) => s.box[3] - s.box[1]).sort((a, b) => a - b);
  const lineH = heights.length ? heights[Math.floor(heights.length / 2)] : 8;
  const width = ru1 - ru0;
  const height = rv1 - rv0;
  // The other tables, in the reading frame. A region that nests in or
  // repeats this table's is no other table.
  const area = (b: Box) => Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]);
  const siblings = others.map((b) => frameBox(b, rot)).filter((b) =>
    area([Math.max(b[0], ru0), Math.max(b[1], rv0), Math.min(b[2], ru1), Math.min(b[3], rv1)]) <= 0.25 * Math.min(area(b), width * height));
  /** The other table a span is printed in: its start and its middle line. */
  const siblingOf = (s: Framed): Box | null => {
    const v = (s.box[1] + s.box[3]) / 2;
    return siblings.find((b) => s.box[0] >= b[0] - 0.5 * lineH && s.box[0] <= b[2] && v >= b[1] && v <= b[3]) ?? null;
  };

  // The label: a NOTES word below the table's header band (a NOTES column
  // header sits in that band) and no further than a few lines past its last
  // row. One at the table's left edge is the label; failing that, one within
  // the table's width that ends in a colon (the left edge may hold a legend).
  const labels = framed.filter((s) => {
    const first = s.str.split(/\s+(?=\d{1,2}[.)]|\(\d{1,2}\))/)[0];
    return NOTES_LABEL.test(first) && s.box[0] >= ru0 - 3 * lineH && s.box[0] <= ru1 - 0.1 * width
      && s.box[1] >= rv0 + Math.min(0.2 * height, 6 * lineH) && s.box[1] <= rv1 + 6 * lineH;
  }).sort((a, b) => a.box[1] - b.box[1]);
  let label = labels.find((s) => s.box[0] <= ru0 + 0.2 * width)
    ?? labels.find((s) => /:/.test(s.str.split(/\s+(?=\d{1,2}[.)]|\(\d{1,2}\))/)[0]));
  // No label: a numbered list printed inside the table at its left edge ("1.
  // AHU TO HAVE …", "2. MOUNT AHU …" between the title and the header band;
  // "(1) PROVIDE WITH …" under its rows) is the table's notes. Its first two
  // notes are prose on consecutive lines at one indent; the list reads as if
  // a label sat just above note 1, and a wider gap than a wrapped line's ends
  // it (the header band or the rows).
  let unlabeled = false;
  if (!label) {
    const numbered = (s: Framed, id: string) => new RegExp(`^\\s*(?:\\(\\s*${id}\\s*\\)|${id}\\s*[.)])\\s+\\S+(?:\\s+\\S+){2,}`).test(s.str);
    const first = framed
      .filter((one) => numbered(one, "1") && one.box[0] >= ru0 - 3 * lineH && one.box[0] <= ru0 + 0.2 * width
        && one.box[1] >= rv0 && one.box[3] <= rv1 + 6 * lineH
        && framed.some((two) => numbered(two, "2") && Math.abs(two.box[0] - one.box[0]) <= lineH
          && two.box[1] > one.box[1] && two.box[1] - one.box[3] <= 1.6 * lineH))
      .sort((a, b) => a.box[1] - b.box[1])[0];
    if (first) {
      label = { box: [first.box[0], first.box[1] - 1.2 * lineH, first.box[0] + lineH, first.box[1] - 0.2 * lineH], str: "NOTES:" };
      unlabeled = true;
    }
  }
  if (!label) return [];

  // One list: the block under a label, its notes, and the label of a second
  // list printed directly under it.
  const listAt = (label: Framed): { notes: ScheduleNote[]; next: Framed | null } => {
    // The block: everything from the label down, from the label's column to
    // the table's right edge, until a vertical gap; a list of makers beside the
    // notes ends the block's width where its heading starts.
    const followsNumber = (s: Framed) => NOTE_NUMBER.test(s.str) || framed.some((m) => m !== s && NOTE_NUMBER.test(m.str)
      && Math.abs((m.box[1] + m.box[3]) / 2 - (s.box[1] + s.box[3]) / 2) <= 0.5 * lineH && m.box[2] <= s.box[0] + 1 && s.box[0] - m.box[2] <= 4 * lineH);
    let stopU = ru1 + 3 * lineH;
    const candidates = framed
      .filter((s) => s !== label && s.box[1] >= label.box[1] - 0.5 * lineH && s.box[0] >= label.box[0] - 3 * lineH && s.box[0] < stopU)
      .sort((a, b) => a.box[1] - b.box[1]);
    let block: Framed[] = [];
    let next: Framed | null = null;
    const labelRest = label.str.replace(LABEL_PREFIX, "");
    if (labelRest) block.push({ box: [label.box[0] + 1, label.box[1], label.box[2], label.box[3]], str: labelRest });
    let bottom = label.box[3];
    // Some schedules print notes between their title and data header. Actual
    // final header cells bound that list; otherwise the final note swallows
    // every equipment row (observed on the released VA sterile schedule).
    const headerTop = Math.min(Infinity, ...headers.map((b) => frameBox(b, rot))
      .filter((b) => b[1] >= label.box[3] - 0.2 * lineH
        && b[0] >= ru0 - lineH && b[2] <= ru1 + lineH
        && b[1] >= rv0 && b[3] <= rv1 + lineH).map((b) => b[1]));
    // Another table's title ends the block when it sits over the notes; one
    // beside them (a table to their right) is only skipped.
    const overlapsBlock = (s: Framed) => {
      const all = [label, ...block];
      return s.box[0] < Math.max(...all.map((b) => b.box[2])) && s.box[2] > Math.min(...all.map((b) => b.box[0]));
    };
    for (const s of candidates) {
      if (s.box[1] >= headerTop - 0.2 * lineH) break;
      if (s.box[0] >= stopU) continue;
      // A gap ends the block; the label's own may sit a little apart from its
      // list's first line. An unlabeled list inside the table ends at any gap
      // wider than a wrapped line's.
      if (s.box[1] - bottom > (unlabeled ? 1.6 : block.length ? 2.5 : 4) * lineH) break;
      // Another table's text: that table under the notes ends them; one
      // beside them ends the block's width where it starts.
      const other = siblingOf(s);
      if (other) {
        if (overlapsBlock({ box: other, str: "" })) break;
        if (other[0] > label.box[0]) {
          stopU = Math.min(stopU, other[0] - lineH);
          block = block.filter((b) => b.box[0] < stopU);
        }
        continue;
      }
      // Another notes label ends the block when it sits over the notes; one
      // beside them (the next table's REMARKS: to their right) only ends the
      // block's width where it starts.
      if (NOTES_LABEL.test(s.str)) {
        // A second list printed under this one ("GENERAL NOTES: A. B." then
        // "NOTES: 1.") is read after it: it starts in this label's column and
        // names no other table. Another table's list (its REMARKS: under a
        // legend that runs beside that table) only ends the block's width.
        // One in this column that names another table ("NOTES FOR PUMPS:")
        // ends the block.
        if (overlapsBlock(s) && Math.abs(s.box[0] - label.box[0]) <= 3 * lineH) {
          if (!/\bFOR\b/i.test(s.str)) next = s;
          break;
        }
        // A NOTES column header ("MARK  SERVING  CFM … NOTES": no colon, on a
        // line of short header words that runs from the label's column) is
        // the header band of a table under the notes: it ends them, and its
        // line is no note text.
        const v = (s.box[1] + s.box[3]) / 2;
        const onLine = (o: Framed) => Math.abs((o.box[1] + o.box[3]) / 2 - v) <= 0.5 * lineH;
        const headerWords = framed.filter((o) => o !== s && onLine(o) && o.str.split(/\s+/).length <= 3 && !NOTE_NUMBER.test(o.str));
        if (!/:/.test(s.str) && headerWords.length >= 2 && Math.min(...headerWords.map((o) => o.box[0])) <= label.box[0] + 3 * lineH) {
          block = block.filter((b) => !onLine(b));
          break;
        }
        stopU = Math.min(stopU, s.box[0] - lineH);
        block = block.filter((b) => b.box[0] < stopU);
        continue;
      }
      // A legend under the notes (the accessories a row cites by number) ends
      // them; one beside them ends the block's width where it starts.
      if (ACCESSORY_LIST.test(s.str) && !followsNumber(s)) {
        if (overlapsBlock(s)) break;
        stopU = Math.min(stopU, s.box[0] - lineH);
        block = block.filter((b) => b.box[0] < stopU);
        continue;
      }
      if (/\bSCHEDULE\s*$/i.test(s.str)) {
        if (overlapsBlock(s)) break;
        continue;
      }
      if (OTHER_LIST.test(s.str) && !followsNumber(s) && s.box[0] > label.box[0]) {
        stopU = s.box[0] - lineH;
        block = block.filter((b) => b.box[0] < stopU);
        continue;
      }
      block.push(s);
      bottom = Math.max(bottom, s.box[3]);
    }

    // The list's numbers are set in one style, the first number's ("1.",
    // "(1)", "A."); a number in another style inside a note ("(2) VARIABLE
    // FREQUENCY DRIVES" under "2.1.3.") is the note's own sub-list, not a note.
    const styleOf = (str: string) => {
      const t = str.trim();
      return /^NOTE\s/i.test(t) ? "note" : /^\(/.test(t) ? "paren" : /^\d{1,2}\s*\)/.test(t) ? "num)" : /^\d/.test(t) ? "num." : /^[A-Z]\s*\)/i.test(t) ? "letter)" : "letter.";
    };
    const firstMarker = block.filter((s) => NOTE_NUMBER.test(s.str)).sort((a, b) => a.box[1] - b.box[1] || a.box[0] - b.box[0])[0];
    const style = firstMarker ? styleOf(firstMarker.str) : null;
    // Columns start where note numbers start; every span joins the column
    // whose start is the last one at or left of it.
    const isMarker = (s: Framed) => NOTE_NUMBER.test(s.str) && styleOf(s.str) === style;
    const starts: number[] = [];
    for (const s of block.filter(isMarker).sort((a, b) => a.box[0] - b.box[0])) {
      if (!starts.length || s.box[0] - starts[starts.length - 1] > 3 * lineH) starts.push(s.box[0]);
    }
    // An unlabeled list is one column: its first number's.
    if (unlabeled && firstMarker) starts.splice(0, starts.length, ...starts.filter((u) => Math.abs(u - firstMarker.box[0]) <= 3 * lineH).slice(0, 1));
    if (!starts.length) return { notes: [], next };
    // A span left of the first column (a legend beside the notes) is in none.
    const columnOf = (s: Framed) => {
      let c = -1;
      for (let i = 0; i < starts.length; i++) if (starts[i] <= s.box[0] + 1.5 * lineH) c = i;
      return c;
    };
    const columns: ScheduleNote[][] = starts.map(() => []);
    const byColumn = new Map<number, Framed[]>();
    for (const s of block) {
      const c = columnOf(s);
      if (c < 0) continue;
      if (!byColumn.has(c)) byColumn.set(c, []);
      byColumn.get(c)!.push(s);
    }
    const mid = (s: Framed) => (s.box[1] + s.box[3]) / 2;
    for (const [c, ss] of byColumn) {
      // Reading order within a column: line by line, left to right. A line's
      // text starts at the column's number or an indent (a sub-list's) and
      // runs without a wide gap; what sits past a gap on the same line (a
      // table beside the notes) is not note text.
      ss.sort((a, b) => mid(a) - mid(b));
      const lines: Framed[][] = [];
      for (const s of ss) {
        const line = lines[lines.length - 1];
        if (line && mid(s) - mid(line[0]) <= 0.5 * lineH) line.push(s);
        else lines.push([s]);
      }
      const read: Framed[] = [];
      for (const line of lines) {
        line.sort((a, b) => a.box[0] - b.box[0]);
        // An unlabeled list is prose at its left edge: a line that starts
        // away from it, or that is set in cells (a table's title, header or
        // row beside or below the notes), ends it. One above note 1 (the
        // table's last row, printed a line over the notes) is no part of it.
        if (unlabeled) {
          const startsAway = line[0].box[0] > starts[c] + 3 * lineH || line[0].box[0] < starts[c] - lineH;
          const cells = line.some((s, i) => i > 0 && s.box[0] - line[i - 1].box[2] > 2.5 * lineH);
          if (startsAway || cells) {
            if (!read.some(isMarker)) continue;
            break;
          }
        }
        let edge = starts[c] + 12 * lineH;
        for (const s of line) {
          if (s.box[0] > edge) break;
          read.push(s);
          edge = s.box[2] + (unlabeled ? 2.5 : 4) * lineH;
        }
      }
      let expected = 1;
      for (const s of read) {
        const m = isMarker(s) ? s.str.match(NOTE_NUMBER) : null;
        // An unlabeled list counts up from 1: a number out of turn (another
        // list's) ends it.
        if (m && unlabeled) {
          if ((m[1] ?? m[2] ?? m[3]) !== String(expected)) break;
          expected++;
        }
        if (m) columns[c].push({ id: (m[1] ?? m[2] ?? m[3]).toUpperCase(), text: s.str.slice(m[0].length).trim(),
          bbox: frameBox(s.box, (360 - rot) % 360), text_original: s.str });
        else if (columns[c].length) {
          const last = columns[c][columns[c].length - 1];
          last.text = `${last.text} ${s.str}`.trim();
          last.text_original += `\n${s.str}`;
          const b = frameBox(s.box, (360 - rot) % 360);
          last.bbox = [Math.min(last.bbox[0], b[0]), Math.min(last.bbox[1], b[1]),
            Math.max(last.bbox[2], b[2]), Math.max(last.bbox[3], b[3])];
        }
      }
    }
    // Retain every literal note, including repeated IDs in another column.
    const notes: ScheduleNote[] = [];
    for (const col of columns) {
      for (const n of col) if (n.text) notes.push(n);
    }
    return { notes, next };
  };
  const notes: ScheduleNote[] = [];
  const visited = new Set<Framed>();
  while (label && !visited.has(label)) {
    visited.add(label);
    const list = listAt(label);
    notes.push(...list.notes);
    label = list.next ?? undefined;
  }
  return notes;
}
