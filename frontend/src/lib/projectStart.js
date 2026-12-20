// New project's blank canvas (pages/ProjectStart.jsx) makes no project until plans are given to it: visiting
// /projects/start, or clicking New project again and again, saved one empty "New project" per visit (live test
// 2026-12-14, T13 and T15). The project is made when the first files are dropped or chosen; it starts under the
// placeholder name, its files go in, and only once they are in does it take the name of the plan set (a rejected file
// never names it). Pure of the page: `api` is the app's api (createProject, uploadDocuments, renameProject).
import { STARTER_NAME, nameFromFile } from "./projectName.js";
import { namingFile, uploadOutcome } from "./uploadRefusals.js";
import { tx } from "../i18n/index.js";

// A price list is not a plan (live test r30, item 15): a CSV dropped on the blank canvas made a project named after it.
// The blank canvas sends price lists to the Library's price drop instead (components/CanvasState.jsx BlankCanvas,
// lib/priceDropOffer.js holdPriceFiles); a PDF is always taken as plans.
export const PRICE_LIST_FILE = /\.(csv|tsv|xlsx|xls|xlsm|ods|iif|otprices)$/i;
// What a plan set can be (backend main.py _PLAN_EXTS, and a planset .zip). Anything else (a .txt, a .docx) is no plan
// and never makes, or names, a project (retest G1: "Notes.txt" made a blank project called "Notes.txt", without a word).
export const PLAN_FILE = /\.(pdf|zip|dxf|dwg|png|jpe?g)$/i;
/** Files dropped on the blank canvas: { plans, prices, others } (prices: price lists, others: neither plans nor prices). */
export function sortBlankDrop(files) {
  const plans = [], prices = [], others = [];
  for (const f of Array.from(files || [])) {
    if (!f || !f.name) continue;
    (PRICE_LIST_FILE.test(f.name) ? prices : PLAN_FILE.test(f.name) ? plans : others).push(f);
  }
  return { plans, prices, others };
}

/**
 * Make the project for the files and upload them. Returns { id, name }. Throws the upload's error after the project was
 * made, with `.projectId` set (the empty blank start is left out of every list, and removed by the next New project).
 */
export async function startWithPlans(api, files, { starterName = STARTER_NAME, onProgress } = {}) {
  const list = sortBlankDrop(files).plans;   // a price list, or any file that is not a plan, never makes (or names) a project
  if (!list.length) throw new Error("no files");
  const p = await api.createProject({ name: starterName, gc: "", market: "", bid_due_date: "", blank_start: true });
  if (!p?.id) throw new Error("The project couldn't be made.");
  let result;
  try {
    result = await api.uploadDocuments(p.id, list, onProgress);
  } catch (e) {
    if (e && typeof e === "object") e.projectId = p.id;
    throw e;
  }
  // nothing stored (a zip holding only a .txt, a text file renamed .pdf): the empty project goes again, as the sample
  // path's does (api.js uploadDocuments), and the error says why, never an empty project named after the zip (retest G1)
  const outcome = uploadOutcome(result, list);
  if (result && typeof result === "object" && "added" in result && !outcome.stored) {
    try { await api.deleteProject?.(p.id); } catch { /* the empty blank start is left out of every list anyway */ }
    const why = outcome.refused.slice(0, 3).map((r) => `${r.name}: ${r.words}`).join(". ");
    const e = new Error(`${tx("No project was made: nothing in those files could be used as plans.")}${why ? ` ${why}.` : ""}`);
    e.nothingStored = true;
    throw e;
  }
  let name = p.name || starterName;
  const named = nameFromFile(namingFile(outcome) || list.find((f) => /\.(pdf|zip|dxf)$/i.test(f.name)) || list[0]);
  if (named) {
    try { name = (await api.renameProject(p.id, named))?.name || named; } catch { /* the placeholder name stays */ }
  }
  return { id: p.id, name };
}

/**
 * Where /projects/new goes (final walk 2026-12-15: New project opened a form instead of the canvas). New project is the
 * blank canvas (/projects/start); the full form stays only when it has a reason to: plans handed over from elsewhere
 * (`held` files from the Projects page's drop or the setup guide), a re-bid of a past job (?mode=rebid), or the
 * canvas's own "Use the full form instead" (?form=full). Returns the path to go to instead, or null to show the form.
 */
export function newProjectRedirect(search = "", held = 0) {
  const q = new URLSearchParams(search || "");
  if (held > 0 || q.get("mode") === "rebid" || q.get("form") === "full") return null;
  return "/projects/start";
}
