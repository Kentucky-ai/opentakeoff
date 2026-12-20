// AddendaPanel — revisions P0: addenda as records, page-level sheet lineage.
//
// Record an uploaded addendum / ASI / bulletin (number, dates, description, the files it delivered) — free: no
// account, no Plan Indexer. The estimator pairs each page with the earlier sheet it replaces (SheetLinkPicker, two
// columns with page thumbnails) or marks it a new sheet; a sheet no page replaces is unchanged. With the Plan Indexer,
// Auto-match sheets reads every page's sheet number and pre-fills the links (renamed files included): auto-links need
// corroboration and arrive UNCONFIRMED for the person to review. Without it that one button shows the locked card and
// nothing else changes. Recording banks a "Before <addendum>" snapshot in Revisions first.
//
// Shapes stay on their original page and keep counting until manually re-traced.
// Each record banks an estimate baseline; its money, acknowledgement and change order live in AddendumMoney.jsx.
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { api } from "../api.js";
import { formatDay } from "../lib/displayFormat.js";
import ListMore from "./ListMore.jsx";
import { parseSheetKey } from "../lib/sheets.js";
import { DropZone } from "../pages/project/shared.jsx";
import SlipSheetDialog from "./SlipSheetDialog.jsx";
import SheetLinkPicker from "./SheetLinkPicker.jsx";
import AddendumMoney, { ADDENDA_CHANGED, AddendaMoneySummary } from "./AddendumMoney.jsx";
import { AddendumAiCard, StagedAddenda } from "./AddendumAiTools.jsx";
import AddendumCompareReport from "./AddendumCompareReport.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { AUTO_MATCH_NOTE, suggestedPairs } from "../lib/sheetLinkPicker.js";
import AddendumItems, { AddendumProgress } from "./AddendumItems.jsx";
import AddendumSchedules from "./AddendumSchedules.jsx";
import { ChangeRequestList } from "./AddendaExtras.jsx";
import { PREFILL_EVENT, announceRevision, beforeLabel, guessFromName, loadForm, offeredFiles, recordBlocker, saveForm, takePrefill } from "../lib/revisionIntake.js";
import "../styles/project.css";
import { tx } from "../i18n/index.js";
import { kindWord, matchByText, recordLabel, recordPagesText, removedText, snapshotName } from "../lib/revisionText.js";
import { reasonText } from "../lib/slipSheetText.js";
import { Tx } from "../i18n/Tx.jsx";

const KINDS = ["addendum", "asi", "bulletin", "sketch", "revision", "other"];
// Bounded (owner, 2026-10-31: pages must not grow without end): the newest records first, five at a time; each record
// lists its first pages, the rest on request; the files to pick for a new record, ten at a time.
const RECORDS_PAGE = 5, PAGES_PAGE = 12, FILES_PAGE = 10;
// read at render, so the words follow the language picked after this module loaded (B37)
const STATUS = {
  linked: { label: () => tx("linked"), color: "var(--cobalt)" },
  suggested: { label: () => tx("suggested"), color: "var(--c-warning)" },
  ambiguous: { label: () => tx("ambiguous"), color: "var(--c-warning)" },
  new: { label: () => tx("new sheet"), color: "var(--c-positive)" },
  unread: { label: () => tx("not paired yet"), color: "var(--c-warning)" },
  unlinked: { label: () => tx("supersedes nothing"), color: "var(--ink-muted)" },
  document: { label: () => tx("document"), color: "var(--ink-muted)" },
  attached: { label: () => tx("attached (sketch)"), color: "var(--ink-muted)" },
};
const EMPTY_FORM = { kind: "addendum", number: "", label: "", date: "", received: "", description: "", files: [] };

// "Regal-Providence-14-Div9-DIET.pdf#12" → "Regal-Provid…14-Div9-DIET p.12"
// (the full key rides the title attribute wherever this is shown)
/** "A2.1 clinic_bid_set p.3": a page with the number the record lineage knows (a superseded bid page too), for the
 *  Slip-sheet's result lines (verify-a H02 replay: "from clinic_bid_set p.2" named no sheet). */
