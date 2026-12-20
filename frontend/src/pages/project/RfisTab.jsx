import { askEstimatingAssistant } from '../../lib/estimatingWorkspace.js';
import { DraftInput, DraftTextarea, DraftSelect } from "./DraftField.jsx";
import { EmptyState } from "./shared.jsx";
import { personRfis, rfiStage, rfiSuggested } from "../../lib/projectNav.js";
import { Icon } from "../../brand/icons.jsx";
import { TemplatePick } from "../../components/LibraryPicker.jsx";
import ListMore from "../../components/ListMore.jsx";
import { useEffect, useState } from "react";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const RFI_PAGE = 10;   // the first RFIs; the rest open on request (owner: pages must not grow without end)
const RECIPIENT = { gc: "GC", architect: "Architect", engineer: "Engineer", owner: "Owner" };

// RFIs are a person's (2026-10-21): an engine's question is a Decision, and a person sends a Decision as an RFI.
// Nothing here blocks the bid; each RFI reads as a draft, sent, answered, or resolved without being sent.
const STAGE = {
  draft: { label: tx("Draft"), cls: "" },
  drafted: { label: tx("Draft in your mailbox"), cls: " is-info" },
  sent: { label: tx("Sent"), cls: " is-info" },
  answered: { label: tx("Answered"), cls: " is-success" },
  closed: { label: tx("Resolved · never sent"), cls: "" },   // resolved as a draft: nothing answered it (W12b)
};

// The RFIs view's tools, shown in the Questions stage's bar (one toolbar, 2026-10-31): template, print, email, new.
export function RfiTools({ downloadRfiDoc, libState, model, sendRfiPackage, setShowNewRfi, showNewRfi }) {
  const rfis = personRfis(model);
  const open = rfis.some((r) => r.status !== "resolved");
  return <>
    <TemplatePick kind="rfi" label={tx("Template")} state={libState} />
    {open && <button type="button" className="ot-btn ot-btn-sm" title={tx("Every open RFI as a printable document, one per page, through the RFI template")} onClick={() => downloadRfiDoc(null)}>{tx("Print open RFIs")}</button>}
    {open && <button type="button" className="ot-btn ot-btn-sm" title={tx("Email every open RFI to the general contractor as one package, with plan and spec citations")} onClick={sendRfiPackage}>{tx("Email open RFIs")}</button>}
    {(rfis.length > 0 || showNewRfi) && <button type="button" className="ot-btn ot-btn-sm" aria-expanded={showNewRfi} onClick={() => setShowNewRfi((v) => !v)}>{showNewRfi ? tx("Cancel") : <><Icon name="plus" size={15} />{tx("New RFI")}</>}</button>}
  </>;
}

