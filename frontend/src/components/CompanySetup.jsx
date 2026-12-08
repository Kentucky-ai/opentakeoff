// Company setup — now the setup sheets at /setup/:sheet (pages/Setup/SetupFlow.jsx, redesign v2 §2). This module keeps
// the names the rest of the app already uses, so nothing else had to change:
//   <CompanySetup/>        mounted by components/Shell.jsx where the first-run dialog used to open; it opens the setup
//                          page at the right sheet (where the admin left off, or the step a checklist row asked for) and
//                          closes itself. An assistant draft (agent_tools.draft_company_setup) is handed to the sheets.
//   openCompanySetup()     the assistant's "set up my company" link and Settings, as before.
//   setupRemaining / loadSetupRemaining / STEP_NEED   the sidebar's "Finish setup" list: the SAME open items as the
//                          dashboard's Setup checklist and Library › Setup (one model, backend/company_setup.py).
//   <SetupPrompt step=…/>  an inline nudge where a step first matters (the Inbox's email).
import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import Notice from "./Notice.jsx";
import { openAddCard } from "../lib/billing.js";
import { AI_STEPS, CHECKLIST_LABELS, CHECKLIST_SHEET, isSheet, marginToMarkup as m2k, markupToMargin as k2m } from "../lib/setupModel.js";
import { stashAssistantDraft } from "../pages/Setup/setupStore.js";
import { tx } from "../i18n/index.js";

export const SETUP_OPEN_EVENT = "ot:company-setup";
export const SETUP_DONE_EVENT = "ot:company-setup-done";
export const SETUP_PROGRESS_EVENT = "ot:company-setup-progress";   // the setup model changed: the sidebar recounts
// draft = fields the assistant gathered in chat; the setup sheets open with them filled in (not saved)
export const openCompanySetup = (draft = null) => window.dispatchEvent(new CustomEvent(SETUP_OPEN_EVENT, { detail: draft }));
// Open one sheet (or checklist item) of setup: detail { step } and nothing else.
export const openSetupStep = (step) => window.dispatchEvent(new CustomEvent(SETUP_OPEN_EVENT, { detail: { step } }));
export const isStepRequest = (detail) => !!detail && typeof detail.step === "string" && Object.keys(detail).length === 1;

// Opens by itself only for a workspace nobody has set up: never started, and no company contact details saved yet (a
// company that filled Settings before setup existed is not walked through again).
export const needsSetup = (s) => !!s && !String(s.setup_done || "").trim()
  && !["company_address", "company_phone", "company_email"].some((k) => String(s[k] || "").trim());

// The sidebar's labels for the open checklist items.
export const STEP_NEED = CHECKLIST_LABELS;
// The old walk-through's step names, still used by callers and saved progress, and the sheet each now means.
const LEGACY = { pricing: "cost_data", pricing_method: "markups", proposals: "proposal", email: "", start: "company" };
const sheetFor = (step) => CHECKLIST_SHEET[step] || (isSheet(step) ? step : LEGACY[step]) || "";

export const tradesPicked = (st) => Array.isArray(st?.trades_in_scope) && st.trades_in_scope.some((t) => String(t || "").trim());
export const emailPossible = (mail) => Object.values(mail?.providers || {}).some((p) => p?.configured)
  || !!((mail?.mine || []).length || (mail?.shared || []).length);
export const marginToMarkup = m2k;
export const markupToMargin = k2m;

/** The checklist items still open, from the one setup model ([] once dismissed, or for a non-admin). */
export function loadSetupRemaining() {
  return api.companySetup().then((v) => {
    for (const it of v.checklist || []) if (AI_STEPS.includes(it.id)) AI_LINKS[it.id] = it.link || "/marketplace";
    return v.dismissed ? [] : v.open || [];
  }).catch(() => []);
}
/** Where an AI step of the checklist (sign in, card, index, run models) is done; null for a setup sheet's step. */
const AI_LINKS = {};
export const aiStepGo = (id, navigate) => {
  if (!AI_STEPS.includes(id)) return false;
  if (id === "ai_card") openAddCard("setup"); else navigate(AI_LINKS[id] || "/marketplace");
  return true;
};
/** Synchronous form kept for older callers: only what settings alone can tell (the trades), else nothing. */
export function setupRemaining(st) {
  return st && !tradesPicked(st) ? ["trades"] : [];
}

export default function CompanySetup({ onClose, draft = null, startAt = null }) {
  const nav = useNavigate();
  const loc = useLocation();
  const [from] = useState(loc.pathname);
  useEffect(() => {
    if (draft) stashAssistantDraft(draft);
    const sheet = startAt ? sheetFor(startAt) : draft ? "company" : "";
    if (startAt === "email") nav({ pathname: "/settings", search: "?section=more", hash: "company" });
    else nav(sheet ? `/setup/${sheet}` : "/setup");
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  // Close only once the page has moved, so nothing that waits for setup to close (the tour's offer) fires over it.
  useEffect(() => { if (loc.pathname !== from || loc.pathname.startsWith("/setup")) onClose?.(); }, [loc.pathname]);   // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

// Shown where a deferred setup step first matters; admins only; gone once done, or dismissed for now.
//   <SetupPrompt step="email" />
const PROMPT = {
  email: tx("Bid invites, addenda and vendor quotes can come straight into this Inbox once a mailbox is connected."),
  prices: "Your prices are not in the library yet, so estimate lines stay unpriced until they are.",
  samples: "Some estimate lines are priced from sample prices; a bid cannot be sent until they are replaced.",
  markups: "Your markups and tax are not set, so new estimates start from the defaults.",
  letterhead: "Your proposals print without a logo or address until the letterhead is set.",
};
export function SetupPrompt({ step, children = null }) {
  const { isManager } = useAuth() || {};
  const nav = useNavigate();
  const [need, setNeed] = useState(false);
  const id = { pricing: "prices", proposals: "letterhead", pricing_method: "markups" }[step] || step;
  useEffect(() => {
    if (!isManager) return undefined;
    let live = true;
    const load = () => (id === "email"
      ? api.mailboxes().catch(() => null)
        .then((mail) => live && setNeed(emailPossible(mail) && !((mail?.mine || []).length || (mail?.shared || []).length)))
      : loadSetupRemaining().then((open) => live && setNeed(open.includes(id)))).catch(() => {});
    load();
    window.addEventListener(SETUP_PROGRESS_EVENT, load);
    return () => { live = false; window.removeEventListener(SETUP_PROGRESS_EVENT, load); };
  }, [isManager, id]);
  if (!need) return null;
  const go = () => (id === "email" ? nav({ pathname: "/settings", search: "?section=more", hash: "company" }) : nav(`/setup/${sheetFor(id)}`));
  return (
    <Notice tone="info" onClose={() => setNeed(false)}>
      <span data-setup-prompt={step}>{children || PROMPT[id] || CHECKLIST_LABELS[id]}</span>{" "}
      <button type="button" className="ot-btn ot-btn-sm" onClick={go}>{tx("Set it up")}</button>
    </Notice>
  );
}
