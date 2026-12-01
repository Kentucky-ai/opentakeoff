// Conditions from the documents — the pure half of the build-up's source chips and
// of "Rebuild from documents" (backend/modules/estimator_guide/doc_conditions.py is
// the other half). No DOM, no React, no clock: scripts/test_docsources.mjs drives it.
//
// Every build-up row says where it came from (products named in the specifications,
// finish schedules and legends belong in the conditions; templates come from playbooks):
//   document  a finish-schedule row, a legend / detail callout, or a spec paragraph
//   labor     the labor-rate table (the one thing the assemblies still supply)
//   decision  a need no document names — a placeholder that prices TBD until answered
//   play      the estimator's own playbook, applied by their Accept
//   typed     the estimator typed it (manual / edited)
//   assembly  a legacy template row on a condition built before this change

import { encodeFocus } from "./decisionFocus.js";
import { tx } from "../i18n/index.js";

const s = (v) => String(v ?? "").trim();

const SECTION = (src) => {
  const sec = s(src.section) || s(src.ref);
  const para = s(src.paragraph);
  return para && !sec.includes(para) ? `${sec} §${para}` : sec;
};

/** { kind, label, title, clickable } for one build-up row's chip. */
export function sourceChip(row) {
  const r = row || {};
  const src = r.source || {};
  const origin = s(r.src);
  const clickable = !!(src.sheet_id && Array.isArray(src.bbox_norm) && src.bbox_norm.length === 4);
  const title = [s(src.ref), s(src.text)].filter(Boolean).join(" — ");
  if (origin === "document" || src.kind === "schedule" || src.kind === "spec" || src.kind === "legend") {
    if (src.kind === "schedule") return { kind: "schedule", label: `Sched ${s(src.sheet_label) || s(src.ref)}`.trim(), title, clickable };
    if (src.kind === "spec") return { kind: "spec", label: `Spec ${SECTION(src)}`.trim(), title, clickable };
    if (src.kind === "legend") return { kind: "legend", label: `Legend ${s(src.sheet_label) || s(src.ref)}`.trim(), title, clickable };
    if (src.kind === "none") return { kind: "none", label: tx("No document"), title: s(src.ref) || tx("No schedule row or legend names this finish"), clickable: false };
  }
  if (origin === "labor" || src.kind === "labor") return { kind: "labor", label: tx("Labor · rate table"), title: tx("Labor line from the labor-rate table (the assemblies are labor reference only)"), clickable: false };
  if (origin === "decision" || src.kind === "decision") return { kind: "decision", label: tx("Question"), title: s(src.ref) || tx("A need no document names a product for — open it under Questions"), clickable: true };
  if (origin === "play" || src.kind === "playbook") return { kind: "playbook", label: tx("Playbook{{v1}}", { v1: src.ref ? ` · ${s(src.ref).replace(/^playbook:\s*/i, "")}` : "" }), title: s(src.ref) || tx("From your playbook"), clickable: false };
  if (origin === "manual" || origin === "edited" || src.kind === "typed") return { kind: "typed", label: tx("Typed"), title: tx("Typed by the estimator"), clickable: false };
  if (origin === "recipe" || origin === "substrate") return { kind: "assembly", label: tx("Assembly (legacy)"), title: tx("A template row from before conditions came from the documents — Rebuild from documents proposes the documents' version"), clickable: false };
  if (origin === "agent") return { kind: "agent", label: tx("Agent"), title: tx("Added by the agent"), clickable: false };
  if (!origin) return { kind: "none", label: "", title: "", clickable: false };
  return { kind: "other", label: origin, title: origin, clickable: false };
}

/** A DecisionFocus-shaped walk for one located source (the canvas's ?focus= state),
 *  or null when the source has no sheet region to open. */
export function focusForSource(row, { tag = "" } = {}) {
  const src = (row && row.source) || {};
  const b = src.bbox_norm;
  if (!src.sheet_id || !Array.isArray(b) || b.length !== 4) return null;
  const hl = (src.highlights || []).filter((h) => Array.isArray(h) && h.length === 4);
  const chip = sourceChip(row);
  return {
    q: `src-${s(row.key) || s(src.ref)}`, n: 0, kind: "Source",
    title: `${tag ? `${tag} · ` : ""}${s(row.item) || s(src.text)}`,
    spots: [{ sheet_id: src.sheet_id, label: s(src.sheet_label), ref: chip.label || s(src.ref), text: s(src.text), box: b, hl, opt: "" }],
    i: 0,
  };
}

// ── the Scope tab's citation ("cityblock-arch.pdf p.17") as a canvas link ───────
// `loc` is GET /provenance's `location` (backend doc_locate.locate_scope_item):
// the sheet and the box of the schedule row / legend line that defines the tag.

/** The canvas sheet key the citation names (page 1 = the bare file name), or "" when
 *  it names no single planset (a canvas item traced across several). */
