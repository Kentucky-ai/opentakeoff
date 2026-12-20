// 04 Proposal (redesign v2 §4; one-layer rebuild 2026-10-31 — the owner: the project screens were "really messy").
// One navigation layer under the project head: a segmented control Compose · Send · Track (the Documents views'
// control), nothing stacked above or below it.
//   Compose — ONE scrolling form column, each section a compact titled block with its ○/● state at its title (who it
//             goes to, the project block with a plans-vs-project address conflict flagged, layout, inclusions,
//             exclusions and clarifications with open Questions offered as clarifications, warranty, addenda, company
//             and terms), beside the live preview scaled so its body text reads (≥ 10 px), with "Full preview".
//             Each block keeps its deep link (#proposal/compose/<block> scrolls to it).
//   Send    — the readiness list (blocking items fixed, every other item acknowledged on its own) and the estimator's
//             review on the left; on the right the download (Internal draft / Client copy), the email to the GC and
//             "I sent it from my own mail" — all through the same gate (POST /mark-submitted, audit S1).
//   Track   — Sent → client answer → Won / Lost, each send, the versions with their diff, and the files.
// Bid fields carry real labels and no sample text: an empty field looks empty (audit #26).
import { recordLabel } from "../../lib/revisionText.js";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router";
import { DraftInput, DraftSelect, DraftTextarea } from "./DraftField.jsx";
import { api } from "../../api.js";
import { Icon } from "../../brand/icons.jsx";
import { TemplatePick } from "../../components/LibraryPicker.jsx";
import { ExportMenu, OutputsPanel, useOutputActions } from "../../components/EstimateExports.jsx";
import EstimateVersions from "../../components/EstimateVersions.jsx";
import SendProposalPanel from "../../components/SendProposalPanel.jsx";
import EstimateReview from "../../components/EstimateReview.jsx";
import { ReadinessChecks } from "../../components/ReadinessPanel.jsx";
import Notice from "../../components/Notice.jsx";
import { Stamp, StatusMark } from "../../components/set/index.js";
import { confirmDialog, promptDialog } from "../../lib/dialogs.js";
import { downloadedMessage, fillFromPlansMessage, proposalExpiry } from "../../lib/clientReadiness.js";
import { formatDay, formatMoney } from "../../lib/displayFormat.js";
import ListMore from "../../components/ListMore.jsx";
import { toast } from "../../lib/toast.js";
import { plural } from "../../lib/vocabulary.js";
import { ackLine, namesRecord, withoutRecord } from "../../lib/addendaAck.js";
import { BidDayChecklist } from "../../components/AddendaExtras.jsx";
import { openForDraft, plansJobsite, readinessVerdict, sendAnywayText } from "../../lib/projectWorkspace.js";
import { isSample } from "../../lib/projectNext.js";
import { fillFromText } from "../../lib/proposalScope.js";
import { pendingSaves } from "../../lib/pendingSaves.js";
import "../../styles/outputs.css";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
import { templateName } from "../../lib/builtinNames.js";

const splitLines = (text) => String(text || "").split("\n").map((s) => s.trim()).filter(Boolean);
const CLAR = "Clarification: ";
const PAGE_W = 816, PAGE_H = 1056;   // a letter page at 96 dpi, as the proposal HTML lays itself out
const shortDate = (iso) => { const d = iso ? new Date(iso) : null; return d && !Number.isNaN(+d) ? d.toLocaleDateString(appLocale(), { month: "short", day: "numeric", year: "numeric" }) : ""; };

/** Per-field save state for blur-saved fields: Saving… / Saved / Not saved, shown beside the label. */
function useSaveMarks() {
  const [marks, setMarks] = useState({});
  const [reasons, setReasons] = useState({});   // why a save was refused, per field (W10 h: "Not saved" said no more)
  const timers = useRef({});
  useEffect(() => () => Object.values(timers.current).forEach(clearTimeout), []);
  const track = useCallback(async (key, work) => {
    clearTimeout(timers.current[key]);
    setMarks((m) => ({ ...m, [key]: "saving" }));
    let ok = false, why = "";
    try { ok = (await work()) !== false; } catch (e) { ok = false; why = e?.message || ""; }
    setMarks((m) => ({ ...m, [key]: ok ? "saved" : "error" }));
    setReasons((r) => ({ ...r, [key]: ok ? "" : why }));
    if (ok) timers.current[key] = setTimeout(() => setMarks((m) => ({ ...m, [key]: undefined })), 2500);
    return ok;
  }, []);
  return [marks, track, reasons];
}
function SaveMark({ state }) {
  if (!state) return null;
  const text = state === "saving" ? tx("Saving…") : state === "saved" ? tx("Saved") : tx("Not saved");
  return <span className={`save-mark${state === "saved" ? " is-saved" : state === "error" ? " is-error" : ""}`} role="status">{text}</span>;
}

// `template`: the project's pick, so a new pick reads that template's layout (W10 a: the old one's sections stayed)
function ProposalSections({ projectId, onChanged, template }) {
  const [view, setView] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { setErr(""); api.proposalLayout(projectId).then(setView).catch((e) => setErr(e.message)); }, [projectId, template]);
  async function save(body) {
    const before = view;
    setView((v) => (v && !body.reset ? { ...v, layout: { ...v.layout, ...(body.detail ? { detail: body.detail } : {}),
      sections: { ...v.layout.sections, ...(body.sections || {}) } } } : v));
    setBusy(true); setErr("");
    try { setView(await api.saveProposalLayout(projectId, body)); onChanged?.(); }
    catch (e) { setView(before); setErr(e.message); }
    finally { setBusy(false); }
  }
  if (err && !view) return <p className="pw-note" role="alert">{tx("The proposal sections could not load:")}{" "}{err}</p>;
  if (!view) return <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Loading the proposal sections…")}</div>;
  if (view.mode === "advanced") {
    return <p className="pw-note">“{templateName(view.template)}<Tx k={"” is written as template code, so its sections are set in the template itself (<0>Library › Proposal templates</0>). Pick a builder template above to switch sections here."} c={[<Link className="ot-link" to="/library?tab=proposal" />]} /></p>;
  }
  const lay = view.layout;
  return (
    <div className="pp-fields">
      <fieldset className="pp-toggles" disabled={busy}>
        <legend className="set-label">{tx("Sections the proposal prints")}</legend>
        {view.sections.map((s) => (
          <label key={s.key} className="pp-toggle" title={s.fixed ? tx("Every proposal states its price") : undefined}>
            <input type="checkbox" checked={!!lay.sections[s.key]} disabled={s.fixed} onChange={(e) => save({ sections: { [s.key]: e.target.checked } })} />{tx(s.label)}
          </label>
        ))}
      </fieldset>
      <label className="pp-field">{tx("Price detail the GC sees")}
        <select className="ot-input ot-input-sm" value={lay.detail} disabled={busy} onChange={(e) => save({ detail: e.target.value })}>
          {Object.entries(view.details).map(([k, label]) => <option key={k} value={k}>{tx(label)}</option>)}
        </select></label>
      {view.project_layout && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => save({ reset: true })}>{tx("Use the template's sections")}</button>}
      {err && <span className="save-mark is-error" role="alert">{err}</span>}
    </div>
  );
}

