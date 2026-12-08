// The "More tools" tray: each menu section becomes a short column. Pure so the columns can be tested.
//
// The tray has no Automate column: the assistant runs AI takeoffs. The Automate section's hand tools stay, because a
// person must be able to reach an existing capability without the Assistant: deriving transitions from traced rooms,
// boxing a schedule on the sheet to create conditions from its rows, and the room-number binder that proposes rooms
// from a reviewed schedule. (Those used to be dropped with the AI items, which left "Import conditions from a schedule"
// and "Propose rooms" with no way in from the canvas.) Reading a schedule is plan-content reading, which belongs to the
// Plan Indexer (owner rule): without it the room binder shows the standard locked state instead of running. Import
// from schedule is free (owner 2026-11-24: nothing the open-source app does for free is locked): the boxed schedule is read
// by the open-source reader (POST canvas/schedule-import, backend os_reading.py).
// Trace line and Pick run were the same job (hover a drawn line, take its run). Pick run stays because it also cycles
// overlapping runs (Tab) and takes all like it (A). Trace keeps its key, ⇧L.
import { tx } from "../i18n/index.js";
export const HAND_AUTOMATE = ["transitions", "schedule", "propose"];
// The canvas menus' section names and the tray's column names: they stay English (they key the columns) and are
// translated where they are drawn (ToolMenu, ToolPalette).
// i18n: translate values
const SECTION_WORDS = { measure: "Measure", check: "Check & find", review: "Review", automate: "Automate", notes: "Notes on the plan — never measured",
  read: "Read the sheet", project: "Project", export: "Export", view: "View", style: "Drawing style", wrapUp: "Wrap-up", markUp: "Mark up",
  scale: "Scale", aids: "Aids", more: "More tools" };
void SECTION_WORDS;
export const NEEDS_PLAN_INDEXER = new Set(["propose"]);

// The standard locked state for a tool that needs the Plan Indexer: it keeps its name and place, says what it needs,
// and its click either opens the Add page (an admin) or says who can add it (anyone else). It never runs the tool.
// who to ask: the company owner by name (Kentucky AI GET /app/me/ company.owner_name, through GET /api/ka/account account.owner_name),
// "your company owner" when that name is not known (signed out of Kentucky AI)
export const askOwner = (ownerName) => tx("Ask {{v1}} to add this", { v1: String(ownerName || "").trim() || tx("your company owner") });

export function lockForPlanIndexer(it, { planIndexer = false, isAdmin = false, addUrl = "", open = null, notify = null, ownerName = "" } = {}) {
  if (!it || planIndexer || !NEEDS_PLAN_INDEXER.has(it.id)) return it;
  const ask = `Needs Plan Indexer. ${askOwner(ownerName)}.`;
  return { ...it, active: false, disabled: false, locked: { note: tx("Needs Plan Indexer"), action: isAdmin ? "Add" : askOwner(ownerName) },
    title: tx("{{v1}} — needs the Plan Indexer, which reads schedules. {{v2}}", { v1: typeof it.label === "string" ? it.label : "", v2: isAdmin ? tx("Add it on your Kentucky AI account.") : `${askOwner(ownerName)}.` }),
    stayOpen: !isAdmin, onSelect: () => { if (isAdmin && addUrl) open?.(addUrl); else notify?.(ask); } };
}

export function bySection(items, title) {
  const out = []; let cur = [title, []];
  for (const it of items || []) {
    if (!it || it === "divider" || it.note) continue;
    if (it.section) { if (cur[1].length) out.push(cur); cur = [String(it.section).split(" — ")[0].split(" · ")[0], []]; continue; }
    cur[1].push(it);
  }
  if (cur[1].length) out.push(cur);
  return out;
}

const flat = (items) => (items || []).filter((it) => it && it !== "divider" && !it.section && !it.note && !it.custom);

export function trayGroups({ moreItems = [], markupItems = [], scaleItems = [], aidsItems = [], gate = {} } = {}) {
  const sec = Object.fromEntries(bySection(moreItems, "More tools"));
  const auto = (sec.Automate || []).filter((it) => HAND_AUTOMATE.includes(it.id)).map((it) => lockForPlanIndexer(it, gate));
  return [["Measure", [...(sec.Measure || []).filter((it) => it.id !== "trace"), ...auto]],
    ["Check & find", sec["Check & find"] || []],
    ["Mark up", [...flat(markupItems), ...(sec.Review || [])]],
    ["Scale", flat(scaleItems).filter((it) => it.id !== "check")], ["Aids", flat(aidsItems)]].filter((g) => g[1].length);
}
