// A setup sheet's draft after a save succeeded (pages/Setup/parts.jsx useSheetDraft). The save sent `sent` (the draft as
// it was when Save was pressed); typing can go on while the request is in flight. Only a draft that still equals what
// was sent is settled (null: the sheet shows the saved settings). A draft changed meanwhile is kept, so it stays
// "Unsaved changes" against the newly saved values instead of being silently replaced (e2e ui-settings-recovery).
// `sent` undefined keeps the old behaviour: the draft is settled.
export function draftAfterSave(current, sent) {
  if (current == null || sent === undefined) return null;
  return sameDraft(current, sent) ? null : current;
}

export function sameDraft(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return false;
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    const x = a[k], y = b[k];
    if (x === y) continue;
    if (x && y && typeof x === "object" && typeof y === "object") { if (JSON.stringify(x) !== JSON.stringify(y)) return false; }
    else return false;
  }
  return true;
}