export default function RfisTab({ openDecision, changeRfiStatus, downloadRfiDoc, editRfi, gcEmail, model, newRfi, project, removeRfi, rfiReplies = {}, saveGcContact, sendRfi, setGcEmail, setNewRfi, setShowNewRfi, showNewRfi, submitNewRfi }) {
  const rfis = personRfis(model);
  const [limit, setLimit] = useState(RFI_PAGE);
  // a link to one RFI (a comment's ?activity_id=, the readiness fix) opens far enough to show it
  const target = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("activity_id") : null;
  const at = target ? rfis.findIndex((r) => r.id === target) : -1;
  useEffect(() => { if (at >= limit) setLimit(at + 1); }, [at]);   // eslint-disable-line react-hooks/exhaustive-deps
  const suggested = (model.rfis || []).filter(rfiSuggested);
  return (
    <div className="rfi-view">
      {/* the GC address RFIs go to: one compact row (it is the proposal's GC email too) */}
      <div className="rfi-gc">
        <label htmlFor="rfi-gc-email">{tx("Send RFIs to")}</label>
        <DraftInput id="rfi-gc-email" className="ot-input ot-input-sm" type="email" autoComplete="email" value={gcEmail} onChange={(e) => setGcEmail(e.target.value)}
          placeholder={tx("the GC's email")} title={tx("The same address the proposal goes to; usually on the invitation to bid")} />
        {/* the save appears once there is a change to save (a greyed-out Save read at 2.9:1; fix round F1) */}
        {gcEmail !== (project.gc_email || "") ? <button type="button" className="ot-btn ot-btn-sm" onClick={saveGcContact}>{tx("Save")}</button>
          : project.gc_email ? <span className="rfi-gc-saved">{tx("Saved")}</span> : null}
      </div>

      {showNewRfi && (
        <div className="ot-card rfi-new">
          <div className="ot-field">
            <label className="ot-label" htmlFor="rfi-new-title">{tx("Question")}</label>
            <DraftInput id="rfi-new-title" className="ot-input" value={newRfi.title} onChange={(e) => setNewRfi({ ...newRfi, title: e.target.value })} />
          </div>
          <div className="ot-field">
            <label className="ot-label" htmlFor="rfi-new-why"><Tx k={"Why it matters to the bid <0>optional</0>"} c={[<span className="ot-opt" />]} /></label>
            <DraftTextarea id="rfi-new-why" className="ot-input" value={newRfi.rationale} onChange={(e) => setNewRfi({ ...newRfi, rationale: e.target.value })} rows={2} />
          </div>
          {/* One robust, standardized RFI template — a structured plan citation, each part labelled. */}
          <div className="ot-form-grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 10 }}>
            <div className="ot-field"><label className="ot-label" htmlFor="rfi-sheet">{tx("Sheet")}</label><DraftInput id="rfi-sheet" className="ot-input" value={newRfi.sheet} onChange={(e) => setNewRfi({ ...newRfi, sheet: e.target.value })} /></div>
            <div className="ot-field"><label className="ot-label" htmlFor="rfi-detail">{tx("Detail")}</label><DraftInput id="rfi-detail" className="ot-input" value={newRfi.detail} onChange={(e) => setNewRfi({ ...newRfi, detail: e.target.value })} /></div>
            <div className="ot-field"><label className="ot-label" htmlFor="rfi-grid">{tx("Grid or coordinate")}</label><DraftInput id="rfi-grid" className="ot-input" value={newRfi.coordinate} onChange={(e) => setNewRfi({ ...newRfi, coordinate: e.target.value })} /></div>
            <div className="ot-field"><label className="ot-label" htmlFor="rfi-spec">{tx("Spec section")}</label><DraftInput id="rfi-spec" className="ot-input" value={newRfi.spec} onChange={(e) => setNewRfi({ ...newRfi, spec: e.target.value })} /></div>
          </div>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <span className="ot-help" style={{ flex: "1 1 220px" }}>{tx("The sheet, detail, grid and spec you fill in print as the RFI’s reference.")}</span>
            <button type="button" className="ot-btn ot-btn-primary" onClick={submitNewRfi}>{tx("Add RFI")}</button>
          </div>
        </div>
      )}
    
      {rfis.length === 0 && !showNewRfi && (
        <EmptyState icon="flag" title={tx("No RFIs yet")}
          actions={<button type="button" className="ot-btn" onClick={() => setShowNewRfi(true)}><Icon name="plus" size={15} />{tx("New RFI")}</button>}>
          {tx("Send a question as an RFI, or write your own.")}
        </EmptyState>
      )}
      {rfis.length > 0 && (
        <div className="ot-card ot-list">
          {rfis.slice(0, limit).map((r) => (
            <div key={r.id} data-activity-kind="rfi" data-activity-id={r.id} className="ot-list-row">
              <span className={`ot-badge no-dot${STAGE[rfiStage(r)].cls}`} title={r.sent_at ? tx("Sent {{v12}}{{v2}}", { v12: new Date(r.sent_at).toLocaleString(appLocale()), v2: r.sent_to ? ` to ${r.sent_to}` : "" }) : undefined}>{STAGE[rfiStage(r)].label}</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="ot-list-title">{r.title}</div>
                {r.rationale && <div className="ot-list-sub">{r.rationale}</div>}
                {r.alternative && <div className="ot-list-sub" style={{ color: "var(--c-positive)" }}><strong>{tx("If it goes unanswered:")}</strong> {r.alternative}</div>}
                {(rfiReplies[r.id] || []).slice(0, 1).map((m) => (
                  // a reply to this RFI's email, collected by the Inbox (backend/inbox.py)
                  <div key={m.id} className="ot-card" style={{ marginTop: 8, padding: "8px 10px", fontSize: 13, borderColor: "color-mix(in srgb, var(--cobalt, #3b5bdb) 40%, var(--ink-faint))" }}>
                    <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                      <span className="ot-badge is-success">{tx("Reply received")}</span>
                      <span style={{ color: "var(--ink-muted)" }}>{m.from} · {new Date(m.received_at).toLocaleString(appLocale())}</span>
                      {(rfiReplies[r.id] || []).length > 1 && <span style={{ color: "var(--ink-muted)" }}>+{rfiReplies[r.id].length - 1}{" "}{tx("more")}</span>}
                    </div>
                    <div style={{ marginTop: 4 }}>{m.triage?.summary || m.preview}</div>
                    <div style={{ display: "flex", gap: 8, marginTop: 6, flexWrap: "wrap" }}>
                      {m.triage?.resolution && !r.answer && (
                        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" title={m.triage.resolution}
                          onClick={() => editRfi(r.id, { answer: m.triage.resolution, status: r.status === "open" ? "partial" : r.status })}>{tx("Use as the answer")}</button>
                      )}
                      <a className="ot-btn ot-btn-sm" href={`/inbox?m=${encodeURIComponent(m.id)}`}>{tx("Read the reply")}</a>
                      {r.question_id && openDecision && (
                        <button type="button" className="ot-btn ot-btn-sm" onClick={() => openDecision(r.question_id)}
                          title={tx("This RFI came from a question: pick the option the answer settles")}>{tx("Answer the question")}</button>
                      )}
                    </div>
                  </div>
                ))}
                <div className="ot-list-actions">
                  <button type="button" className="ot-btn ot-btn-sm" onClick={() => askEstimatingAssistant(`Help resolve RFI ${r.id}. Read the current question, answer and original evidence. Explain the estimate impact and suggest the next question. Do not choose an answer or mark it resolved.`, { record_kind: 'rfi', record_id: r.id })}>{tx("Help resolve")}</button>
                  {r.question_id && openDecision && !(rfiReplies[r.id] || []).length && (
                    <button type="button" className="ot-btn ot-btn-sm" onClick={() => openDecision(r.question_id)} title={tx("The question this RFI was sent from")}>{tx("Open the question")}</button>
                  )}
                  <DraftSelect className="ot-input ot-input-sm" aria-label={tx("RFI status")} value={r.status} onChange={(e) => changeRfiStatus(r.id, e.target.value)}>
                    <option value="open">{tx("Open")}</option>
                    <option value="partial">{tx("Partly answered")}</option>
                    <option value="resolved">{tx("Resolved")}</option>
                  </DraftSelect>
                  <DraftInput className="ot-input ot-input-sm" aria-label={tx("Answer")} defaultValue={r.answer || ""} placeholder={tx("Answer or resolution…")} onBlur={(e) => { if (e.target.value !== (r.answer || "")) editRfi(r.id, { answer: e.target.value }); }} style={{ flex: "1 1 200px" }} />
                  <button type="button" className="ot-btn ot-btn-sm" title={tx("This RFI as a document, through the project's RFI template")} onClick={() => downloadRfiDoc(r.id)}>PDF</button>
                  <button type="button" className="ot-btn ot-btn-sm" onClick={() => sendRfi(r.id)}>{tx("Email to GC")}</button>
                  <button type="button" className="ot-icon-btn" title={tx("Remove this RFI (restores any quantities it held back)")} aria-label={tx("Remove this RFI")} style={{ width: 30, height: 30, color: "var(--c-danger)" }} onClick={() => removeRfi(r.id)}><Icon name="trash" size={16} /></button>
                </div>
              </div>
              {r.suggested_recipient && <span className="ot-badge no-dot" title={tx("Suggested recipient")}>{RECIPIENT[r.suggested_recipient] || r.suggested_recipient}</span>}
            </div>
          ))}
        </div>
      )}
      <ListMore shown={Math.min(limit, rfis.length)} total={rfis.length} page={RFI_PAGE} onLimit={setLimit} noun="RFIs" />
      {suggested.length > 0 && (
        <details className="ot-card" style={{ padding: "10px 14px" }}>
          <summary style={{ cursor: "pointer", fontSize: 14, color: "var(--ink-soft)" }}>
            {suggested.length} {" "}<Tx k={"earlier automatic suggestion<0/>, never sent"} c={[suggested.length === 1 ? "" : "s"]} />
          </summary>
          <p className="rfi-note">{tx("Not RFIs: none counts, prints or goes out until you send it.")}</p>
          {suggested.map((r) => (
            <div key={r.id} className="ot-list-row" style={{ padding: "6px 0" }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="ot-list-title">{r.title}</div>
                {r.rationale && <div className="ot-list-sub">{r.rationale}</div>}
              </div>
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => sendRfi(r.id)}>{tx("Email to GC")}</button>
              <button type="button" className="ot-icon-btn" title={tx("Remove this suggestion")} aria-label={tx("Remove this suggestion")} style={{ width: 30, height: 30, color: "var(--c-danger)" }} onClick={() => removeRfi(r.id)}><Icon name="trash" size={16} /></button>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