// The proposal as the server renders it (the same code as the download), re-read when the proposal changes.
function useProposalPreview(projectId, refreshKey) {
  const [state, setState] = useState({ html: "", document: "", loading: false, error: "" });
  const seq = useRef(0);
  const load = useCallback(async () => {
    const mine = ++seq.current;
    setState((s) => ({ ...s, loading: true, error: "" }));
    try {
      const out = await api.proposalPreview(projectId);
      if (mine === seq.current) setState({ html: out.html, document: out.document, loading: false, error: "" });
    } catch (e) { if (mine === seq.current) setState((s) => ({ ...s, loading: false, error: e.message || tx("The preview did not load.") })); }
  }, [projectId]);
  useEffect(() => { if (projectId) load(); }, [projectId, refreshKey, load]);
  return { ...state, reload: load };
}

// The page in the preview column: scaled to the column's width (at 1440 the body text renders ≈ 11 px, never below
// 10), as tall as the window allows, scrolled inside its own frame. Sticky under the project head.
function LivePreview({ preview, onFull }) {
  const box = useRef(null), wrap = useRef(null);
  const [size, setSize] = useState({ scale: 0.8, height: 640 });
  const [top, setTop] = useState(16);
  useLayoutEffect(() => {
    const el = wrap.current, head = document.querySelector(".ph");
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const measure = () => {
      setSize({ scale: Math.min(1, el.clientWidth / PAGE_W), height: el.clientHeight });
      setTop((head?.offsetHeight || 0) + 16);
    };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    if (head) ro.observe(head);
    measure();
    return () => ro.disconnect();
  }, []);
  const internal = preview.document === "internal-draft";
  return (
    <aside ref={box} className="pp-preview" data-guide="proposal-preview" style={{ "--pp-top": `${top}px` }} aria-label={tx("Live preview")}>
      <div className="pp-preview-bar">
        <span className="pp-preview-h">{tx("Preview")}</span>
        {preview.html && <span className={`pp-doc-kind${internal ? " is-internal" : ""}`}>{internal ? tx("Internal draft · open items") : tx("Client document")}</span>}
        <span className="pw-spacer" />
        <button type="button" className="ot-icon-btn" onClick={preview.reload} disabled={preview.loading} aria-label={tx("Refresh the preview")} title={tx("Refresh")}><Icon name="refresh" size={15} /></button>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onFull} disabled={!preview.html}><Icon name="external" size={14} />{tx("Full preview")}</button>
      </div>
      <div ref={wrap} className="pp-page-wrap">
        {preview.error && <Notice tone="danger">{preview.error}</Notice>}
        {preview.loading && !preview.html && <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Rendering the proposal…")}</div>}
        {preview.html && <iframe className="pp-page" title={tx("Proposal preview")} sandbox="" srcDoc={preview.html} aria-busy={preview.loading}
          style={{ width: PAGE_W, height: Math.max(PAGE_H, size.height / size.scale), transform: `scale(${size.scale})` }} />}
      </div>
    </aside>
  );
}

// The proposal at full size in a dialog (scaled down only when the window is narrower than the page).
function FullPreview({ preview, onClose }) {
  const box = useRef(null), back = useRef(null);
  const [scale, setScale] = useState(1);
  useEffect(() => {
    back.current = document.activeElement;
    const fit = () => setScale(Math.min(1, (window.innerWidth - 48) / PAGE_W));
    fit();
    window.addEventListener("resize", fit);
    box.current?.querySelector("button")?.focus();
    return () => { window.removeEventListener("resize", fit); back.current?.focus?.(); };
  }, []);
  const h = Math.round(window.innerHeight - 120);
  // portalled: the stage is a size container, which would otherwise hold a fixed overlay inside it
  return createPortal(
    <div className="ot-dialog-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={box} className="pp-full" role="dialog" aria-modal="true" aria-label={tx("Proposal preview")}
        onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } if (e.key === "Tab") { e.preventDefault(); box.current?.querySelector("button")?.focus(); } }}>
        <div className="pp-full-bar">
          <span className="pp-preview-h">{tx("Proposal preview")}</span>
          <span className={`pp-doc-kind${preview.document === "internal-draft" ? " is-internal" : ""}`}>{preview.document === "internal-draft" ? tx("Internal draft · open items") : tx("Client document")}</span>
          <span className="pw-spacer" />
          <button type="button" className="ot-btn ot-btn-sm" onClick={onClose}>{tx("Close")}</button>
        </div>
        <div className="pp-full-page" style={{ width: PAGE_W * scale, height: h }}>
          <iframe className="pp-page" title={tx("Proposal preview, full size")} sandbox="" srcDoc={preview.html}
            style={{ width: PAGE_W, height: h / scale, transform: `scale(${scale})` }} />
        </div>
      </div>
    </div>, document.body);
}

const OUTLINE = [
  ["recipient", tx("Recipient")], ["project", tx("Project")], ["layout", tx("Layout")], ["inclusions", tx("Inclusions")],
  ["exclusions", tx("Exclusions & clarifications")], ["warranty", tx("Warranty")], ["addenda", tx("Addenda")], ["company", tx("Company & terms")],
];
const STEPS = [["compose", tx("Compose")], ["send", tx("Send")], ["track", tx("Track")]];
// what a send attached, in words (backend/outbound_docs.py DOCUMENTS keys), never the key
const DOC_WORDS = { proposal_pdf: tx("Proposal"), estimate_xlsx: tx("Estimate spreadsheet"), bid_summary_pdf: tx("Bid summary"), bidsheet_xlsx: tx("Bid sheet") };

