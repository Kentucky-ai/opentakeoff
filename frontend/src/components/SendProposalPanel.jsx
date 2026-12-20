import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { decide, overrideReasonOk } from "../lib/clientReadiness.js";
import { formatDay, formatMoney } from "../lib/displayFormat.js";
import { toast } from "../lib/toast.js";
import { confirmDialog } from "../lib/dialogs.js";
import { Icon } from "../brand/icons.jsx";
import Notice from "./Notice.jsx";
import { ReadinessList } from "./ReadinessPanel.jsx";
import "../styles/outputs.css";
import { isSample } from "../lib/projectNext.js";
import { sendAnywayText } from "../lib/projectWorkspace.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// The bid to the GC by email (backend/outbound_docs.py), the last step of Bid & proposal (Build → Preview → Send).
// Filled from the project (the GC contact first, then the GC's people in Contacts) and the documents Outputs builds;
// leaves as a draft in the person's own mailbox by default (Settings → Mail). A bid that already went out is final:
// sending again needs the box below ticked. The assistant can leave a draft here (draft_proposal_email); only this
// button sends.
//
// UI rewrite 2026-10-30 (audit #7, #39, #71, #73): Send runs the same readiness gate as every client document and
// is blocked while an item is open (a company admin may send anyway with a typed reason, which is logged); the
// recipient follows the GC email typed in Build; the exact attachment can be previewed; the note can carry the
// client's online accept link; Send is hidden when no mail is set up; marking the bid submitted updates the page at
// once (onStatus is the project's one status setter); a refused load is an error with Retry.
const list = (s) => String(s || "").split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);