export function numberedPageLabel(lineage, sheetId) {
  const no = lineage?.[sheetId]?.sheet_no || lineage?.[String(sheetId || "").replace(/#1$/, "")]?.sheet_no;
  return no ? `${no} ${pageLabel(sheetId)}` : pageLabel(sheetId);
}

export function pageLabel(sheetId) {
  const { file, page } = parseSheetKey(sheetId || "");
  let stem = file.replace(/\.pdf$/i, "");
  if (stem.length > 46) stem = `${stem.slice(0, 16)}…${stem.slice(-28)}`;
  return `${stem} p.${page || 1}`;
}

// the record's pages paired with an earlier sheet, in page order: what Compare and the carry work on
const linkedPairs = (rec) => (rec?.pages || []).filter((p) => p.status === "linked" && p.revises);
const cmpNo = (a, b) => String(a || "~").localeCompare(String(b || "~"), undefined, { numeric: true });

export default function AddendaPanel({ projectId, onClose, onOpenSheets, onCompare, onLineage, onUploaded, embedded = false, readOnly = false, filesVersion = "" }) {
  // Esc closes the canvas's Addenda overlay (retest G9), like every other panel over the drawing; not while typing in it,
  // not while a dialog of its own is open (that dialog takes the Escape), and not when it is a block in the Documents page.
  // One listener per mount, reading onClose through a ref, so a re-render mid-dispatch cannot drop it.
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    if (embedded) return undefined;
    const key = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (e.target?.closest?.("input, textarea, select, [contenteditable='true'], [role=dialog]")) return;
      if (document.querySelector("[role=dialog][aria-modal='true']")) return;
      closeRef.current?.();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [embedded]);
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  // the form survives a reload in this browser, ticks included (B25: a reload lost the tick and left Record greyed)
  const [form, setFormState] = useState(() => ({ ...EMPTY_FORM, ...(loadForm(projectId) || {}) }));
  const setForm = (next) => setFormState((cur) => { const v = typeof next === "function" ? next(cur) : next; saveForm(projectId, v); return v; });
  const [picks, setPicks] = useState({});           // sheet_id -> chosen link target
  const [hideDocs, setHideDocs] = useState(true);
  const [slip, setSlip] = useState(null);             // files of the record being slip-sheeted (revisions P1)
  const [confirmDel, setConfirmDel] = useState("");
  const [upMsg, setUpMsg] = useState("");
  const [recLimit, setRecLimit] = useState(RECORDS_PAGE);
  const [openRecs, setOpenRecs] = useState(() => new Set());
  const [fileLimit, setFileLimit] = useState(FILES_PAGE);
  const [autoLocked, setAutoLocked] = useState(null);   // {id, detail}: Auto-match sheets answered 402 (no Plan Indexer)
  const [undoMsg, setUndoMsg] = useState("");
  const [slipChecking, setSlipChecking] = useState(false);   // the pre-carry alignment check is running
  const [carryWarn, setCarryWarn] = useState(null);   // {id, files, pairs}: pairs that may be misaligned, asked before a carry (plan 1.4)
  const [errRec, setErrRec] = useState("");          // the record whose pairing was refused: its message shows there (B51)
  useEffect(() => { if (errRec) document.querySelector(`[data-addendum="${CSS.escape(errRec)}"] [data-record-error]`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [errRec, err]);

  const adopt = (r) => { setData(r); onLineage?.(r.lineage || {}); };
  // the records changed (recorded, removed, files added): the parent re-reads the project, and every sub quote's
  // "Addenda included" check re-reads the recorded numbers
  const uploaded = () => {
    try { window.dispatchEvent(new CustomEvent(ADDENDA_CHANGED, { detail: { projectId } })); } catch { /* no window */ }
    onUploaded?.();
  };
  const refresh = () => api.listAddenda(projectId).then(adopt).catch((e) => setErr(String(e.message || e)));
  // again when the project's files change: a sheet uploaded from Documents (outside this panel) was missing from
  // "Files this addendum delivered" until a reload (doors trade check 2026-11-21); the form being filled is kept
  useEffect(() => { refresh(); }, [filesVersion]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!confirmDel) return; const t = setTimeout(() => setConfirmDel(""), 4000); return () => clearTimeout(t); }, [confirmDel]);
  // "Record it" in the revision dialog (Documents upload): the form filled, the file ticked (plan 1.2)
  useEffect(() => {
    // the event's detail names its project: that is routing, not a form field (it would ride into the record)
    const apply = (p) => { if (p) { const { projectId: _routed, ...fields } = p; setForm((f) => ({ ...EMPTY_FORM, ...f, ...fields, files: [...new Set([...(fields.files || [])])] })); } };
    apply(takePrefill(projectId));
    const on = (e) => { if (e.detail?.projectId === projectId) { takePrefill(projectId); apply(e.detail); refresh(); } };
    window.addEventListener(PREFILL_EVENT, on);
    return () => window.removeEventListener(PREFILL_EVENT, on);
  }, [projectId]);   // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (what, fn) => {
    setBusy(what); setErr(""); setErrRec("");
    try { const r = await fn(); if (r) adopt(r); if (what.startsWith("del:")) uploaded(); return r; }   // a deleted record takes its proposal line
    catch (e) {
      if (what.startsWith("rematch:") && paidFeatureOf(e)) setAutoLocked({ id: what.slice(8), detail: paidFeatureOf(e) });
      else {
        setErr(String(e.message || e));
        const sid = what.startsWith("link:") ? what.slice(5) : "";
        const owner = sid && (data?.addenda || []).find((a) => (a.pages || []).some((p) => p.sheet_id === sid));
        setErrRec(owner?.id || (what.includes(":") ? what.split(":").slice(1).join(":") : ""));
      }
    }
    finally { setBusy(""); }
    return null;
  };

  // never the bid set, a file a record owns, or one added as new sheets; files waiting to be recorded first (B25, 0.9)
  const unclaimed = useMemo(() => offeredFiles(data?.files), [data]);
  // a tick on a file that is no longer offered (recorded elsewhere, removed) is dropped, not sent
  const ticked = form.files.filter((n) => unclaimed.some((f) => f.name === n));
  const blocker = recordBlocker({ ...form, files: ticked }, { busy: !!busy });
  const record = async () => {
    const r = await run("record", () => api.recordAddendum(projectId, { ...form, files: ticked }));
    if (r) { setForm(EMPTY_FORM); saveForm(projectId, null); uploaded(); }
  };
  // the addendum's files straight from here: upload, then tick the new ones for this record
  const upload = async (picked) => {
    const before = new Set((data?.files || []).map((f) => f.name));
    setBusy("upload"); setErr(""); setUpMsg("");
    try {
      const r = await api.uploadDocuments(projectId, picked, (p) => setUpMsg(
        tx("Uploading {{file}}{{v1}}{{v2}}", { file: p.file, v1: p.fileCount > 1 ? ` (${p.fileIndex + 1}/${p.fileCount})` : "", v2: p.pct >= 100 ? " " + tx("— sent, storing the sheets…") : ` — ${p.pct}%` })), "unknown");
      let next = await api.listAddenda(projectId);
      const fresh = (next.files || []).filter((f) => !f.addendum_id && !before.has(f.name)).map((f) => f.name);
      if (fresh.length) {
        // dropped here, so it is an addendum's file: held out of the plan set until it is recorded (B25, plan 1.2)
        await api.stageDocuments(projectId, fresh, true).catch(() => null);
        next = await api.listAddenda(projectId);
        api.revisionCheck(projectId, fresh).then((c) => announceRevision(projectId, c)).catch(() => {});
      }
      adopt(next);
      const guess = fresh.map(guessFromName).find((g) => g.number);
      setForm((f) => ({ ...f, files: [...new Set([...f.files, ...fresh])],
        ...(guess && !f.number && !f.label ? { kind: guess.kind, number: guess.number } : {}) }));
      setUpMsg([fresh.length ? tx("Added {{files}}.", { files: fresh.join(", ") }) : tx("Uploaded — no new plan PDF to record."),
        ...(r?.skipped || []).map((k) => tx("Not stored: {{name}} — {{reason}}.", { name: k.name, reason: k.reason }))].join(" "));
      uploaded();
    } catch (e) { setErr(String(e.message || e)); setUpMsg(""); }
    finally { setBusy(""); }
  };
  const link = (body) => run(`link:${body.sheet_id}`, () => api.linkSheetRevision(projectId, body));
  const confirmSuggested = async (rec) => {
    for (const p of suggestedPairs(rec.pages)) {
      const r = await run(`confirm-suggested:${rec.id}`, () => api.linkSheetRevision(projectId, { sheet_id: p.sheet_id, confirm: true }));
      if (!r) break;
    }
  };
  const mark = (rec, step, on) => run(`mark:${rec.id}`, () => api.updateAddendum(projectId, rec.id, { marks: { [step]: on } }));
  const addAsSheets = (name) => run(`sheets:${name}`, async () => { await api.stageDocuments(projectId, [name], false, "sheets"); uploaded(); return api.listAddenda(projectId); });
  // before a carry, how well each pair lines up: a misaligned pair (a scan off by a turn) is aligned in Compare first, or
  // carried on purpose (B13: a carry from here ran on a bad alignment with no warning)
  // the dialog opens at once and its table can be read while the check runs; its Carry waits for the check (H09 verify:
  // the check of 15 pairs held the dialog back ~5 s with only a busy button to show for it)
  const carry = async (rec) => {
    const pairs = linkedPairs(rec).map((p) => ({ base: p.revises, incoming: p.sheet_id }));
    setCarryWarn(null);
    setSlip(rec.files);
    if (!pairs.length) return;
    setSlipChecking(true);
    try {
      const r = await api.checkPairs(projectId, pairs.slice(0, 40));
      if (r?.misaligned?.length) { setSlip(null); setCarryWarn({ id: rec.id, files: rec.files, pairs: r.misaligned }); }
    } catch { /* the check is a courtesy: the carry still runs its own compares */ }
    finally { setSlipChecking(false); }
  };
  const confirmAll = async (rec) => {
    const todo = (rec.pages || []).filter((p) => p.status === "linked" && !p.match?.confirmed);
    for (const p of todo) {
      const r = await run(`confirm-all:${rec.id}`, () => api.linkSheetRevision(projectId, { sheet_id: p.sheet_id, confirm: true }));
      if (!r) break;
    }
  };

  const th = { textAlign: "left", padding: "7px 8px", fontFamily: "var(--f-body)", fontSize: 12, fontWeight: 600, letterSpacing: ".04em", textTransform: "uppercase", color: "var(--ink-muted)", borderBottom: "1px solid var(--ink-faint)", whiteSpace: "nowrap" };
  const td = { textAlign: "left", padding: "7px 8px", borderBottom: "1px solid var(--ink-faint)", verticalAlign: "top", fontSize: 14 };
  const mono = { fontFamily: "var(--f-mono)" };
  const small = { fontSize: 13, color: "var(--ink-muted)" };
  const btn = {};
  const sel = { padding: "4px 6px", fontSize: 14, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)", maxWidth: 260 };
  const inp = { padding: "5px 8px", fontSize: 14, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" };
  const chip = (st, extra = "") => (
    <span style={{ fontSize: 13, fontWeight: 600, color: STATUS[st]?.color || "var(--ink)" }}>
      {STATUS[st]?.label() || st}{extra}
    </span>
  );
  const targetLabel = (t) => `${t.sheet_no || "—"} · ${pageLabel(t.sheet_id)}${t.title ? ` · ${t.title}` : ""}`;

  const recCard = (rec) => {
    const s = rec.summary || {};
    const targets = [...(rec.link_targets || [])].sort((a, b) => cmpNo(a.sheet_no, b.sheet_no) || a.sheet_id.localeCompare(b.sheet_id));
    const allRows = (rec.pages || []).filter((p) => !(hideDocs && p.status === "document"));
    const rows = openRecs.has(rec.id) ? allRows : allRows.slice(0, PAGES_PAGE);
    const unconfirmed = (rec.pages || []).filter((p) => p.status === "linked" && !p.match?.confirmed).length;
    const nSuggested = suggestedPairs(rec.pages).length;
    return (
      <div key={rec.id} data-addendum={rec.id} style={{ maxWidth: 1400, margin: "0 auto 22px", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap", padding: "12px 14px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-display)", fontSize: 15, color: "var(--ink)" }}>{recordLabel(rec)}</strong>
          <span style={{ ...small }}>{kindWord(rec.kind)}{rec.date ? " " + tx("· issued {{v1}}", { v1: formatDay(rec.date) || rec.date }) : ""}{rec.received ? " " + tx("· received {{v1}}", { v1: formatDay(rec.received) || rec.received }) : ""}</span>
          <span style={small}>{(rec.files || []).join(" · ")}</span>
          <div style={{ flex: 1 }} />
          {!readOnly && nSuggested > 0 && (
            <button className="ot-btn ot-btn-sm ot-btn-primary" style={btn} disabled={!!busy} onClick={() => confirmSuggested(rec)} data-confirm-suggested-all
              title={tx("Pair every page whose printed sheet number matches one earlier sheet (each becomes your confirmed pairing; check them in Compare)")}>
              {nSuggested === 1 ? tx("Confirm 1 suggested pair") : tx("Confirm {{n}} suggested pairs", { n: nSuggested })}
            </button>
          )}
          {unconfirmed > 0 && (
            <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => confirmAll(rec)}
              title={tx("Confirm every auto-link in this record (each was matched by title-block sheet number with a same-size, same-title page)")}>
              {unconfirmed === 1 ? tx("Confirm 1 auto-link") : tx("Confirm {{n}} auto-links", { n: unconfirmed })}
            </button>
          )}
          {onCompare && linkedPairs(rec).length > 0 && <button className="ot-btn ot-btn-sm" style={btn} data-compare-record disabled={!!busy} onClick={() => onCompare(linkedPairs(rec)[0].sheet_id)}
            title={tx("Open Compare on the first changed sheet: what changed, the takeoffs it touches, and the delta ledger")}>
            {linkedPairs(rec).length === 1 ? tx("Compare 1 changed sheet") : tx("Compare {{n}} changed sheets", { n: linkedPairs(rec).length })}</button>}
          {!readOnly && (rec.files || []).length > 0 && <button className="ot-btn ot-btn-sm" style={btn} data-guide="addendum-carry" disabled={!!busy} onClick={() => carry(rec)}
            title={tx("Carry the takeoffs from the sheets this addendum replaces onto its pages — shapes crossing changed linework wait for your review")}>{tx("Carry takeoffs forward")}</button>}
          {(rec.files || []).length > 0 && <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => { setAutoLocked(null); run(`rematch:${rec.id}`, () => api.rematchAddendum(projectId, rec.id)); }}
            title={tx("Match the pages you have not decided by their printed sheet numbers (your links, unlinks and confirmations are kept). Read on this computer the numbers only suggest pairs; the Plan Indexer also reads titles and revision tables")}>{tx("Auto-match sheets")}</button>}
          <button className="ot-btn ot-btn-sm" style={{ ...btn, color: confirmDel === rec.id ? "var(--c-danger)" : undefined }} disabled={!!busy}
            onClick={() => (confirmDel === rec.id ? run(`del:${rec.id}`, () => api.deleteAddendum(projectId, rec.id)).then((r) => { setConfirmDel(""); setUndoMsg(r ? removedText(recordLabel(rec), r.undone) : ""); }) : setConfirmDel(rec.id))}
            title={tx("Remove this record: the sheets stop being superseded and any takeoff it carried goes back where it was. The files stay uploaded and the baseline stays in Revisions")}>
            {confirmDel === rec.id ? tx("Really delete the record?") : tx("Delete record")}</button>
        </div>
        <div style={{ padding: "8px 14px", display: "flex", gap: 16, flexWrap: "wrap", alignItems: "baseline", borderBottom: "1px solid var(--ink-faint)" }}>
          {!(rec.files || []).length ? <span data-summary style={{ fontSize: 14, color: "var(--ink)" }}>{tx("No drawings — what it says is listed below")}</span> :
          <span data-summary style={{ fontSize: 14, color: "var(--ink)" }}>{recordPagesText(s)}</span>}
          <span style={small}>
            {rec.baseline ? <><Tx k={"Canvas baseline: <0/> (Revisions)"} c={[<strong>{snapshotName(rec.baseline.name)}</strong>]} /></> : tx("No canvas takeoff when recorded")}
            {rec.estimate_baseline?.id && <>{" "}{tx("· Estimate baseline:")}{" "}<strong>{snapshotName(rec.estimate_baseline.name)}</strong></>}
          </span>
          {rec.description && <span style={small}>{rec.description}</span>}
          <AddendumProgress rec={rec} readOnly={readOnly} onMark={(step, on) => mark(rec, step, on)} />
        </div>
        {autoLocked?.id === rec.id && <div style={{ padding: "8px 14px", borderBottom: "1px solid var(--ink-faint)" }} data-auto-match-locked>
          <p className="ot-help" style={{ margin: "0 0 6px" }}>{AUTO_MATCH_NOTE}</p>
          <PaidFeatureLocked feature="plan_indexer" detail={autoLocked.detail} compact onClose={() => setAutoLocked(null)} /></div>}
        {carryWarn?.id === rec.id && <div role="alert" data-carry-warning style={{ padding: "8px 14px", borderBottom: "1px solid var(--ink-faint)", borderLeft: "3px solid var(--c-warning)", fontSize: 13 }}>
          <p style={{ margin: "0 0 6px", color: "var(--ink)" }}>{carryWarn.pairs.length === 1
            ? tx("Before you carry: 1 pair may be misaligned, so its takeoffs would land in the wrong place. Align it by two points in Compare first.")
            : tx("Before you carry: {{n}} pairs may be misaligned, so their takeoffs would land in the wrong place. Align them by two points in Compare first.", { n: carryWarn.pairs.length })}</p>
          <ul style={{ margin: "0 0 8px", paddingLeft: 18 }}>
            {carryWarn.pairs.map((p) => { const row = (rec.pages || []).find((x) => x.sheet_id === p.incoming) || {}; return (
              <li key={p.incoming} style={{ marginBottom: 4 }}>{row.sheet_no ? `${row.sheet_no} · ` : ""}{pageLabel(p.incoming)}
                {p.confidence != null && <span style={small}>{" "}{tx("(alignment confidence {{pct}}%)", { pct: Math.round(p.confidence * 100) })}</span>}
                {onCompare && <>{" "}<button type="button" className="ot-btn ot-btn-sm" onClick={() => onCompare(p.incoming)}>{tx("Align in Compare")}</button></>}</li>); })}
          </ul>
          <button type="button" className="ot-btn ot-btn-sm" data-carry-anyway onClick={() => { const f = carryWarn.files; setCarryWarn(null); setSlip(f); }}>{tx("Carry anyway")}</button>{" "}
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setCarryWarn(null)}>{tx("Cancel")}</button>
        </div>}
        {err && errRec === rec.id && <p role="alert" data-record-error style={{ margin: 0, padding: "8px 14px", color: "var(--c-danger)", fontSize: 13, borderBottom: "1px solid var(--ink-faint)" }}>{err}</p>}
        <SheetLinkPicker projectId={projectId} rec={rec} labelOf={pageLabel} busy={busy} onLink={link} onOpenSheets={onOpenSheets} onCompare={onCompare} readOnly={readOnly} />
        <AddendumItems projectId={projectId} rec={rec} readOnly={readOnly} onSaved={adopt} />
        <AddendumSchedules projectId={projectId} record={rec} readOnly={readOnly} labelOf={(k) => { const p = (rec.pages || []).find((x) => x.sheet_id === k); const t = (rec.link_targets || []).find((x) => x.sheet_id === k);
          const no = p?.sheet_no || t?.sheet_no; return no ? `${no} · ${pageLabel(k)}` : pageLabel(k); }} onChanged={() => { refresh(); uploaded(); }} />
        <AddendumMoney projectId={projectId} record={rec} readOnly={readOnly} onChanged={() => { refresh(); uploaded(); }} />
        <AddendumAiCard projectId={projectId} record={rec} />
        <AddendumCompareReport projectId={projectId} record={rec} labelOf={pageLabel} onChanged={refresh} />
        {(rec.pages || []).length > 0 && <details data-addendum-details style={{ borderTop: "1px solid var(--ink-faint)" }}>
          <summary style={{ padding: "8px 14px", cursor: "pointer", fontSize: 13, color: "var(--ink-muted)" }}>{tx("Details — sheet numbers, titles, side by side, unlink")}</summary>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead><tr>
            <th style={th}>{tx("Addendum page")}</th><th style={th}>{tx("Sheet no.")}</th><th style={th}>{tx("Title")}</th><th style={th}>{tx("Match")}</th>
            <th style={th}>{tx("Supersedes")}</th><th style={th}>{tx("Decide")}</th>
          </tr></thead>
          <tbody>
            {rows.map((p) => {
              const cand = (p.candidates || []).find((c) => c.sheet_id === p.revises) || (p.revises ? targets.find((t) => t.sheet_id === p.revises) : null);
              const opts = p.candidates?.length ? [...p.candidates, ...targets.filter((t) => !p.candidates.some((c) => c.sheet_id === t.sheet_id))] : targets;
              const pick = picks[p.sheet_id] ?? (p.status === "linked" ? "" : (p.candidates?.[0]?.sheet_id || ""));
              const m = p.match || {};
              const rowBusy = busy === `link:${p.sheet_id}`;
              return (
                <tr key={p.sheet_id} data-page={p.sheet_id} data-status={p.status}>
                  <td style={{ ...td, ...mono, fontSize: 13, whiteSpace: "nowrap" }} title={p.sheet_id}>
                    <button className="ot-btn ot-btn-sm" style={{ ...btn, marginRight: 6 }} onClick={() => onOpenSheets?.([p.sheet_id], false)} title={tx("Open this addendum page")}>{tx("View")}</button>
                    {pageLabel(p.sheet_id)}
                  </td>
                  <td style={{ ...td, ...mono, fontWeight: 700 }}>{p.sheet_no || "—"}{p.read_by === "filename" && <span style={small}>{" "}{tx("(file name)")}</span>}</td>
                  <td style={{ ...td, maxWidth: 260 }}>{p.status === "document" ? <span style={small}>—</span> : (p.title || <span style={small}>—</span>)}
                    {p.rev_notes?.length > 0 && <div style={small} title={tx("Revision-table rows in the title block")}>{p.rev_notes.join(" · ")}</div>}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>
                    {chip(p.status, p.status === "linked" ? (m.confirmed ? " ✓" : " · " + tx("unconfirmed")) : "")}
                    <div style={small}>{p.status === "linked" ? (m.by === "sheet_no" ? tx("sheet number · {{v12}}%", { v12: Math.round((m.confidence || p.confidence || 0) * 100) }) : `${matchByText(m.by, { confirmed: m.confirmed })}${m.actor ? ` · ${m.actor}` : ""}`) : ""}</div>
                    {p.reason && p.status !== "linked" && <div style={{ ...small, whiteSpace: "normal", maxWidth: 220 }}>{reasonText(p.reason)}</div>}
                  </td>
                  <td style={{ ...td, minWidth: 230 }} title={p.revises || ""}>
                    {p.status === "linked" && cand ? (
                      <>
                        <div style={{ whiteSpace: "nowrap" }}><strong style={mono}>{cand.sheet_no || "—"}</strong> <span style={{ ...mono, fontSize: 13 }}>{pageLabel(p.revises)}</span></div>
                        {cand.title && <div style={small}>{cand.title}</div>}
                      </>
                    ) : <span style={small}>—</span>}
                  </td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>
                    {p.status === "linked" ? (
                      <>
                        {!m.confirmed && <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => link({ sheet_id: p.sheet_id, confirm: true })}>{tx("Confirm")}</button>}{" "}
                        <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => onOpenSheets?.([p.revises, p.sheet_id], true)}
                          title={tx("Open the superseded page and this addendum page side by side")}>{tx("Side by side")}</button>{" "}
                        <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => link({ sheet_id: p.sheet_id, unlink: true })}
                          title={tx("This page supersedes nothing (kept on rematch)")}>{tx("Unlink")}</button>
                      </>
                    ) : p.status === "document" ? <span style={small}>{tx("nothing to supersede")}</span> : (
                      <>
                        <select value={pick} onChange={(e) => setPicks((m2) => ({ ...m2, [p.sheet_id]: e.target.value }))} style={sel} name={`link-${p.sheet_id}`} aria-label={tx("Supersedes for {{pageLabel}}", { pageLabel: pageLabel(p.sheet_id) })}>
                          <option value="">{tx("supersedes…")}</option>
                          {opts.map((t) => <option key={t.sheet_id} value={t.sheet_id}>{targetLabel(t)}</option>)}
                        </select>{" "}
                        <button className="ot-btn ot-btn-sm" style={btn} disabled={!pick || !!busy} onClick={() => link({ sheet_id: p.sheet_id, revises: pick })}>{rowBusy ? "…" : tx("Link")}</button>
                        {p.status !== "unlinked" && p.status !== "new" && <>{" "}<button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => link({ sheet_id: p.sheet_id, unlink: true })} title={tx("Mark that this page supersedes nothing")}>{tx("New sheet")}</button></>}
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {allRows.length > PAGES_PAGE && <div style={{ padding: "8px 14px" }}><button type="button" className="ot-btn ot-btn-sm" aria-expanded={openRecs.has(rec.id)}
          onClick={() => setOpenRecs((s0) => { const s1 = new Set(s0); if (s1.has(rec.id)) s1.delete(rec.id); else s1.add(rec.id); return s1; })}>
          {openRecs.has(rec.id) ? tx("Show the first {{PAGES_PAGE}} pages", { PAGES_PAGE }) : tx("Show all {{length}} pages", { length: allRows.length })}</button></div>}
        </details>}
      </div>
    );
  };
  const records = [...(data?.addenda || [])].sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));

  return (
    // embedded: in the project's Documents stage, a block in the page (no overlay, no Close); on the canvas, the overlay
    <div className={embedded ? "addenda-embedded" : undefined} data-guide="addendum-panel" data-embedded={embedded ? "1" : "0"} style={embedded ? { display: "flex", flexDirection: "column" } : { position: "absolute", inset: 0, zIndex: 55, display: "flex", flexDirection: "column", background: "var(--paper-cream)" }}>
      <div style={embedded ? { display: "flex", alignItems: "center", gap: 12, padding: "0 0 10px" } : { display: "flex", alignItems: "center", gap: 12, padding: "12px 18px", borderBottom: "1px solid var(--ink)", background: "var(--paper-bright)" }}>
        {!embedded && <><Icon name="revisions" size={18} />
        <strong style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)" }}>{tx("Addenda")}</strong>
        <span style={{ fontSize: 13, color: "var(--ink-muted)" }}>{tx("pair each addendum page with the sheet it replaces — nothing moves quantities until you carry the takeoff")}</span></>}
        <div style={{ flex: 1 }} />
        <label style={{ fontSize: 13, color: "var(--ink-soft)", display: "inline-flex", gap: 6, alignItems: "center", cursor: "pointer" }}>
          <input type="checkbox" checked={hideDocs} onChange={(e) => setHideDocs(e.target.checked)} name="hide-docs" />{tx("hide document pages")}
        </label>
        {!embedded && <button onClick={onClose} title={tx("Back")}
          style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 12.5 }}>
          {tx("✕ Close")}
        </button>}
      </div>
      <div style={{ flex: 1, overflow: "auto", padding: embedded ? 0 : "20px 24px" }}>
        {err && !(errRec && (data?.addenda || []).some((a) => a.id === errRec)) && <p role="alert" style={{ maxWidth: 1400, margin: "0 auto 12px", color: "var(--c-danger)", fontSize: 12.5 }}>{err}</p>}
        {undoMsg && <p role="status" data-undo-msg style={{ maxWidth: 1400, margin: "0 auto 12px", fontSize: 13, color: "var(--ink)" }}>{undoMsg}</p>}
        {data === null ? <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)" }}>{tx("Loading addenda…")}</div> : (
          <>
            <AddendaMoneySummary projectId={projectId} version={JSON.stringify(records.map((r) => [r.id, r.ack, r.priced?.snapshot_id]))} />
            {records.slice(0, recLimit).map(recCard)}
            <ChangeRequestList projectId={projectId} requests={data?.change_requests || []} />
            <div style={{ maxWidth: 1400, margin: "-10px auto 12px" }}><ListMore shown={Math.min(recLimit, records.length)} total={records.length} page={RECORDS_PAGE} onLimit={setRecLimit} noun={tx("records, newest first")} /></div>
            <div style={{ maxWidth: 1400, margin: "0 auto", padding: "14px", background: "var(--paper-bright)", border: "1px dashed var(--ink-faint)" }}>
              <h3 style={{ fontFamily: "var(--f-body)", fontSize: 15, fontWeight: 600, color: "var(--ink)", margin: "0 0 10px" }}>{tx("Record an addendum")}</h3>
              {!readOnly && <StagedAddenda projectId={projectId} onUsed={() => { refresh(); uploaded(); }} />}
              <div style={{ marginBottom: 10 }}>
                <DropZone onFiles={upload} accept="application/pdf,.pdf" disabled={!!busy} busy={busy === "upload"}
                  title={tx("Drop the addendum's files here, or click to choose")} hint={tx("PDFs — each one is added below, ticked for this addendum")} />
                {upMsg && <p role="status" style={{ ...small, margin: "6px 0 0" }}>{upMsg}</p>}
              </div>
              {unclaimed.length === 0 && <p style={{ ...small, margin: "0 0 10px" }}>{tx("No addendum file is waiting. Add its files above — or record one with no drawings (a moved bid date, questions and answers) by describing it below.")}</p>}
                <>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
                    <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} style={sel} name="addendum-kind">
                      {KINDS.map((k) => <option key={k} value={k}>{kindWord(k)}</option>)}
                    </select>
                    <input value={form.number} onChange={(e) => setForm({ ...form, number: e.target.value })} placeholder={tx("No. (auto)")} style={{ ...inp, width: 80 }} name="addendum-number" />
                    <input value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} placeholder={tx("Label (auto: Addendum N)")} style={{ ...inp, width: 220 }} name="addendum-label" />
                    <label style={small}>{tx("issued")}{" "}<input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} style={inp} name="addendum-date" /></label>
                    <label style={small}>{tx("received")}{" "}<input type="date" value={form.received} onChange={(e) => setForm({ ...form, received: e.target.value })} style={inp} name="addendum-received" /></label>
                  </div>
                  <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder={tx("What the addendum says it changes (optional)")}
                    rows={2} style={{ ...inp, width: "100%", boxSizing: "border-box", marginBottom: 10 }} name="addendum-description" />
                  {unclaimed.length > 0 && <>
                  <div style={{ ...small, marginBottom: 6 }}>{tx("Files this addendum delivered:")}</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 12 }} data-addendum-files>
                    {unclaimed.slice(0, fileLimit).map((f) => (
                      <span key={f.name} style={{ display: "inline-flex", gap: 10, alignItems: "center", flexWrap: "wrap" }} data-file={f.name} data-staged={f.staged ? "1" : "0"}>
                        <label style={{ fontSize: 14, display: "inline-flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
                          <input type="checkbox" checked={form.files.includes(f.name)} name={`file-${f.name}`}
                            onChange={(e) => setForm((cur) => ({ ...cur, files: e.target.checked ? [...cur.files, f.name] : cur.files.filter((x) => x !== f.name) }))} />
                          <span>{f.name}</span>{f.pages ? <span style={small}>{f.pages}{" "}{tx("p.")}</span> : null}
                        </label>
                        {f.staged && <span style={small} title={tx("Held out of the plan set until you record it or add it as new sheets")}>{tx("waiting to be recorded")}</span>}
                        {f.staged && !readOnly && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={!!busy} onClick={() => addAsSheets(f.name)}
                          title={tx("Not an addendum: its pages join the plan set as new sheets")}>{tx("Add as new sheets")}</button>}
                      </span>
                    ))}
                    <ListMore shown={Math.min(fileLimit, unclaimed.length)} total={unclaimed.length} page={FILES_PAGE} onLimit={setFileLimit} noun={tx("files")} />
                  </div>
                  </>}
                  <button className="ot-btn ot-btn-sm" data-guide="addendum-record" disabled={!!blocker} onClick={record} aria-describedby={blocker ? "addendum-record-why" : undefined}
                    title={blocker || tx("Bank a “Before …” snapshot of the takeoff, then pair the pages with the sheets they replace")}>
                    {busy === "record" ? tx("Recording…") : tx("Record addendum")}</button>
                  {blocker && !busy ? <span id="addendum-record-why" data-record-why style={{ ...small, marginLeft: 10 }}>{blocker}</span>
                    : <span style={{ ...small, marginLeft: 10 }}><Tx k={"A “Before <0/>” snapshot of the takeoff is saved to Revisions first."} c={[beforeLabel(form, kindWord(form.kind))]} /></span>}
                </>
            </div>
          </>
        )}
      </div>
      {slip && <SlipSheetDialog projectId={projectId} files={slip} labelOf={(k) => numberedPageLabel(data?.lineage, k)} numberOf={(k) => data?.lineage?.[k]?.sheet_no || data?.lineage?.[String(k || "").replace(/#1$/, "")]?.sheet_no || ""} checking={slipChecking} onClose={() => setSlip(null)} onApplied={() => setSlip(null)} />}
    </div>
  );
}
