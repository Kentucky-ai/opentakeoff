// Ported from Kentucky AI research opentakeoff/web/src/lib/scheduleGridShapes.mjs @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
export function cellText(row, headerRe) {
  for (const [header, cell] of Object.entries(row.cells || {})) {
    if (headerRe.test(header)) return String(cell?.text || "").trim();
  }
  return "";
}


export function tableHeaderBlob(table) {
  const seen = new Set();
  const parts = [];
  const push = (raw) => {
    const t = String(raw || "").replace(/\s+/g, " ").trim();
    if (!t) return;
    const key = t.toUpperCase();
    if (seen.has(key)) return;
    seen.add(key);
    parts.push(t);
  };
  for (const h of table?.headers || []) push(h);
  const first = (table?.rows || [])[0];
  if (first?.cells) {
    for (const header of Object.keys(first.cells)) push(header);
  }
  return parts.join(" ").toUpperCase();
}

/** True when every required header-token regex matches the table header blob. */
export function headerShapeMatches(table, requiredRes) {
  const blob = tableHeaderBlob(table);
  if (!blob.trim()) return false;
  const reqs = Array.isArray(requiredRes) ? requiredRes : [requiredRes];
  return reqs.every((re) => re.test(blob));
}
