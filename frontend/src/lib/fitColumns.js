// A fixed-layout grid's number columns sized for the language it prints in (final-walk QA 2026-12-15: Spanish cut
// "MANO DE O…", "DESPERDI…" and "0,42 U…", German "Lohnkosten hi…"). The widths in the CSS fit the English words; a
// column whose header word, value or placeholder is longer in another language grows by what it lacks, so no word is
// clipped. Headers may wrap between words (the tables' CSS); a single word, a value or a placeholder cannot, so those
// set the width. Columns only grow from their CSS width, never shrink below it; the item column keeps the rest and the
// grid scrolls sideways when it runs out (the grids' own design: the number columns give way first).

/** Pixels each column must grow: for each column, the most any of its cells overflows (0 when everything fits). */
export function columnGrowth(columnCount, cells) {
  const grow = new Array(columnCount).fill(0);
  for (const { column, overflow } of cells) {
    if (column >= 0 && column < columnCount && overflow > grow[column]) grow[column] = Math.ceil(overflow);
  }
  return grow;
}

let canvas = null;
function textWidth(text, font) {
  try {
    canvas ||= document.createElement("canvas");
    const ctx = canvas.getContext("2d");
    ctx.font = font;
    return ctx.measureText(text).width;
  } catch { return 0; }
}

/** How far a cell's content runs past its box: a header's longest word, an input's value or its placeholder. */
function cellOverflow(cell) {
  let most = 0;
  if (!cell.querySelector("input, textarea, button:not([data-fit-text]), select")) {   // a header's sort button is its words
    // the text's widest line against the cell's content box (scrollWidth misses text that runs into the padding)
    const cs = getComputedStyle(cell);
    const box = cell.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    try {
      const range = document.createRange();
      range.selectNodeContents(cell);
      const text = range.getBoundingClientRect().width;
      if (text > box) most = text - box;
    } catch { most = Math.max(0, cell.scrollWidth - cell.clientWidth); }
  }
  for (const input of cell.querySelectorAll("input, textarea")) {
    if (!input.offsetWidth || input.tagName === "TEXTAREA" || input.type === "checkbox") continue;
    const cs = getComputedStyle(input);
    const inner = input.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const shown = input.value || input.placeholder || "";
    let fs = cs;
    if (!input.value) { try { fs = getComputedStyle(input, "::placeholder"); } catch { /* the input's own font */ } }
    const font = `${fs.fontStyle || cs.fontStyle} ${fs.fontWeight || cs.fontWeight} ${fs.fontSize || cs.fontSize} ${fs.fontFamily || cs.fontFamily}`;
    const need = Math.max(input.scrollWidth - input.clientWidth, shown ? textWidth(shown, font) - inner : 0);
    if (need > most) most = need;
  }
  return most;
}

/** Grow `table`'s <col data-fit> widths until every header word, value and placeholder in them fits (see above); a
 *  column without data-fit (the item, whose long names end in an ellipsis by design) is left alone. Safe to call after
 *  each render: each call starts from the CSS widths. */
export function fitColumns(table) {
  if (!table || typeof getComputedStyle !== "function") return;
  const cols = [...table.querySelectorAll(":scope > colgroup > col")];
  if (!cols.length) return;
  for (const col of cols) if (col.dataset.fitBase === undefined) col.dataset.fitBase = col.style.width || "";
  for (const col of cols) col.style.width = col.dataset.fitBase;
  table.style.minWidth = "";
  const cssMin = parseFloat(getComputedStyle(table).minWidth) || 0;
  // the room the flexible column (the item) has at the CSS widths: growing the others never takes it away
  const head = table.tHead?.rows[0] || table.rows[0];
  const room = cols.map((col, i) => (col.dataset.min !== undefined ? Math.max(Number(col.dataset.min) || 0, head?.cells[i]?.offsetWidth || 0) : 0));
  const cells = [];
  for (const row of table.rows) {
    if ([...row.cells].some((c) => c.colSpan > 1)) continue;   // a group or note row spans columns: it sizes nothing
    [...row.cells].forEach((cell, column) => { if (cell.offsetWidth) cells.push({ column, overflow: cellOverflow(cell) }); });
  }
  const grow = columnGrowth(cols.length, cells);
  const plan = settleWidths(cols.map((col, i) => {
    const cs = getComputedStyle(col);
    return { hidden: cs.display === "none", base: parseFloat(cs.width) || 0, fit: col.dataset.fit !== undefined,
      min: col.dataset.min !== undefined ? Number(col.dataset.min) || 0 : null, room: room[i],
      paneMin: col.dataset.paneMin !== undefined ? Number(col.dataset.paneMin) || 0 : null,
      give: col.dataset.give !== undefined ? Number(col.dataset.give) || 0 : null };
  }), grow, { cssMin, avail: table.dataset.fitPane !== undefined ? table.parentElement?.clientWidth || 0 : 0 });
  plan.widths.forEach((w, i) => { if (w != null) cols[i].style.width = `${w}px`; });
  if (plan.min > cssMin) table.style.minWidth = `${Math.ceil(plan.min)}px`;
}