export function scopeCiteSheet(si) {
  const file = s(si?.source_file).replace(/\s*\(.*\)\s*$/, "");   // "set.pdf (p1-8)" -> the file
  if (!file || file.includes(",")) return "";
  const page = Number.isInteger(si.source_page) && si.source_page > 1 ? si.source_page : 1;
  return page > 1 ? `${file}#${page}` : file;
}

const KIND_REF = { schedule: "Finish schedule row", legend: "Legend entry", tag: "Tag on the sheet" };

/** A Scope focus walk (one cobalt box, lib/decisionFocus.js URL contract), or null
 *  when the location has no box. */
export function focusForScope(si, loc) {
  const b = loc?.bbox_norm;
  if (!loc?.sheet_id || !Array.isArray(b) || b.length !== 4) return null;
  const tag = s(si?.finish_tag);
  const ref = KIND_REF[loc.kind] || "Source";
  return {
    q: `scope-${s(si?.id)}`, n: 0, kind: "Scope", title: tag ? `${tag} · ${ref}` : ref,
    spots: [{ sheet_id: loc.sheet_id, label: loc.sheet_id.replace(/#(\d+)$/, " p.$1"), ref, text: "", box: b,
              hl: (loc.highlights || []).filter((h) => Array.isArray(h) && h.length === 4), opt: "" }],
    i: 0,
  };
}

/** Where the citation goes: the canvas framed on the tag's definition when located,
 *  else the cited sheet with no box, else "" (the citation stays plain text). */
export function scopeCiteHref(projectId, si, loc = null) {
  const base = `/projects/${encodeURIComponent(projectId)}/canvas`;
  const f = focusForScope(si, loc);
  if (f) return `${base}?focus=${encodeFocus(f)}`;
  const sheet = s(loc?.sheet_id) || scopeCiteSheet(si);
  return sheet ? `${base}?sheet=${encodeURIComponent(sheet)}` : "";
}

/** "Open cityblock-arch.pdf page 17 at LVT-1" — the link's accessible name. */
export function scopeCiteLabel(si) {
  const key = scopeCiteSheet(si);
  const i = key.lastIndexOf("#");
  const [file, page] = i > 0 && /^\d+$/.test(key.slice(i + 1)) ? [key.slice(0, i), key.slice(i + 1)] : [key, "1"];
  const tag = s(si?.finish_tag);
  return tx("Open {{file}} page {{page}}{{v1}}", { file, page, v1: tag ? ` at ${tag}` : "" });
}

/** Components from POST /conditions/doc-buildup -> canvas build-up rows. Keeps the
 *  server's key (the Decision names it), its src/source and any pending origin (a
 *  carried play rides a placeholder as pencil). Waste stays whatever the row says —
 *  0 unless it came from the estimator's play. */
export function docRowsToBuildup(components, mintKey) {
  return (components || []).map((c) => {
    const r = { ...c, key: s(c.key) || mintKey() };
    for (const k of Object.keys(r)) if (r[k] === null || r[k] === undefined) delete r[k];
    if (r.waste_pct === undefined) r.waste_pct = 0;
    if (r.spec === undefined) r.spec = "";
    return r;
  });
}

/** Write a rebuild plan ({add, patch, remove}) onto a condition as PENCIL — the
 *  propose-condition-edit shape BuildupEditor's Accept/Reject already reads. Nothing
 *  live changes: a patch sits in origin.patch, a remove is only marked, an add is a
 *  pending row. A row that already carries a pending proposal is left alone.
 *  MIRRORS doc_conditions.apply_plan_as_pencil. */
export function applyDocPlan(cond, plan, { now = "", actor = "spline:documents" } = {}) {
  const origin = { method: "documents_v1", actor, reviewed: false, ...(now ? { proposed_ts: now } : {}) };
  const pending = (r) => !!r && !!r.origin && r.origin.reviewed === false;
  const patches = new Map((plan?.patch || []).map((p) => [p.key, p.fields]));
  const removes = new Set(plan?.remove || []);
  const rows = (cond?.buildup || []).map((r) => {
    if (pending(r)) return r;
    if (patches.has(r.key)) return { ...r, origin: { ...origin, op: "patch", patch: { ...patches.get(r.key) } } };
    if (removes.has(r.key)) return { ...r, origin: { ...origin, op: "remove" } };
    return r;
  });
  for (const a of plan?.add || []) {
    const { origin: o, ...rest } = a;
    rows.push({ ...rest, origin: { ...origin, ...(o || {}), op: "add", reviewed: false } });
  }
  return { ...cond, buildup: rows };
}

/** How many pencil ops a plan carries — for the status line. */
export function planCounts(plan) {
  return { add: (plan?.add || []).length, patch: (plan?.patch || []).length, remove: (plan?.remove || []).length };
}