function AttachmentPreview({ projectId, docKey, label, client }) {
  const [view, setView] = useState({ url: "", loading: false, error: "" });
  const urlRef = useRef("");
  useEffect(() => () => { if (urlRef.current) URL.revokeObjectURL(urlRef.current); }, []);
  async function load() {
    setView((v) => ({ ...v, loading: true, error: "" }));
    try {
      const out = await api.proposalAttachment(projectId, docKey, { client });
      if (urlRef.current) URL.revokeObjectURL(urlRef.current);
      urlRef.current = out.url;
      setView({ url: out.url, name: out.name, loading: false, error: "" });
    } catch (e) {
      setView({ url: "", loading: false, error: e.status === 503
        ? tx("The PDF maker is unavailable here, so this file could not be attached either. Download it from Outputs and attach it in your own mail.")
        : e.message });
    }
  }
  return (
    <details className="ot-disclosure" onToggle={(e) => { if (e.currentTarget.open && !view.url && !view.loading) load(); }}>
      <summary>{tx("Preview the attached")}{" "}{label}</summary>
      <div className="ot-disclosure-body">
        {view.loading && <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Building the file exactly as it will be attached…")}</div>}
        {view.error && <Notice tone="danger">{view.error}</Notice>}
        {view.url && <>
          <p className="rd-note">{tx("Attached as")}{" "}<b>{view.name}</b>.</p>
          <iframe className="pv-frame" title={tx("Attached {{label}}", { label })} src={view.url} />
        </>}
      </div>
    </details>
  );
}

// `blocking` (the workspace): the count of blocking checks in the workspace's one readiness list — Send follows it, and the
// list itself is shown above this panel (Proposal › Send), so the panel does not print a second one. `onOpenFiles` /
// `onDownload`: where the proposal is downloaded when this server cannot send email.
export default function SendProposalPanel({ project, gate = null, gateLoading = false, gateError = "", onRefreshGate, isAdmin = false, onStatus, onMarkSubmitted, acknowledgeNeeded = "", hideMarkSubmitted = false,
  blocking = null, openProblems = 0, onReview = null, onOpenFiles, onDownload, compact = false }) {
  const [askAnyway, setAskAnyway] = useState(false);
  const id = project?.id;
  const [compose, setCompose] = useState(null);
  const [form, setForm] = useState(null);
  const [touched, setTouched] = useState({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [blocked, setBlocked] = useState(null);     // a refused load: { kind: "error", message }
  const [done, setDone] = useState(null);
  const [confirmResend, setConfirmResend] = useState(false);
  const [override, setOverride] = useState({ open: false, reason: "" });
  const [acceptLink, setAcceptLink] = useState(true);
  const [loadAttempt, setLoadAttempt] = useState(0);
  useEffect(() => {
    if (!id) return undefined;
    let live = true;
    setBlocked(null);
    api.proposalEmail(id).then((c) => {
      if (!live) return;
      setCompose(c);
      setForm({ to: c.to.join(", "), cc: (c.cc || []).join(", "), subject: c.subject, text: c.text, selected: c.selected });
      setTouched({});
    }).catch((e) => {
      if (!live) return;
      setBlocked({ kind: "error", message: e.message });
    });
    return () => { live = false; };
  }, [id, loadAttempt]);
  // The recipient follows the GC email typed in Build (audit #39) until the person types a recipient of their own.
  const gcEmail = project?.gc_email || "";
  useEffect(() => {
    if (!form || touched.to) return;
    const want = gcEmail.trim();
    if (want && !list(form.to).includes(want)) setForm((f) => ({ ...f, to: want }));
  }, [gcEmail]);  // eslint-disable-line react-hooks/exhaustive-deps

  // compact (Proposal › Send, 2026-10-31): one titled block in the send column, no card, no explanatory paragraph
  const head = (meta) => <div className="pp-block-head"><h3 id="send-title" className="pp-block-h">{tx("Email to the GC")}</h3>{meta && <span className="pp-count">{meta}</span>}</div>;
  if ((!compose || !form) && compact) {
    return <section aria-labelledby="send-title" className="send-compact">{head()}
      {blocked ? <><Notice tone="danger">{tx("The email could not load:")}{" "}{blocked.message}</Notice><div><button className="ot-btn ot-btn-sm" onClick={() => setLoadAttempt((n) => n + 1)}>{tx("Try again")}</button></div></>
        : <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Loading the email…")}</div>}
    </section>;
  }
  if (!compose || !form) {
    return <section className="ot-card" aria-label={tx("Send to the GC")}><div className="ot-card-body">
      {blocked ? <><Notice tone="danger">{tx("The email could not load:")}{" "}{blocked.message}</Notice><div><button className="ot-btn ot-btn-sm" onClick={() => setLoadAttempt((n) => n + 1)}>{tx("Try again")}</button></div></>
        : <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Loading the email…")}</div>}
    </div></section>;
  }

  const status = project?.status || "";
  const sentAlready = ["submitted", "won", "lost"].includes(status);
  const accepted = project?.acceptance?.accepted;
  // the workspace's checks decide when it passes them in; the server gate alone otherwise (a page outside the workspace)
  const gateVerdict = decide(gate, { document: "send", isAdmin, loading: gateLoading, error: gateError });
  const verdict = blocking == null || gateVerdict.state === "loading" || gateVerdict.state === "error" ? gateVerdict
    : blocking ? { ...gateVerdict, state: "block", canOverride: !!isAdmin, headline: tx("{{blocking}} blocking item{{v1}} open", { blocking, v1: blocking === 1 ? "" : "s" }) }
    : { ...gateVerdict, state: "ready", canOverride: false };
  const linkBlocked = verdict.state !== "ready" && verdict.state !== "warn";
  async function markSubmitted() {
    // the workspace passes its gated flow; standalone, the same gate: confirm, then POST /mark-submitted (never a bare status write)
    if (isSample(project)) { toast.info(tx("This is the fictional sample: it can't be recorded as sent."), { key: "bid-status" }); return undefined; }
    if (onMarkSubmitted) return onMarkSubmitted();
    setBusy(true); setErr("");
    if (!(await confirmDialog({ title: tx("Record the bid as sent?"), body: tx("The bid is marked Submitted and the estimate locks as sent. Open readiness items must be fixed first."), confirmLabel: tx("Record as sent") }))) { setBusy(false); return; }
    try { await api.markSubmitted(id, { acknowledge_warnings: true }); toast.success(tx("Recorded as sent; the estimate is locked as sent."), { key: "bid-status" }); }
    catch (e) { setErr(e.message); }
    finally { setBusy(false); }
  }
  async function copyAcceptLink() {
    setErr("");
    try {
      const out = await api.createAcceptLink(id);
      try { await navigator.clipboard.writeText(out.url); toast.success(tx("Accept link copied. Paste it in your email to the GC."), { key: "accept-link" }); }
      catch { toast.info(tx("Accept link: {{url}}", { url: out.url }), { key: "accept-link", sticky: true }); }
    } catch (e) { setErr(e.message); }
  }
  const statusBlock = <>
    {accepted && <Notice tone="positive"><Tx k={"Accepted online by <0/><1/> on <2/>. The project is marked Won."} c={[accepted.name, accepted.title ? `, ${accepted.title}` : "", accepted.date]} /></Notice>}
    {!accepted && status === "submitted" && <p className="rd-note" role="status">{tx("Marked submitted. The estimate is locked as sent.")}</p>}
  </>;

  // No mail service and no mailbox: there is nothing to send with, so the form is not offered (audit #73).
  const acceptBtn = compose.accept_link_available && !accepted && <>
    <button type="button" className={`ot-btn${compact ? " ot-btn-sm" : ""}`} disabled={linkBlocked} onClick={copyAcceptLink}
      title={linkBlocked ? (verdict.state === "block" ? tx("Offered once the blocking items are fixed") : tx("Checking the bid…")) : tx("A link the client opens to read the proposal and accept it; their acceptance marks the bid Won")}><Icon name="external" size={14} />{tx("Copy the client's accept link")}</button>
  </>;
  if (!compose.available && compact) {
    return (
      <section aria-labelledby="send-title" className="send-compact">
        {head(tx("Not set up"))}
        <p className="pp-hint"><Tx k={"OpenTakeoff can’t send email from this copy: download the proposal, send it from your own mail, then record it as sent. <0>Connect your mailbox</0> to send from here."} c={[<Link className="ot-link" to="/library?focus=set-mailbox#account" />]} /></p>
        {statusBlock}
        {err && <Notice tone="danger">{err}</Notice>}
        {acceptBtn && <div className="out-row">{acceptBtn}</div>}
      </section>
    );
  }
  if (!compose.available) {
    return (
      <section className="ot-card" aria-labelledby="send-title">
        <div className="ot-card-head"><div>
          <h2 id="send-title">{tx("Send it from your own mail")}</h2>
          <p>{tx("Email is not turned on in this copy, so OpenTakeoff cannot send the proposal for you.")}</p>
        </div></div>
        <div className="ot-card-body" style={{ display: "flex", flexDirection: "column", gap: "var(--sp-3)" }}>
          <ol className="send-steps">
            <li>{tx("Download the proposal")}{onDownload ? <> (<button type="button" className="ot-link" onClick={onDownload}>{tx("download it now")}</button>{tx(", or every file under")}{" "}{onOpenFiles ? <button type="button" className="ot-link" onClick={onOpenFiles}>{tx("Track › Files")}</button> : tx("Track › Files")})</> : onOpenFiles ? <>{" "}{tx("under")}{" "}<button type="button" className="ot-link" onClick={onOpenFiles}>{tx("Track › Files")}</button></> : null}{tx(". It downloads as an Internal draft until every item above is fixed or acknowledged.")}</li>
            <li>{tx("Send it to the GC from your own mail.")}</li>
            <li>{tx("Record the bid as sent, below, so the estimate locks as sent.")}</li>
          </ol>
          <p className="send-why"><Tx k={"To send from here instead, connect your mailbox in <0>My account › Mail</0>"} c={[<Link className="ot-link" to="/library?focus=set-mailbox#account" />]} />.</p>
          {statusBlock}
          {err && <Notice tone="danger">{err}</Notice>}
          <div className="out-row">
            {!sentAlready && !hideMarkSubmitted && <button type="button" className="ot-btn" disabled={busy || isSample(project)} title={isSample(project) ? tx("This is the fictional sample: it can't be recorded as sent") : undefined} onClick={markSubmitted}>{tx("I sent it: record the bid as sent…")}</button>}
            {compose.accept_link_available && !accepted && <button type="button" className="ot-btn" disabled={linkBlocked} onClick={copyAcceptLink}
              title={tx("A link the client opens to read the proposal and accept it; their acceptance marks the bid Won")}><Icon name="external" size={14} />{tx("Copy the client's accept link")}</button>}
            {compose.accept_link_available && !accepted && linkBlocked && <span className="send-why" role="status">
              {verdict.state === "block" ? tx("The accept link is offered once the blocking items are fixed.") : tx("Checking the bid…")}</span>}
          </div>
        </div>
      </section>
    );
  }

  const set = (k) => (e) => { setTouched((t) => ({ ...t, [k]: true })); setForm((f) => ({ ...f, [k]: e.target.value })); };
  const toggle = (key) => setForm((f) => ({ ...f, selected: f.selected.includes(key) ? f.selected.filter((k) => k !== key) : [...f.selected, key] }));
  const prior = compose.already_sent;
  const overriding = verdict.state === "block" && override.open;
  // Why Send is off, in words — an empty prefill used to disable it with no reason (audit #39).
  const why = !list(form.to).length ? tx("Add the GC's email: type it here, or in Build › General contractor.")
    : !form.selected.length ? tx("Pick at least one document to attach.")
    : prior && !confirmResend ? tx("This bid already went out: tick the box above to send a revision.")
    : acknowledgeNeeded && verdict.state !== "block" ? acknowledgeNeeded
    : verdict.state === "loading" ? tx("Checking the bid…")
    : verdict.state === "error" ? tx("The readiness check did not load: check again before sending.")
    : verdict.state === "block" && !overriding ? (verdict.canOverride ? tx("Open items block sending. Fix them, or send anyway with a reason.") : tx("Open items block sending. Fix them, or ask a company admin."))
    : overriding && !overrideReasonOk(override.reason, gate?.override_min_chars) ? tx("Type why it goes out anyway (at least {{v1}} characters).", { v1: gate?.override_min_chars || 12 })
    : "";
  async function send() {
    setBusy(true); setErr(""); setDone(null);
    try {
      const out = await api.sendProposalEmail(id, { to: list(form.to), cc: list(form.cc), subject: form.subject, text: form.text,
        documents: form.selected, confirm_resend: confirmResend, include_accept_link: acceptLink && !!compose.accept_link_available,
        ...(overriding ? { override_reason: override.reason } : {}) });
      setDone(out);
      setCompose((c) => ({ ...c, already_sent: { message: tx("This bid just went out."), last: out }, sent_history: [...(c.sent_history || []), out] }));
      setConfirmResend(false); setOverride({ open: false, reason: "" });
      toast.success(out.drafted ? tx("Drafted in {{v1}}: open it there and send it.", { v1: out.mailbox || tx("your mailbox") }) : tx("Sent to the GC."), { key: "send" });
    } catch (e) {
      setErr(e.detail?.message || e.message);
      if (e.detail?.code === "already_sent") setCompose((c) => ({ ...c, already_sent: e.detail }));
      if (e.detail?.code === "not_ready") onRefreshGate?.();
    } finally { setBusy(false); }
  }
  const verb = compose.would_draft ? tx("Create the draft in my mailbox") : tx("Send to the GC");
  const pdfDocs = compose.documents.filter((d) => form.selected.includes(d.key) && /_pdf$/.test(d.key));
  const lead = <>{compose.would_draft ? tx("It waits as a draft in your own mailbox; you send it from there.") : tx("It is sent when you click.")}
    {compose.bid_total != null ? " " + tx("Bid total in the proposal: {{money}}.", { money: formatMoney(compose.bid_total, compose.currency) }) : ""}</>;
  const formBody = <>
        {compose.draft && <p className="ot-help"><Tx k={"Drafted by <0/>: review it before sending."} c={[compose.draft.by]} /></p>}
        {verdict.state === "block" && gate && blocking == null && <div className="rd-summary">
          <span className="rd-state is-block" role="status">{verdict.headline}</span>
          <ReadinessList gate={gate} projectId={id} compact />
        </div>}
        {prior && <Notice tone="warn">
          <div>{prior.message}</div>
          <label style={{ display: "flex", gap: "var(--sp-2)", alignItems: "center", marginTop: "var(--sp-1)" }}><input type="checkbox" checked={confirmResend} onChange={(e) => setConfirmResend(e.target.checked)} />{" "}{tx("The GC asked for a revision: send it anyway")}</label>
        </Notice>}
        <label className="ot-label">{tx("To")}<input className="ot-input" aria-label={tx("To")} value={form.to} onChange={set("to")} list="gc-people" placeholder={tx("the GC's email")} /></label>
        <datalist id="gc-people">{(compose.suggestions || []).map((s) => <option key={s.email} value={s.email}>{[s.name, s.role].filter(Boolean).join(" · ")}</option>)}</datalist>
        {(compose.suggestions || []).length > 1 && <p className="ot-help">{tx("Also at the GC:")}{" "}{compose.suggestions.slice(1).map((s) => (s.name ? `${s.name} <${s.email}>` : s.email)).join(", ")}</p>}
        <label className="ot-label">{tx("Cc")}<input className="ot-input" aria-label={tx("Cc")} value={form.cc} onChange={set("cc")} /></label>
        <label className="ot-label">{tx("Subject")}<input className="ot-input" aria-label={tx("Subject")} value={form.subject} onChange={set("subject")} /></label>
        <label className="ot-label">{tx("Note")}<textarea className="ot-input" aria-label={tx("Note")} rows={7} value={form.text} onChange={set("text")} style={{ resize: "vertical" }} /></label>
        <fieldset style={{ border: 0, padding: 0, margin: 0, display: "flex", gap: "var(--sp-3)", flexWrap: "wrap" }}>
          <legend className="ot-label" style={{ marginBottom: "var(--sp-1)" }}>{tx("Attach")}</legend>
          {compose.documents.map((d) => <label key={d.key} style={{ display: "flex", gap: "var(--sp-1)", alignItems: "center" }}>
            <input type="checkbox" checked={form.selected.includes(d.key)} onChange={() => toggle(d.key)} />{d.label}</label>)}
        </fieldset>
        {compose.accept_link_available && <label style={{ display: "flex", gap: "var(--sp-2)", alignItems: "center" }}>
          <input type="checkbox" checked={acceptLink} onChange={(e) => setAcceptLink(e.target.checked)} />
          {tx("Add an online accept link to the note: when the client accepts, the bid is marked Won")}
        </label>}
        <div className="send-attach">
          {pdfDocs.map((d) => <AttachmentPreview key={`${d.key}-${overriding}`} projectId={id} docKey={d.key} label={d.label.replace(/ \(.*$/, "").toLowerCase()} client={overriding} />)}
        </div>
        {overriding && <div className="send-override">
          <label className="ot-label" htmlFor="send-override-reason">{tx("Why it goes out with open items (kept on the project's record)")}</label>
          <textarea id="send-override-reason" className="ot-input" rows={2} value={override.reason} onChange={(e) => setOverride((o) => ({ ...o, reason: e.target.value }))}
            placeholder={tx("e.g. The GC asked for a budget number today; the accessories are carried by another sub")} />
          <p className="send-why">{tx("The client document is attached, without the review notes. Your name, the reason and the open items are logged.")}</p>
        </div>}
        {err && <Notice tone="danger">{err}</Notice>}
        {askAnyway && openProblems > 0 && <div className="send-override" role="alertdialog" aria-label={tx("Send with open problems")} data-send-anyway>
          <p className="send-why" style={{ margin: 0 }}><b>{sendAnywayText(openProblems)}</b></p>
          <div className="out-row">
            <button type="button" className="ot-btn ot-btn-primary" onClick={() => { setAskAnyway(false); send(); }}>{tx("Send anyway")}</button>
            <button type="button" className="ot-btn" onClick={() => { setAskAnyway(false); onReview?.(); }}>{tx("Review")}</button>
          </div>
        </div>}
        <div className="out-row">
          <button className="ot-btn ot-btn-primary" disabled={busy || !!why} onClick={() => (openProblems > 0 ? setAskAnyway(true) : send())}>{busy ? tx("Working…") : overriding ? tx("{{verb}} anyway", { verb }) : verb}</button>
          {verdict.canOverride && !override.open && <button type="button" className="ot-btn" onClick={() => setOverride({ open: true, reason: "" })}>{tx("Send anyway…")}</button>}
          {override.open && <button type="button" className="ot-btn" onClick={() => setOverride({ open: false, reason: "" })}>{tx("Don't override")}</button>}
          {why && <span className="send-why" role="status">{why}</span>}
        </div>
        {done && <p role="status">{done.drafted ? tx("Drafted in {{v1}}: open it there and send it.", { v1: done.mailbox || tx("your mailbox") }) : tx("Sent.")} {done.documents.length} {" "}<Tx k={"document<0/> attached"} c={[done.documents.length === 1 ? "" : "s"]} />{done.accept_link ? tx(", with the accept link") : ""}.</p>}
        {!sentAlready && !hideMarkSubmitted && (done?.mark_submitted || prior) && <div><button className="ot-btn" disabled={busy || isSample(project)} title={isSample(project) ? tx("This is the fictional sample: it can't be recorded as sent") : undefined} onClick={markSubmitted}>{done?.drafted ? tx("I sent it: record the bid as sent…") : tx("Record the bid as sent…")}</button></div>}
        {(compose.sent_history || []).length > 0 && <details><summary>{tx("Sent before (")}{compose.sent_history.length})</summary>
          <ul style={{ margin: "var(--sp-1) 0 0", paddingLeft: 18 }}>{[...compose.sent_history].reverse().slice(0, 10).map((h, i) => <li key={i}>{formatDay(h.at) || tx("Earlier")} · {(h.to || []).join(", ")} · {(h.documents || []).map((k) => ((compose.documents || []).find((d) => d.key === k)?.label || k).replace(/ \(.*$/, "")).join(", ")}{h.drafted ? " · " + tx("drafted") : ""}{h.bid_number ? " " + tx("· bid #{{bid_number}}", { bid_number: h.bid_number }) : ""}{h.override ? " " + tx("· sent with open items: {{reason}}", { reason: h.override.reason }) : ""}</li>)}</ul>
          {compose.sent_history.length > 10 && <p className="ot-help"><Tx k={"The newest 10 of <0/> sends."} c={[compose.sent_history.length]} /></p>}
        </details>}
  </>;
  if (compact) {
    return (
      <section aria-labelledby="send-title" className="send-compact">
        {head(compose.would_draft ? tx("Drafts in your mailbox") : tx("Sends when you click"))}
        {statusBlock}
        {formBody}
      </section>
    );
  }
  return (
    <section className="ot-card" aria-labelledby="send-title">
      <div className="ot-card-head"><div>
        <h2 id="send-title">{tx("Send to the GC")}</h2>
        <p>{lead}</p>
      </div></div>
      <div className="ot-card-body" style={{ display: "flex", flexDirection: "column", gap: "var(--sp-3)" }}>
        {statusBlock}
        {formBody}
      </div>
    </section>
  );
}