/** The sizing behind fitColumns, pure. cols: [{ hidden, base, fit, min (the flexible column's data-min, else null),
 *  room (that column's width at the CSS widths), give (a wrapping column's narrowest width, else null) }]; grow: what
 *  each column lacks. → { widths: [px or null (left as it is)], min: the table's min-width (0: none) }.
 *  Without `avail` the flexible column keeps its room and the grid scrolls sideways by what the columns grew. With
 *  `avail` (a table marked data-fit-pane: the pane's width) the grid first fits its pane: the flexible column gives back
 *  down to its data-pane-min (else data-min), then the columns marked data-give, rightmost first, down to theirs; only
 *  what is left scrolls (the Library
 *  grid was 984 px in an 828 px pane: Price source cut, Used in off-screen; retest 6). */
export function settleWidths(cols, grow, { cssMin = 0, avail = 0 } = {}) {
  const widths = cols.map(() => null);
  let grown = 0, fixed = 0, reserve = 0, flexMin = 0;
  cols.forEach((c, i) => {
    if (c.hidden) return;
    if (c.min != null) { reserve += Math.max(c.min, c.room || 0); flexMin += Math.max(c.min, avail > 0 ? c.paneMin || 0 : 0); return; }
    const g = c.fit && grow[i] > 0 && c.base > 0 ? grow[i] + 1 : 0;
    if (g) { widths[i] = c.base + g; grown += g; }
    fixed += c.base + g;
  });
  if (avail > 0) {
    let over = fixed + reserve - avail;
    if (over > 0) reserve = Math.max(flexMin, reserve - over);
    over = fixed + reserve - avail;
    // the rightmost wrapping columns give first (Price source before a code)
    [...cols.keys()].reverse().forEach((i) => {
      const c = cols[i];
      if (over <= 0 || c.hidden || c.give == null || c.min != null) return;
      const now = widths[i] ?? c.base, take = Math.min(over, Math.max(0, now - c.give));
      if (take > 0) { widths[i] = now - take; fixed -= take; over -= take; }
    });
    const total = fixed + reserve;
    return { widths, min: total > avail || grown ? Math.max(cssMin, total) : 0 };
  }
  // the flexible column keeps its room (at least its data-min): the grid grows by what the columns grew and scrolls sideways
  return { widths, min: Math.max(grown ? cssMin + grown : 0, reserve && grown ? fixed + reserve : 0) };
}

/** Marks a sideways-scrolling grid's wrapper with the edges its rows run past: `data-scrolled` once it has scrolled
 *  from the left (the sticky item column's shadow), `data-more` while more of it lies to the right (the sticky Total's
 *  shadow, QA re-check 2026-12-15). Call on scroll and after each layout; a no-op when nothing changes. */
export function markScrollEdges(wrap) {
  if (!wrap) return;
  const set = (name, on) => { if (on !== wrap.hasAttribute(name)) wrap.toggleAttribute(name, on); };
  set("data-scrolled", wrap.scrollLeft > 2);
  set("data-more", wrap.scrollLeft + wrap.clientWidth < wrap.scrollWidth - 2);
}