export default function ProposalStage({ id, project, model, priced, exportWithReadiness, fillProjectInfo, isManager = false, libState, onStatus, roster,
  saveList, saveProjectInfo, settings, gate, gateLoading, gateError, refreshGate, checks = [], rsum, onCheck, onOpenReadiness, questions = [], addenda = [],
  conflict, fromPlans, markSubmitted, markWon, markLost, marking, versions = [], exportVersion, exporting, crBusy, downloadConditionReport,
  shareReport, shareUrl, shareCopied, actionBusy, total, section = "", navTick, onGo, currency, acked = new Set(), onAck, downloadProposal, aiReady = false, canEdit = true }) {
  const outs = useOutputActions(id, exportWithReadiness);   // before any early return: a hook runs on every render
  const [marks, track, reasons] = useSaveMarks();
  const [previewKey, setPreviewKey] = useState(0);
  const [fillBusy, setFillBusy] = useState(false);
  const [draftBusy, setDraftBusy] = useState(false);
  const [full, setFull] = useState(false);
  const [step, setStep] = useState("compose");
  const [addLimit, setAddLimit] = useState(6);       // the addenda checklist: the newest few, the rest on request
  const [ackText, setAckText] = useState(false);     // the acknowledgement list as text, behind its own toggle
  const [sentLimit, setSentLimit] = useState(5);      // the newest sends; the rest on request
  const [clarLimit, setClarLimit] = useState(5);      // open questions offered as clarifications: the first few
  const preview = useProposalPreview(model ? id : null, previewKey);
  // the hash picks the step (#proposal/send, #proposal/track); a block (#proposal/compose/addenda) is scrolled to by the
  // workspace's section reveal, since every block of the form is on the page
  useEffect(() => {
    const [s] = String(section || "").split("/");
    if (["compose", "send", "track"].includes(s)) setStep(s);
  }, [section, navTick]);
  const sent = ["submitted", "won", "lost"].includes(project.status);
  // the tour's fictional sample is never recorded as sent, won or lost (the server refuses it too)
  const sample = isSample(project);
  const SAMPLE_WHY = tx("This is the fictional sample: it can't be recorded as sent, won or lost");
  useEffect(() => { if (sent && !section) setStep("track"); }, [sent]); // eslint-disable-line react-hooks/exhaustive-deps
  const settle = useRef(null);
  const changed = useCallback(() => {
    clearTimeout(settle.current);
    settle.current = setTimeout(() => { refreshGate?.(); setPreviewKey((n) => n + 1); }, 500);
  }, [refreshGate]);
  useEffect(() => () => clearTimeout(settle.current), []);
  // the full preview is the proposal as it renders now: rendered again on every open (W10 a: in the drawer, which has no
  // live column to refresh, Preview showed the template picked before)
  const openFull = () => { preview.reload(); setFull(true); };
  // the fields save as you type (live test #49: saved only on blur, the last field typed was lost when the panel
  // closed): each waits a moment after the last key, saves at once on blur, and every one still waiting is saved when
  // the panel closes or the page goes away (lib/pendingSaves.js)
  const saves = useRef(null);
  if (!saves.current) saves.current = pendingSaves();
  useEffect(() => {
    const s = saves.current, away = () => s.flushAll();
    window.addEventListener("pagehide", away);
    return () => { window.removeEventListener("pagehide", away); s.flushAll(); };
  }, []);
  const [inclFill, setInclFill] = useState(0);   // a fill restarts Inclusions on what it saved, even a list like the last
  const firstRev = useRef(true);
  useEffect(() => { if (firstRev.current) { firstRev.current = false; return; } changed(); }, [model?.rev, changed]);
  if (!model) return <div className="pw-empty-line"><span>{tx("Nothing priced to propose yet.")}</span><button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("estimate")}>{tx("Open the estimate")}</button></div>;

  const saveInfo = (field, next) => {
    if (String(project?.[field] ?? "") === next) return;
    return track(field, () => saveProjectInfo({ [field]: next }, { throws: true })).then((ok) => ok && changed());
  };
  const saveListText = (target, text) => {
    if (JSON.stringify(splitLines(text)) === JSON.stringify(model?.[target] || [])) return;
    return track(target, () => saveList(target, text)).then((ok) => ok && changed());
  };
  // onChange schedules the save, onBlur sends it now: spread on a field as {...typed(key, save)}
  const typed = (key, save) => ({
    onChange: (e) => { const v = e.target.value; saves.current.schedule(key, () => save(v)); },
    onBlur: () => saves.current.flush(key),
  });
  const info = (field) => typed(field, (v) => saveInfo(field, v));
  const listSave = (target) => typed(target, (v) => saveListText(target, v));
  // the inclusions field's text as it is now (a cleared or edited field may not be saved, or read back, yet)
  const inclField = () => (typeof document !== "undefined" ? document.getElementById("pp-incl") : null);
  async function fillFromScope() {
    // against the field's current text, never the list as last saved (lib/proposalScope.js fillFromText); a line an
    // earlier fill added for the takeoff's UNASSIGNED FLOOR holding tag goes, it never prints
    const el = inclField();
    const text = el ? el.value : (model?.inclusions || []).join("\n");
    const { list, add, unchanged, typed: was, unassigned, unnamed } = fillFromText(text, model, priced);
    const held = (unassigned ? " " + (unassigned === 1 ? tx("1 UNASSIGNED FLOOR area left out: assign it a finish on the takeoff (the client copy waits until you do).")
      : tx("{{n}} UNASSIGNED FLOOR areas left out: assign them a finish on the takeoff (the client copy waits until you do).", { n: unassigned })) : "")
      // a condition no item names is left out, never printed by its group's name ("General", "Doors"); the pre-flight says why
      + (unnamed.length ? " " + tx("Left out with no item to name them: {{tags}} (the pre-flight says why).", { tags: unnamed.slice(0, 6).join(", ") + (unnamed.length > 6 ? "…" : "") }) : "");
    if (unchanged) { saves.current.flush("inclusions"); toast.info(tx("Every scope item is already on the list.{{held}}", { held }), { key: "inclusions" }); return; }
    saves.current.cancel("inclusions");   // this save carries the field's own lines: a typed save still waiting is superseded
    const ok = await track("inclusions", () => saveList("inclusions", list.join("\n")));
    if (!ok) return;
    setInclFill((n) => n + 1);
    changed();
    toast.success(tx("Added {{length}} from the scope, each by its item and rooms; your own lines stay.{{held}}", { length: add.length, held }), { key: "inclusions",
      action: { label: tx("Undo"), onClick: () => track("inclusions", () => saveList("inclusions", was.join("\n"))).then(() => { setInclFill((n) => n + 1); changed(); }) } });
  }
  async function mergeStandards() {
    const merge = (cur, std) => [...new Set([...(cur || []), ...(std || [])])];
    if (settings?.standard_inclusions?.length) await track("inclusions", () => saveList("inclusions", merge(model.inclusions, settings.standard_inclusions).join("\n")));
    if (settings?.standard_exclusions?.length) await track("exclusions", () => saveList("exclusions", merge(model.exclusions, settings.standard_exclusions).join("\n")));
    changed();
  }
  async function fillFromPlans() {
    if (!fillProjectInfo) return;
    setFillBusy(true);
    try {
      const out = await fillProjectInfo();
      if (!out) return;   // the request failed: its error is shown, nothing is claimed
      const said = fillFromPlansMessage(out);   // judged against the fields as they are now (lib/clientReadiness.js)
      toast(said.text, { tone: said.tone, key: "fill-plans" });
      changed();
    } finally { setFillBusy(false); }
  }
  const field = (key, label, props = {}, help, wide = false) => {
    const fid = `pp-${key}`;
    const why = marks[key] === "error" ? reasons[key] : "";   // a refused save says why under its field
    return (
      <div className={`pp-field${wide ? " is-wide" : ""}`}>
        <label htmlFor={fid}>{label}<SaveMark state={marks[key]} /></label>
        <DraftInput id={fid} type="text" legacyKey={JSON.stringify(project[key] || "")} defaultValue={project[key] || ""} {...info(key)} className="ot-input ot-input-sm"
          aria-invalid={why ? true : undefined} {...props} />
        {why ? <span className="pp-missing" role="alert"><StatusMark status="needs" decorative size="sm" />{tx("Not saved: {{v1}}", { v1: why })}</span>
          : help && <small>{help}</small>}
      </div>
    );
  };
  const plansSay = (key) => {
    // the jobsite: only the plans' sure read that is no office's (plansJobsite), never an unlabeled cover address
    const hit = key === "address" ? plansJobsite(fromPlans, { sure: true }) : fromPlans?.found?.[key];
    if (!hit?.value || String(project[key] || "").trim().toUpperCase() === String(hit.value).trim().toUpperCase()) return null;
    return <span className="pp-plans">{tx("The plans state")}{" "}<b>{hit.value}</b>{hit.sheet ? ` (${hit.sheet.replace(/^.*#/, "p.")})` : ""}.{" "}
      <button type="button" className="ot-link" onClick={() => track(key, () => saveProjectInfo({ [key]: hit.value })).then((ok) => { if (ok) { changed(); toast.success(tx("Taken from the plans."), { key: "plans-take" }); } })}>{tx("Use what the plans say")}</button></span>;
  };
  const co = settings || {};
  const exclusions = model.exclusions || [];
  const openQ = (questions || []).filter((q) => q.status === "open");
  const clarified = new Set(exclusions.filter((x) => x.startsWith(CLAR)).map((x) => x.slice(CLAR.length).toLowerCase()));
  async function addClarification(q) {
    const carried = (q.options || []).find((o) => o.key === q.carried)?.label;
    const text = `${q.title}${carried ? " " + tx("— this bid assumes: {{carried}}", { carried }) : ""}`;
    const before = exclusions;
    const ok = await track("exclusions", () => saveList("exclusions", [...before, CLAR + text].join("\n")));
    if (ok) { changed(); toast.success(tx("Added as a clarification."), { key: "clar", action: { label: tx("Undo"), onClick: () => track("exclusions", () => saveList("exclusions", before.join("\n"))).then(changed) } }); }
  }
  // whole-token: "Addendum 1" never reads acknowledged because "Addendum 10" is (lib/addendaAck.js; research plan 0.2)
  const isAcked = (a) => (project.addenda || []).some((line) => namesRecord(line, a));
  async function ackAddendum(a, on) {
    // a recorded addendum is acknowledged by its record (the server writes "Addendum No. 1 dated <date>" once)
    const ok = a.id ? await track("addenda", () => api.acknowledgeAddendum(id, a.id, on).then(() => true))
      : await track("addenda", () => saveProjectInfo({ addenda: on ? [...(project.addenda || []), ackLine(a)] : withoutRecord(project.addenda, a) }));
    if (ok) changed();
  }
  // a block is ● when the proposal prints something deliberate for it — the company standards count (P2: Inclusions
  // and Exclusions read ○ although the company standards print)
  const filled = {
    recipient: !!(project.gc && project.gc_email), project: !!(project.address && !conflict), layout: true,
    inclusions: (model.inclusions || []).length > 0 || (co.standard_inclusions || []).length > 0,
    exclusions: exclusions.length > 0 || (co.standard_exclusions || []).length > 0, warranty: !!(project.warranty_override || co.warranty_text),
    addenda: !(addenda || []).some((a) => a.ack !== "not_required" && !isAcked(a)), company: !!co.terms_text,
  };

  // the workspace's one readiness list and its acknowledgements (shared with the pre-download dialog): every warning is
  // ticked on its own, never one click for every item (e2e 2026-10-31)
  const sendVerdict = readinessVerdict(checks, { acked, document: "send" });
  const blockers = sendVerdict.blocking, warnings = sendVerdict.warnings;
  const allAcked = !sendVerdict.unacked.length;
  const clientOk = readinessVerdict(checks, { acked, document: "proposal" }).clientAllowed && !gateError;
  async function recordSubmitted() {
    // open problems that were ticked still count: ask in the page, never record silently (and never block)
    const problems = allAcked ? warnings.length : 0;
    const ok = await confirmDialog({ title: problems ? sendAnywayText(problems) : tx("Record the bid as sent?"),
      body: tx("Use this when the proposal went out from your own mail. The bid is marked Submitted, the estimate locks as sent ({{v1}}), and a frozen version is kept to compare later revisions against.", { v1: total?.state === "priced" ? formatMoney(total.total, currency) : tx("the current figures") }),
      confirmLabel: problems ? tx("Send anyway") : tx("Record as sent"), cancelLabel: problems ? tx("Review") : tx("Cancel") });
    if (!ok) { if (problems) document.querySelector(".rc")?.scrollIntoView({ block: "center", behavior: "smooth" }); return; }
    try {
      await markSubmitted({ acknowledge_warnings: allAcked });
      toast.success(tx("Recorded as sent. The estimate is locked as sent."), { key: "bid-status", action: { label: tx("Track it"), onClick: () => setStep("track") } });
      setStep("track");
    } catch (e) {
      const d = e.detail || {};
      if (d.code === "not_ready" && isManager) {
        const reason = await promptDialog({ title: tx("Record it with open blocking items?"), label: tx("Why it went out anyway (kept on the project's record)"),
          body: tx("{{plural}} still block a client bid. As a company admin you can record it with a reason.", { plural: plural((d.blockers || []).length, "item") }), confirmLabel: tx("Record as sent") });
        if (reason === null) return;
        try { await markSubmitted({ acknowledge_warnings: true, override_reason: reason }); toast.success(tx("Recorded as sent, with your reason logged."), { key: "bid-status" }); setStep("track"); }
        catch (err) { toast.error(err.detail?.message || err.message, { key: "bid-status" }); }
        return;
      }
      toast.error(d.message || e.message, { key: "bid-status" });
      refreshGate?.();
    }
  }
  // the watermarked Internal draft is always allowed, so it downloads at once; the client copy goes through the gate
  async function downloadInternal() {
    const open = openForDraft([...blockers, ...sendVerdict.unacked]);
    setDraftBusy(true);
    try {
      let out;
      try { out = await api.exportProposal(id, "pdf", { draft: true, open }); }
      catch (e) { if (e.status !== 503) throw e; out = await api.exportProposalHtml(id, { draft: true, open }); }
      toast(downloadedMessage("proposal", { internal: true, name: out?.name }), { tone: "warn", key: "readiness" });
    } catch (e) { toast.error(e.message || tx("The download failed."), { key: "readiness" }); }
    finally { setDraftBusy(false); }
  }

  const blockHead = (k, label, act) => (
    <div className="pp-block-head">
      <StatusMark status={filled[k] ? "done" : k === "project" && conflict ? "needs" : "none"} label={label} size="sm" />
      <h3 id={`pp-h-${k}`} className="pp-block-h">{label}</h3>
      {act && <div className="pp-block-act">{act}</div>}
    </div>
  );
  const acts = {
    project: <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={fillBusy} onClick={fillFromPlans}
      title={tx("Read the address, architect, owner and plan date off the cover sheet and title blocks. Only empty fields; what you typed wins.")}>{fillBusy ? tx("Filling…") : tx("Fill from the plans")}</button>,
    inclusions: <>
      <button type="button" onClick={fillFromScope} className="ot-btn ot-btn-sm ot-btn-ghost" title={tx("Add the live scope items not on the list yet; your own lines stay")}>{tx("Fill from the scope")}</button>
      <button type="button" onClick={mergeStandards} disabled={!settings || (!settings.standard_inclusions?.length && !settings.standard_exclusions?.length)} className="ot-btn ot-btn-sm ot-btn-ghost"
        title={tx("Merge the company's standard inclusion and exclusion language (never overwrites what is typed)")}>{tx("Add company standards")}</button>
    </>,
    company: <Link className="ot-btn ot-btn-sm ot-btn-ghost" to="/library#company">{tx("Edit company profile")}</Link>,
  };
  const blocks = {
    recipient: <div className="pp-grid">
      {field("gc", tx("General contractor"), { autoComplete: "organization" })}
      {field("gc_attn", tx("Attention"))}
      {field("gc_email", tx("GC email"), { type: "email", autoComplete: "email", placeholder: tx("Proposal and RFIs go here") })}
      {field("gc_phone", tx("GC phone"), { type: "tel" })}
      {field("gc_address", tx("GC address"), {}, null, true)}
      <div className="pp-field is-wide"><label htmlFor="pp-estimator">{tx("Submitted by")}<SaveMark state={marks.estimator} /></label>
        <DraftSelect id="pp-estimator" value={project.estimator || ""} onChange={(e) => { const v = e.target.value; track("estimator", () => saveProjectInfo({ estimator: v })).then((ok) => ok && changed()); }} className="ot-input ot-input-sm">
          <option value="">{tx("Company representative")}{co.company_contact ? ` · ${co.company_contact}` : ""}</option>
          {(roster || []).map((u) => <option key={u.name} value={u.name}>{u.name}</option>)}
        </DraftSelect></div>
    </div>,
    project: <>
      {conflict && <div className="pp-conflict" role="alert"><StatusMark status="needs" decorative /><div><b>{tx("The plans and this project disagree on where the job is.")}</b><span>{conflict.message}</span></div></div>}
      <div className="pp-grid">
        {field("address", tx("Jobsite address"), { autoComplete: "street-address" }, null, true)}
        {/* the jobsite address the proposal prints when none is typed: from the plans, and said so here (plain on the PDF) */}
        {!String(project.address || "").trim() && plansJobsite(fromPlans, { sure: true })
          ? <p className="pp-plans-note is-wide"><StatusMark status="progress" decorative size="sm" />
              <span><Tx k={"From the plans<0/>: the proposal prints <1/> until you type an address."} c={[fromPlans.found.address.sheet ? ` (${fromPlans.found.address.sheet.replace(/^.*#/, "p.")})` : "", <b>{fromPlans.found.address.value}</b>]} />{" "}
                <button type="button" className="ot-link" onClick={() => track("address", () => saveProjectInfo({ address: fromPlans.found.address.value })).then((ok) => { if (ok) { changed(); toast.success(tx("Taken from the plans."), { key: "plans-take" }); } })}>{tx("Use it as the address")}</button></span></p>
          : plansSay("address") && <div className="is-wide">{plansSay("address")}</div>}
        <div>{field("architect", tx("Architect"))}{plansSay("architect")}</div>
        <div>{field("building_owner", tx("Building owner"))}{plansSay("building_owner")}</div>
        {field("plan_date", tx("Date of the plans"), { placeholder: tx("As printed on the drawings") })}
        {(() => { const exp = proposalExpiry(project, settings);   // never before the bid is due (lib/clientReadiness.js, live test #63)
          // a date already past is kept as typed and said so (W10 g: accepted with no word)
          return field("bid_expiration_date", tx("Proposal expires"), { type: "date" }, exp.past
            ? <span className="pp-missing" role="status"><StatusMark status="needs" decorative size="sm" />{tx("This date has passed: the proposal would already have expired. Set a later date.")}</span>
            : exp.beforeDue
            ? <span className="pp-missing" role="status"><StatusMark status="needs" decorative size="sm" />{tx("This is before the bid is due ({{due}}): the offer would lapse before the GC opens it.", { due: formatDay(project.bid_due_date) || project.bid_due_date })}</span>
            : tx("Blank: {{date}}, the bid due date plus the company's {{days}} days", { date: formatDay(exp.date) || exp.date, days: Math.round(Number(settings?.proposal_valid_days) || 30) })); })()}
      </div>
    </>,
    layout: <>
      <div className="pp-picks"><TemplatePick kind="proposal" label={tx("Proposal template")} state={libState} onPicked={changed} /><TemplatePick kind="bidsheet" label={tx("Bid sheet template")} state={libState} /></div>
      <ProposalSections projectId={id} onChanged={changed} template={libState?.choice?.choice?.proposal} />
    </>,
    inclusions: <div className="pp-field"><label htmlFor="pp-incl">{tx("One per line")}<SaveMark state={marks.inclusions} /></label>
      <DraftTextarea id="pp-incl" data-activity-kind="model_setting" data-activity-id="inclusions" legacyKey={`incl-${inclFill}-${(model.inclusions || []).join("|")}`} defaultValue={(model.inclusions || []).join("\n")} {...listSave("inclusions")} className="ot-input" rows={6} />
      <small>{(settings?.standard_inclusions || []).length ? tx("Blank prints your {{plural}}.", { plural: plural(settings.standard_inclusions.length, "company standard") }) : tx("Blank lists the priced scope.")}</small></div>,
    exclusions: <>
      <div className="pp-field"><label htmlFor="pp-excl">{tx("One per line · “Clarification:” states an assumption")}<SaveMark state={marks.exclusions} /></label>
        <DraftTextarea id="pp-excl" data-activity-kind="model_setting" data-activity-id="exclusions" legacyKey={`excl-${exclusions.join("|")}`} defaultValue={exclusions.join("\n")} {...listSave("exclusions")} className="ot-input" rows={6} />
        <small>{(co.standard_exclusions || []).length ? tx("Blank prints your {{plural}}.", { plural: plural(co.standard_exclusions.length, "company standard") }) : tx("Blank prints none.")}</small></div>
      {openQ.length > 0 && <div className="pp-clar">
        <p className="pp-sub">{tx("Open questions ·")}{" "}{openQ.length}</p>
        <ul>{openQ.slice(0, clarLimit).map((q) => {
          const done = [...clarified].some((c) => c.startsWith(String(q.title).toLowerCase()));
          const carrying = (q.options || []).find((o) => o.key === q.carried)?.label;
          return <li key={q.id}><span>{q.title}{carrying && <small>{tx("Carrying:")}{" "}{carrying}</small>}</span>
            {done ? <span className="pp-added"><StatusMark status="done" decorative size="sm" />{tx("Added")}</span> : <button type="button" className="ot-btn ot-btn-sm" onClick={() => addClarification(q)}>{tx("Add as clarification")}</button>}</li>;
        })}</ul>
        <ListMore shown={Math.min(clarLimit, openQ.length)} total={openQ.length} page={10} onLimit={setClarLimit} noun={tx("open questions")} />
      </div>}
    </>,
    warranty: <div className="pp-field"><label htmlFor="pp-warranty">{tx("For this project")}<SaveMark state={marks.warranty_override} /></label>
      <DraftTextarea id="pp-warranty" legacyKey={JSON.stringify(project.warranty_override || "")} defaultValue={project.warranty_override || ""} {...info("warranty_override")} className="ot-input" rows={3} />
      <small>{co.warranty_text ? tx("Blank prints the company standard warranty.") : tx("Blank prints no warranty: the company has none on file.")}</small></div>,
    addenda: <>
      <BidDayChecklist projectId={id} bidDue={project.bid_due_date || ""} onGo={onGo}
        version={JSON.stringify([(project.addenda || []).length, (addenda || []).map((a) => [a.id, a.ack, a.next_step])])} />
      {(addenda || []).length > 0
        ? <><ul className="pp-addenda">{[...addenda].reverse().slice(0, addLimit).map((a) => <li key={a.id || a.label}>
            <label><input type="checkbox" checked={isAcked(a)} onChange={(e) => ackAddendum(a, e.target.checked)} />{recordLabel(a)}{a.date ? <small>{tx("issued")}{" "}{formatDay(a.date) || a.date}</small> : null}</label></li>)}</ul>
          <ListMore shown={Math.min(addLimit, addenda.length)} total={addenda.length} page={10} onLimit={setAddLimit} noun={tx("addenda, newest first")} /></>
        : <p className="pp-none">{tx("None recorded ·")}{" "}<button type="button" className="ot-link" onClick={() => onGo("documents", "addenda")}>{tx("Record one under Documents")}</button></p>}
      {(addenda || []).length > 0 && !ackText ? <button type="button" className="ot-link" aria-expanded={false} onClick={() => setAckText(true)}>{tx("Edit the acknowledged list as text…")}</button> :
      <div className="pp-field"><label htmlFor="pp-addenda">{tx("Acknowledged · one per line")}<SaveMark state={marks.addenda} /></label>
        <DraftTextarea id="pp-addenda" legacyKey={JSON.stringify((project.addenda || []).join("\n"))} defaultValue={(project.addenda || []).join("\n")} className="ot-input" rows={2}
          {...typed("addenda", (text) => { const next = splitLines(text); if (JSON.stringify(next) === JSON.stringify(project.addenda || [])) return; return track("addenda", () => saveProjectInfo({ addenda: next })).then((ok) => ok && changed()); })} /></div>}
    </>,
    // printed on every bid and edited once for the company: what this bid will print, in one ruled list
    company: <dl className="pp-facts">
      <dt>{tx("Company")}</dt><dd>{co.company_name || <span className="pp-missing">{tx("Not set")}</span>}</dd>
      <dt>{tx("Terms")}</dt><dd>{co.terms_text ? tx("Set") : <span className="pp-missing"><StatusMark status="needs" decorative size="sm" />{tx("Not set")}</span>}</dd>
      <dt>{tx("Warranty")}</dt><dd>{co.warranty_text ? tx("Set") : tx("None")}</dd>
      <dt>{tx("Standard lists")}</dt><dd>{plural((co.standard_inclusions || []).length, "inclusion")} · {plural((co.standard_exclusions || []).length, "exclusion")}</dd>
    </dl>,
  };

  const sentHistory = (project.proposal_sent || []).slice().reverse();
  return (
    <div className="pp" data-step={step}>
      <div className="ds-bar pp-bar" data-tour="proposal-views">
        <div className="ds-views" role="tablist" aria-label={tx("Proposal")}>
          {STEPS.map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={step === k} className="ds-view" onClick={() => onGo("proposal", k)}>
              {label}
              {k === "send" && !sent && blockers.length > 0 && <StatusMark status="needs" count={blockers.length} size="sm" label={tx("Blocking")} />}
              {k === "track" && sent && <StatusMark status="done" size="sm" label={tx("Sent")} />}
            </button>
          ))}
        </div>
        <div className="ds-tools">
          {step === "compose" && <>
            <button type="button" className="ot-btn ot-btn-sm pp-full-btn" onClick={openFull} disabled={!preview.html}><Icon name="external" size={14} />{tx("Preview")}</button>
            <button type="button" className="ot-btn ot-btn-sm" data-testid="compose-download-pdf" data-guide="proposal-download" onClick={() => outs.proposal("pdf")} disabled={!!outs.busy}
              title={tx("The proposal as the GC will read it. With open items it downloads as an Internal draft.")}><Icon name="download" size={14} />{outs.busy === "proposal-pdf" ? tx("Building…") : tx("Download PDF")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("proposal", "send")}>{tx("Continue to Send")}<Icon name="arrowRight" size={14} /></button>
          </>}
          {step === "send" && <button type="button" className="ot-btn ot-btn-sm" onClick={refreshGate} disabled={gateLoading}><Icon name="refresh" size={14} />{gateLoading ? tx("Checking…") : tx("Check again")}</button>}
          {step === "track" && !sent && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("proposal", "send")}>{tx("Go to Send")}<Icon name="arrowRight" size={14} /></button>}
          <ExportMenu projectId={id} exportWithReadiness={exportWithReadiness} onMore={() => { onGo("proposal", "track"); requestAnimationFrame(() => document.getElementById("bid-outputs")?.scrollIntoView({ block: "start" })); }} />
        </div>
      </div>

      {step === "compose" && (
        <div className="pp-compose" data-section="compose">
          <div className="pp-form">
            {OUTLINE.map(([k, label]) => (
              <section key={k} className="pp-block" data-section={`compose/${k}`} data-guide={k === "inclusions" ? "proposal-inclusions" : undefined} aria-labelledby={`pp-h-${k}`}>
                {blockHead(k, label, acts[k])}
                {blocks[k]}
              </section>
            ))}
          </div>
          <LivePreview preview={preview} onFull={openFull} />
        </div>
      )}

      {step === "send" && (
        <div className="pp-send" data-section="send">
          {sent && <p className="pp-sentnote"><StatusMark status="done" decorative size="sm" /><Tx k={"Sent (<0/>). Sending again sends a revision; Track keeps every version."} c={[project.status]} /></p>}
          <div className="pp-cols">
            <div className="pp-col-main">
              <section className="pp-block" data-section="gate" aria-labelledby="pp-h-gate">
                <div className="pp-block-head"><h3 id="pp-h-gate" className="pp-block-h">{tx("Readiness")}</h3></div>{/* the head shows N of M already (e2e4) */}
                {gateError && <Notice tone="warn"><Tx k={"The readiness check did not load (<0/>). Client documents stay internal drafts until it does."} c={[gateError]} /></Notice>}
                <ReadinessChecks checks={checks} acked={acked} onAck={onAck} onCheck={onCheck} projectId={id} />
              </section>
              {/* the estimator's own review — the optional AI source review and the sign-off — happens where the bid goes out */}
              <section className="pp-block" data-section="review" aria-label={tx("Your review")}>
                <EstimateReview projectId={id} revision={`${model.rev}|${priced?.costbook_revision}|${priced?.totals?.bid_total}|${project.status}`} canEdit={canEdit}
                  aiReady={aiReady} showChecks={false} />
              </section>
            </div>
            <div className="pp-col-side">
              <section className="pp-block" data-section="download" aria-labelledby="pp-h-download">
                <div className="pp-block-head"><h3 id="pp-h-download" className="pp-block-h">{tx("Download")}</h3></div>
                <div className="pp-dl">
                  <button type="button" className="ot-btn ot-btn-sm" disabled={draftBusy} onClick={downloadInternal} title={tx("A watermarked copy for your team, listing the open items")}>
                    <Icon name="document" size={14} />{draftBusy ? tx("Building…") : tx("Internal draft")}</button>
                  <button type="button" className="ot-btn ot-btn-sm" disabled={!clientOk || gateLoading} onClick={() => downloadProposal({ directWhenReady: true })}
                    title={clientOk ? tx("The proposal as the client receives it") : blockers.length ? tx("Fix {{plural}} first", { plural: plural(blockers.length, "blocking item") }) : tx("Acknowledge the open items first")}>
                    <Icon name="document" size={14} />{tx("Client copy")}</button>
                </div>
                {!clientOk && <p className="pp-hint">{tx("Client copy after")}{" "}{blockers.length ? plural(blockers.length, "blocking fix", "blocking fixes") : `${plural(sendVerdict.unacked.length, "acknowledgement")}`}.</p>}
              </section>
              <section className="pp-block" data-section="email" aria-label={tx("Email")}>
                <SendProposalPanel key={`send-${id}`} compact project={project} gate={gate} gateLoading={gateLoading} gateError={gateError}
                  onRefreshGate={refreshGate} isAdmin={isManager} onStatus={onStatus} onMarkSubmitted={recordSubmitted} hideMarkSubmitted
                  blocking={blockers.length} openProblems={allAcked ? warnings.length : 0}
                  onReview={() => document.querySelector(".rc")?.scrollIntoView({ block: "center", behavior: "smooth" })} onOpenFiles={() => onGo("proposal", "track/exports")} onDownload={downloadProposal}
                  acknowledgeNeeded={!allAcked ? tx("Acknowledge the {{plural}} first.", { plural: plural(sendVerdict.unacked.length, "item") }) : ""} />
              </section>
              {!sent && <section className="pp-block" data-section="sent-it" aria-labelledby="pp-h-sentit">
                <div className="pp-block-head"><h3 id="pp-h-sentit" className="pp-block-h">{tx("Sent it from your own mail?")}</h3></div>
                <button type="button" className="ot-btn ot-btn-sm" disabled={sample || actionBusy || (!!blockers.length && !isManager) || !allAcked} onClick={recordSubmitted}
                  title={sample ? SAMPLE_WHY : blockers.length && !isManager ? tx("Blocking items are open: fix them, or ask a company admin") : !allAcked ? tx("Acknowledge the open items first") : tx("Locks the estimate as sent; later changes are tracked against it")}>{tx("Record the bid as sent…")}</button>
                {sample && <p className="pp-hint">{tx("This is the fictional sample: it can't be recorded as sent.")}</p>}
                {!sample && (blockers.length > 0 || !allAcked) && <p className="pp-hint">{blockers.length ? (isManager ? tx("{{plural}} open: you can record it with a logged reason.", { plural: plural(blockers.length, "blocking item") }) : tx("{{plural}} open: fix them, or ask a company admin.", { plural: plural(blockers.length, "blocking item") })) : tx("Acknowledge the {{plural}} first.", { plural: plural(sendVerdict.unacked.length, "item") })}</p>}
              </section>}
            </div>
          </div>
        </div>
      )}

      {step === "track" && (
        <div className="pp-track" data-section="track">
          <div className="pp-cols">
            <div className="pp-col-main">
              <section className="pp-block" data-section="status" aria-labelledby="pp-h-status">
                <div className="pp-block-head"><h3 id="pp-h-status" className="pp-block-h">{tx("Status")}</h3>
                  <div className="pp-block-act">
                    {sent && project.status !== "won" && <button type="button" className="ot-btn ot-btn-sm" disabled={sample || actionBusy || marking} title={sample ? SAMPLE_WHY : undefined} onClick={markWon}>{marking ? tx("Saving…") : tx("Mark won…")}</button>}
                    {sent && project.status !== "lost" && project.status !== "won" && <button type="button" className="ot-btn ot-btn-sm" disabled={sample || actionBusy || marking} title={sample ? SAMPLE_WHY : undefined} onClick={markLost}>{tx("Mark lost…")}</button>}
                    {/* a result recorded by mistake goes back to sent (the bid keeps its one freeze: main.py set_project_status) */}
                    {["won", "lost"].includes(project.status) && onStatus && canEdit && <button type="button" className="ot-btn ot-btn-sm" data-testid="back-to-sent" disabled={actionBusy || marking}
                      onClick={async () => {
                        const ok = await confirmDialog({ title: tx("Take back the result?"), confirmLabel: tx("Back to sent"),
                          body: project.status === "won" ? tx("The bid goes back to waiting for the GC's answer. The recorded award is set aside; mark it won again to record it.") : tx("The bid goes back to waiting for the GC's answer. The lost reason is set aside.") });
                        if (!ok) return;
                        try { await onStatus("submitted"); toast.info(tx("Back to sent."), { key: "bid-status" }); } catch (e) { toast.error(e.message, { key: "bid-status" }); }
                      }}>{tx("Back to sent")}</button>}
                  </div></div>
                <ol className="pp-timeline">
                  <li data-done={sent ? "" : undefined}><StatusMark status={sent ? "done" : "none"} decorative /><b>{tx("Sent")}</b><span>{sent ? `${(project.proposal_sent || []).length ? plural((project.proposal_sent || []).length, "send") : tx("Recorded as sent")}${project.submission_check?.override ? " " + tx("· with open items, reason logged") : ""}` : tx("Not sent yet")}</span>
                    {sent && <Stamp kind="sent" size="sm" />}</li>
                  <li data-done={project.acceptance?.accepted ? "" : undefined}><StatusMark status={project.acceptance?.accepted ? "done" : "none"} decorative /><b>{tx("Client answer")}</b>
                    <span>{project.acceptance?.accepted ? tx("Accepted online by {{name}} on {{date}}", { name: project.acceptance.accepted.name, date: project.acceptance.accepted.date }) : sent ? tx("Waiting for the client") : tx("After the bid goes out")}</span></li>
                  <li data-done={["won", "lost"].includes(project.status) ? "" : undefined}><StatusMark status={["won", "lost"].includes(project.status) ? "done" : "none"} decorative /><b>{tx("Result")}</b>
                    <span>{project.status === "won" ? tx("Won{{v1}}", { v1: project.award?.total != null ? ` · ${formatMoney(project.award.total, currency)}` : "" }) : project.status === "lost" ? tx("Lost{{v1}}", { v1: project.bid_result?.note ? ` · ${project.bid_result.note}` : "" }) : sent ? tx("Not decided") : tx("Won or lost follows a sent bid")}</span>
                    {project.status === "won" && <Stamp kind="won" size="sm" />}{project.status === "lost" && <Stamp kind="lost" size="sm" />}</li>
                </ol>
                {sentHistory.length > 0 && <table className="set-table pp-sent" data-density="compact"><thead><tr><th scope="col">{tx("Sent")}</th><th scope="col">{tx("To")}</th><th scope="col">{tx("Documents")}</th><th scope="col">{tx("Bid")}</th></tr></thead>
                  <tbody>{sentHistory.slice(0, sentLimit).map((h, i) => <tr key={i}><td>{shortDate(h.at) || formatDay(h.at) || tx("Earlier")}</td><td>{[].concat(h.to || []).join(", ")}</td>
                    <td data-muted="">{[].concat(h.documents || []).map((k) => DOC_WORDS[k] || k).join(", ")}{h.drafted ? " · " + tx("drafted") : ""}</td><td data-code="">{h.bid_number ? `#${h.bid_number}` : ""}</td></tr>)}</tbody></table>}
                <ListMore shown={Math.min(sentLimit, sentHistory.length)} total={sentHistory.length} page={10} onLimit={setSentLimit} noun={tx("sends, newest first")} />
              </section>
              <section className="pp-block" data-section="versions" aria-label={tx("Versions")}>
                <EstimateVersions bare projectId={id} currency={currency} revision={`${versions.length}|${project.status}|${model.rev}`} onSaveVersion={exportVersion} saving={exporting} />
              </section>
            </div>
            <div className="pp-col-side">
              <section className="pp-block" data-section="exports" aria-labelledby="pp-h-files">
                <div className="pp-block-head"><h3 id="pp-h-files" className="pp-block-h">{tx("Files")}</h3></div>
                <OutputsPanel bare projectId={id} isManager={isManager} exportWithReadiness={exportWithReadiness}
                  extra={<>
                    <li><span>{tx("Condition report")}</span><button type="button" className="ot-btn ot-btn-sm" onClick={downloadConditionReport} disabled={crBusy} title={tx("Every condition's material, supporting materials and labor — quantities only, no pricing")}>{crBusy ? tx("Building…") : "XLSX"}</button></li>
                    <li><span>{tx("Scope report link")}</span><button type="button" className="ot-btn ot-btn-sm" onClick={shareReport} title={tx("A read-only scope report for the GC — scope gaps, open RFIs and exclusions; nothing internal")}>{shareCopied ? tx("Link copied") : tx("Copy link")}</button></li>
                  </>} />
                {shareUrl && <a className="ot-link pp-share" href={shareUrl} target="_blank" rel="noreferrer">{shareUrl}</a>}
              </section>
            </div>
          </div>
        </div>
      )}
      {full && preview.html && <FullPreview preview={preview} onClose={() => setFull(false)} />}
    </div>
  );
}
