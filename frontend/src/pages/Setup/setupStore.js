// The setup sheets' shared state: the server's setup view (backend/company_setup.py) and the company settings, loaded
// once and shared by the setup flow, Settings › Company, the dashboard Setup checklist and the sidebar count, so every
// surface shows the same numbers and a change on one updates the others without a reload.
//
// Typed but unsaved values live in `drafts`, per sheet, kept in sessionStorage: leaving a sheet (another sheet, another
// page, a reload) and coming back finds what was typed.
import { useEffect, useSyncExternalStore } from "react";
import { api } from "../../api.js";
import { tx } from "../../i18n/index.js";
import { trackOnce } from "../../lib/track.js";

export const SETUP_CHANGED = "ot:company-setup-progress";   // components/Shell.jsx recounts its sidebar on this event

let state = { view: null, settings: null, loaded: false, error: "" };
let pending = null;
let loadedAt = 0;
const listeners = new Set();
const emit = () => listeners.forEach((l) => l());
// analytics: a checklist step turned done between two views of this session (never the first view: that is only what was
// already done), by its id: company_setup.checklist, incl. ai_signin / ai_card / ai_index / ai_models
function noteSteps(before, after) {
  try {
    const was = new Map((before?.checklist || []).map((c) => [c.id, !!c.done]));
    if (!was.size) return;
    for (const c of after?.checklist || []) if (c.done && was.get(c.id) === false) trackOnce(`setup:${c.id}`, "setup_step_completed", { step_id: String(c.id) });
  } catch { /* analytics never breaks setup */ }
}
const set = (patch) => { if (patch.view) noteSteps(state.view, patch.view); state = { ...state, ...patch }; emit(); };

export function loadSetup(force = false) {
  if (pending && !force) return pending;
  pending = Promise.all([api.companySetup(), api.getSettings()])
    .then(([view, settings]) => { loadedAt = Date.now(); set({ view, settings, loaded: true, error: "" }); return state; })
    .catch((e) => { pending = null; set({ loaded: true, error: e.message || tx("Setup could not load.") }); return state; });
  return pending;
}

/** After any save: re-read the view (and settings), and tell the sidebar to recount. */
export async function refreshSetup() {
  pending = null;
  const out = await loadSetup(true);
  window.dispatchEvent(new Event(SETUP_CHANGED));
  return out;
}

export function setView(view) { if (view) { set({ view }); window.dispatchEvent(new Event(SETUP_CHANGED)); } }
export function setSettings(settings) { if (settings) set({ settings }); }

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
export function useSetup(enabled = true) {
  // every surface that mounts re-reads the one model (stale-while-revalidate): a project made on another page, a price
  // typed in Library or a person added elsewhere shows on the dashboard checklist without a reload (e2e P1-3)
  useEffect(() => { if (enabled) loadSetup(state.loaded && Date.now() - loadedAt > 1500); }, [enabled]);
  useEffect(() => {
    if (!enabled) return undefined;
    const again = () => { pending = null; loadSetup(true); };
    window.addEventListener("ot:company-setup-done", again);
    return () => window.removeEventListener("ot:company-setup-done", again);
  }, [enabled]);
  return useSyncExternalStore(subscribe, () => state, () => state);
}

/** Save settings, keep the shared copy current, and refresh the view. Returns the saved settings. */
export async function saveSettings(patch) {
  const saved = await api.saveSettings(patch);
  setSettings(saved);
  return saved;
}

// A save the workspace refused for a moment (another program briefly holding the settings file, a busy database): the
// server already retries for about 1.5 s; one more quiet try here means a passing hold never shows the person an error.
// Field data 2026-12: Windows users saw red "no permission" toasts on first-run setup that a second try would have saved.
const RETRYABLE_CODES = new Set(["workspace_busy", "workspace_no_permission"]);
export function isRetryableSaveError(e) {
  return e?.status === 503 && RETRYABLE_CODES.has(e?.detail?.code);
}
export const MARK_RETRY_MS = 800;

/** Record that a sheet was saved / skipped / visited (the flow resumes there); returns the fresh view.
 *  Recording is idempotent, so a refused save is tried once more, quietly, before the error reaches the caller. */
export async function markSheet(sheet, action, { retryMs = MARK_RETRY_MS } = {}) {
  let view;
  try {
    view = await api.companySetupProgress(sheet, action);
  } catch (e) {
    if (!isRetryableSaveError(e)) throw e;
    await new Promise((resolve) => setTimeout(resolve, retryMs));
    view = await api.companySetupProgress(sheet, action);
  }
  setView(view);
  return view;
}

// ── drafts ────────────────────────────────────────────────────────────────────────────────────────────────────────
const KEY = "ot.setup.drafts";
let drafts = (() => { try { return JSON.parse(sessionStorage.getItem(KEY) || "{}") || {}; } catch { return {}; } })();
const persist = () => { try { sessionStorage.setItem(KEY, JSON.stringify(drafts)); } catch { /* storage blocked: memory only */ } };
export const getDraft = (sheet) => drafts[sheet] || null;
export function putDraft(sheet, value) { drafts = { ...drafts, [sheet]: value }; persist(); }
export function clearDraft(sheet) { const { [sheet]: _gone, ...rest } = drafts; drafts = rest; persist(); }

// The last committed price-list import, so "Make conditions from these items" knows which items it means.
const IMPORT_KEY = "ot.setup.lastImport";
export function rememberImport(previewId) { try { sessionStorage.setItem(IMPORT_KEY, previewId || ""); } catch { /* memory only */ } }
export function lastImport() { try { return sessionStorage.getItem(IMPORT_KEY) || ""; } catch { return ""; } }

// The assistant's company-setup draft (agent_tools.draft_company_setup) waits here for the sheets to pick up.
export function stashAssistantDraft(draft) {
  if (!draft || typeof draft !== "object") return;
  const pick = (keys) => Object.fromEntries(keys.filter((k) => draft[k] != null && draft[k] !== "").map((k) => [k, draft[k]]));
  const company = pick(["company_name", "company_contact", "company_email", "company_phone", "company_address", "company_license"]);
  if (Object.keys(company).length) putDraft("company", { ...(getDraft("company") || {}), ...company });
  if (Array.isArray(draft.trades) && draft.trades.length) putDraft("trades", { ...(getDraft("trades") || {}), picked: draft.trades.map((t) => String(t).toLowerCase()) });
  const markups = pick(["default_labor_margin_pct", "default_material_margin_pct", "default_tax_rate_pct", "default_freight_rate_pct",
    "default_overhead_pct", "default_contingency_pct", "default_profit_pct", "default_bond_pct", "default_waste_pct"]);
  if (Object.keys(markups).length) putDraft("markups", { ...(getDraft("markups") || {}), values: { ...(getDraft("markups")?.values || {}), ...Object.fromEntries(Object.entries(markups).map(([k, v]) => [k, String(v)])) } });
  // how the company figures tax, rounds money and waste on tile layouts: chosen on the Markups sheet, saved by the admin
  const methods = pick(["tax_basis", "rounding_method", "tile_waste_rule"]);
  if (Object.keys(methods).length) putDraft("markups", { ...(getDraft("markups") || {}), ...methods });
  const proposal = pick(["warranty_text", "terms_text", "proposal_valid_days"]);
  if (Array.isArray(draft.standard_inclusions)) proposal.standard_inclusions = draft.standard_inclusions.join("\n");
  if (Array.isArray(draft.standard_exclusions)) proposal.standard_exclusions = draft.standard_exclusions.join("\n");
  if (Object.keys(proposal).length) putDraft("proposal", { ...(getDraft("proposal") || {}), ...proposal });
}
