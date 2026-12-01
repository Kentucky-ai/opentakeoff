// Canvas feedback (UI rewrite 2026-10-30, audit #14, #18): the takeoff canvas used to print every result in one
// green status-bar line — errors included. Its ~330 call sites now hand their sentence to lib/toast.js through
// canvasToast(), which picks the severity from the wording when the call site does not name it, and keeps
// platform glyphs honest ("⌘Z" reads "Ctrl+Z" off a Mac). Pure: no React, no DOM (scripts/test_canvas_feedback.mjs).

// The platform the shortcuts are drawn for. A Mac shows ⌘ / ⇧; everyone else reads Ctrl / Shift.
export function isMacPlatform(nav = globalThis.navigator) {
  const p = String(nav?.userAgentData?.platform || nav?.platform || nav?.userAgent || "");
  return /mac|iphone|ipad|ipod/i.test(p);
}

// Keyboard glyphs for the current platform. `redo` is the binding the canvas advertises: ⇧⌘Z on a Mac, Ctrl+Y elsewhere
// (both work everywhere).
export function keyGlyphs(mac = isMacPlatform()) {
  return mac
    ? { mod: "⌘", shift: "⇧", alt: "⌥", undo: "⌘Z", redo: "⇧⌘Z", join: "" }
    : { mod: "Ctrl", shift: "Shift", alt: "Alt", undo: "Ctrl+Z", redo: "Ctrl+Y", join: "+" };
}

// "⇧⌘V" → "Ctrl+Shift+V" off a Mac; a Mac string is returned untouched. Accepts any shortcut written the Mac way.
export function platformShortcut(text, mac = isMacPlatform()) {
  if (mac || !text) return text || "";
  return String(text).replace(/⇧⌘Z|⌘⇧Z/g, "Ctrl+Y").replace(/((?:[⇧⌘⌥]){1,3})([A-Z0-9↵⌫]|F\d+)/g, (_, mods, key) => {
    const parts = [];
    if (mods.includes("⌘")) parts.push("Ctrl");
    if (mods.includes("⌥")) parts.push("Alt");
    if (mods.includes("⇧")) parts.push("Shift");
    return [...parts, key].join("+");
  });
}

// Severity from the sentence. Call sites that know better pass { tone } explicitly; this catches the rest.
const DANGER = /^(commit failed|couldn['’]t|could not|can['’]t|cannot|failed|error)|\bfailed\b|\b(timed out|stopped|offline)\b|not saved/i;
const WARN = /\b(first|withheld|needs?|requires?|refus|too (large|many|small)|isn['’]t|aren['’]t|won['’]t|don['’]t|doesn['’]t|no longer|only|unsupported|outside|read-only|is unknown|nothing|no (drawn|isolated|other|room|schedule|takeoffs|vector|runs|scale|sheet|closed|boundary)|not (a|in|on|the|yet|available)|still (loading|reading)|try again|check|double-check|mismatch|differs?|disagree|crosses|keep .* (inside|within|on the same)|already)\b|⚠/i;
const POSITIVE = /^(kept|saved|added|created|applied|scale set|calibrat\w*|updated|imported|exported|copied|pasted|duplicated|repriced|placed|pinned|tidied|flipped|joined|stitched|redid|undid|deleted|removed|restored|revision restored|match line joined|image placed|committed|accepted|split)\b|\bcommitted\b/i;

export function feedbackTone(text) {
  const t = String(text || "").trim();
  if (!t) return "info";
  if (DANGER.test(t)) return "danger";
  if (WARN.test(t) && !/^(undid|redid|deleted|copied|kept)\b/i.test(t)) return "warn";
  if (POSITIVE.test(t)) return "positive";
  return "info";
}

// A progress line ("Reading the scan…") replaces itself and never needs dismissing.
export const isProgress = (text) => /…$|\.\.\.$/.test(String(text || "").trim());

// The toast options for one canvas sentence. Warnings stay until the state they describe changes (the caller
// clears them by key) or the estimator dismisses them; errors always stay; results fade.
export function canvasToastSpec(text, opts = {}, mac = isMacPlatform()) {
  const message = platformShortcut(String(text || "").trim(), mac);
  const tone = opts.tone || feedbackTone(message);
  return {
    message,
    tone,
    key: opts.key || "canvas",
    action: opts.action || null,
    sticky: opts.sticky ?? (tone === "warn" && !isProgress(message)),
    ms: opts.ms ?? (isProgress(message) ? 15000 : null),
  };
}

// ── provenance (audit #18) ───────────────────────────────────────────────────────────────────────────────────────
// What filled a condition's supporting materials, said truthfully. Only a row that carries a document citation
// counts as "from the documents"; a recipe row is the typical set; a condition the estimator named is theirs.
export function citedRows(components = []) {
  return (components || []).filter((r) => r && r.src === "document" && r.source && r.source.kind && r.source.kind !== "none");
}

export function buildupProvenance({ tag = "", createdByYou = false, components = [], decisions = [], flooringType = "" } = {}) {
  const who = tag || "This condition";
  const cited = citedRows(components);
  const kind = String(flooringType || "").replace(/_/g, " ");
  const head = createdByYou ? `${who}: created by you.` : `${who}:`;
  const rows = (components || []).filter(Boolean).length;
  let body;
  if (cited.length) {
    const ref = cited[0].source.ref || cited[0].source.kind;
    body = ` ${cited.length} supporting row${cited.length === 1 ? "" : "s"} cited from the documents (${ref}${cited.length > 1 ? " and others" : ""}).`;
  } else if (rows) {
    body = ` Supporting materials come from the typical ${kind || "finish"} set — the documents did not name them. Review them in Quantities.`;
  } else {
    body = " No supporting materials yet.";
  }
  // a question only belongs to the documents when a cited row drove it; otherwise it is ours to ask
  const q = (decisions || []).length;
  const tail = q && cited.length ? ` ${q} question${q === 1 ? "" : "s"} for what they leave open (Questions tab).` : "";
  return `${head}${body}${tail}`.trim();
}
