// The Inbox (backend/inbox.py): mail from the connected mailboxes (Gmail / Outlook: addenda, bid invites, GC threads)
// and the replies to the RFIs this workspace emailed — each tied to its project and RFI. The assistant
// reads every message as it arrives: a summary, the next step and, for an RFI answer, the resolution it implies. Using
// that answer on the RFI is the estimator's click.
//
// Layout (redesign v2, R4): a title block (unread, bid invites waiting, RFI replies, auto-import), the views, then the
// message list beside the reader. The open message and the view live in the URL, so Back and a
// link from a bid land on the same message. J/K move through the mail.
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { Icon } from "../brand/icons.jsx";
import DocumentsReady from "../components/DocumentsReady.jsx";
import { SetupPrompt, emailPossible } from "../components/CompanySetup.jsx";
import { autoImportCell, inboxHasMail } from "../lib/mailAutoImport.js";
import { formatMoney } from "../lib/displayFormat.js";
import { plural } from "../lib/vocabulary.js";
import { toast } from "../lib/toast.js";
import PaidFeatureLocked, { paidFeatureOf } from "../components/PaidFeatureLocked.jsx";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { PageFrame, StatusMark } from "../components/set/index.js";
import { EmptyState, ErrorState, LoadingTable, ViewTabs, loadingCells } from "../components/set-states/index.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// a message's kind, read through tx() where it is shown
// i18n: translate values
const CATEGORY = {
  rfi_answer: "RFI answer", addendum: "Addendum", bid_invite: "Bid invite", question: "Question", vendor: "Vendor quote",
  vendor_quote: "Vendor quote", sub_quote: "Sub bid", award: "Award", customer_po: "PO / subcontract",
  change_order_request: "Change order", bid_result: "Bid result", schedule: "Schedule", po_acknowledgement: "PO confirmation",
  other: "Other",
};

// Mail carries no currency of its own; amounts read in the workspace's formatter (never a hand-built "$").
const money = (v) => (v === null || v === undefined || v === "" ? "" : formatMoney(Number(v)));

function when(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const today = new Date();
  return d.toDateString() === today.toDateString()
    ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

function sender(from) {
  const m = /^\s*"?([^"<]+?)"?\s*<([^>]+)>/.exec(from || "");
  return m ? m[1] : (from || tx("Unknown sender"));
}

const FILLED = { gc_company: "GC", gc_attn: "GC contact", gc_email: "GC email", gc_phone: "GC phone", bid_due_date: "bid date",
  bid_due_time: "bid time", bid_packages: "bid packages", prebid_meeting: "pre-bid meeting", site_walk: "site walk",
  project_number: "project number", address: "jobsite address" };

// Why a bid invite waits for a click although auto-import is on (backend inbox_actions.auto_import's rules).
function notImportedWhy(msg, action) {
  if (!msg.auto_import || action.kind !== "start_project" || action.state === "done") return "";
  if (!msg.authenticated) return tx("Not imported on its own: the sender's email could not be verified.");
  if (action.existing) return tx("Not imported on its own: it looks like a project you already have.");
  if (!(action.files || []).length && !(action.links || []).length) return tx("Not imported on its own: no plans or specs came with it.");
  if (!(action.files || []).length) return tx("Not imported on its own: its plan links need a sign-in. Start it, then add the plans.");
  return "";
}

// A bid invite that became a project: what was set up, then its documents being read until it is ready for takeoff.
function StartedCard({ action }) {
  const r = action.result || {};
  const specs = r.specifications || [];
  const drawings = r.drawings || [];
  return (
    <div className="pf-action" style={{ gap: 10 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <strong style={{ fontSize: 14 }}>{action.auto ? tx("Imported automatically") : tx("Project started")}: {r.project_name || tx("the project")}</strong>
        {action.auto && <span className="pf-chip" data-tone="accent">{tx("Auto-import")}</span>}
        <span className="ot-spacer" style={{ flex: 1 }} />
        {r.project_id && !r.project_deleted && <Link className="ot-btn ot-btn-sm" to={`/projects/${encodeURIComponent(r.project_id)}`}>{tx("Open the project")}<Icon name="arrowRight" size={14} /></Link>}
        {r.project_deleted && <span className="pf-muted">{tx("This project has since been deleted.")}</span>}
      </div>
      {(drawings.length > 0 || specs.length > 0) && (
        <div className="pf-muted">
          {drawings.length > 0 && <>{tx("Drawings:")}{" "}{drawings.join(", ")}. </>}
          {specs.length > 0 && <>{tx("Specs:")}{" "}{specs.join(", ")}.</>}
        </div>
      )}
      {(r.split || []).map((g) => (
        <div key={g.name} style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
          <Icon name="sheets" size={15} />
          <span><strong>{g.name}</strong> {" "}<Tx k={"held both, so it was split: pages <0/> are the drawings, pages <1/> the specifications. Fix it on the project's Documents tab if that's wrong."} c={[g.drawings, g.specifications]} /></span>
        </div>
      ))}
      {(r.filled || []).length > 0 && <div className="pf-muted">{tx("Filled in from the email:")}{" "}{r.filled.map((k) => FILLED[k] || k.replace(/_/g, " ")).join(", ")}.</div>}
      {(r.links_refused || []).length > 0 && <div>{tx("Links not fetched:")}{" "}{r.links_refused.map((l) => l.why).join("; ")}</div>}
      {r.project_id && r.documents_added > 0 && <DocumentsReady projectId={r.project_id} initial={action.readiness || null} showOpen={false} />}
      {r.project_id && !r.documents_added && <div>{tx("No documents came with it. Add the plans on the project's Documents tab.")}</div>}
    </div>
  );
}


const KIND_LABEL = { bid_invite: tx("Bid invite"), bid_update: tx("Bid date change"), addendum: tx("Addendum"), rfi: "RFI",
  correspondence: tx("GC mail"), plan_room_notice: tx("Plan-room notice"), other: tx("Not job mail") };

// Automatic job-mail ingestion (backend/mail_ingest): what it did with this message, or the one question it asks.
function IngestCard({ ingest, busy, onAnswer, onUndo }) {
  const d = ingest.decision || {};
  const names = ingest.candidate_names || {};
  const kind = KIND_LABEL[d.kind] || d.kind;
  if (ingest.state === "filed") {
    const a = ingest.applied || {};
    const gone = ingest.job_exists === false;   // the job was deleted after this message was filed to it
    const name = gone ? "a job that has since been deleted" : names[a.project_id] || ingest.job_name || (a.created ? "a new job" : "its job");
    return (
      <div className="pf-action" data-testid="ingest-filed" style={{ gap: 6 }}>
        <strong>{a.created ? tx("Started a job: {{name}}", { name }) : tx("Filed to {{name}}", { name })}</strong>
        <div className="pf-muted">{kind} · {d.why}</div>
        {(a.changed || []).length > 0 && <div>{tx("Updated on the job:")}{" "}{a.changed.join(", ").replace(/_/g, " ")}</div>}
        <div className="pf-row" style={{ gap: 8 }}>
          {a.project_id && !gone && <a className="ot-btn ot-btn-sm" href={`/projects/${encodeURIComponent(a.project_id)}`}>{tx("Open the job")}</a>}
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={onUndo}>{tx("Undo")}</button>
        </div>
      </div>
    );
  }
  if (ingest.state === "asked" || ingest.state === "undone" || ingest.state === "failed") {
    const cands = (d.candidates || []).filter((c) => names[c[0]]).slice(0, 3);
    const best = d.job && d.job !== "new" ? d.job : "";
    return (
      <div className="pf-action" data-testid="ingest-question" style={{ gap: 6 }}>
        <strong>{d.kind === "bid_invite" ? tx("Start a job from this invite?") : tx("Which job is this for?")}</strong>
        <div className="pf-muted">{tx("Best guess:")}{" "}{kind}{best && names[best] ? ` for ${names[best]}` : ""} · {d.why}</div>
        <div className="pf-row" style={{ gap: 8, flexWrap: "wrap" }}>
          {best && names[best] && <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={() => onAnswer(best)}>{tx("File to")}{" "}{names[best]}</button>}
          {cands.filter((c) => c[0] !== best).map((c) => <button key={c[0]} type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => onAnswer(c[0])}>{tx("File to")}{" "}{names[c[0]]}</button>)}
          {(d.kind === "bid_invite" || d.job === "new") && <button type="button" className={best ? "ot-btn ot-btn-sm" : "ot-btn ot-btn-sm ot-btn-primary"} disabled={busy} onClick={() => onAnswer("new")}>{tx("Start a new job")}{d.fields?.project_name ? `: ${d.fields.project_name}` : ""}</button>}
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => onAnswer("ignore")}>{tx("Not job mail")}</button>
        </div>
      </div>
    );
  }
  if (ingest.state === "ignored") return <div className="pf-muted" data-testid="ingest-ignored">{tx("Not job mail:")}{" "}{d.why || "answered"}</div>;
  return null;
}

// The one action a message offers (backend/inbox_actions.py). Proposed until the person clicks; then what it did.
function ActionCard({ action, busy, onRun, why }) {
  const [pick, setPick] = useState(action.project_id || "");
  const r = action.result || {};
  if (action.state === "done" && action.kind === "start_project") return <StartedCard action={action} />;
  if (action.state === "done") {
    return (
      <div className="pf-action" style={{ gap: 6 }}>
        <strong>{tx("Done:")}{" "}{action.title}</strong>
        {r.project_id && !r.project_deleted && <Link className="ot-link" to={`/projects/${encodeURIComponent(r.project_id)}`}>{tx("Open the project")}</Link>}
        {r.project_deleted && <div className="pf-muted">{tx("This project has since been deleted.")}</div>}
        {r.documents_added > 0 && <div>{r.documents_added} {" "}<Tx k={"document<0/> added; the plans are being read."} c={[r.documents_added === 1 ? "" : "s"]} /></div>}
        {r.summary && <div><strong>{tx("What changed:")}</strong> {r.summary}</div>}
        {(r.scope_changes || []).length > 0 && <ul style={{ margin: 0, paddingLeft: 18 }}>{r.scope_changes.map((c, i) => <li key={i}>{c}</li>)}</ul>}
        {(r.revised || []).length > 0 && <div>{tx("New revisions:")}{" "}{r.revised.join(", ")}</div>}
        {(r.sheets || []).length > 0 && <div>{tx("Sheets in the addendum:")}{" "}{r.sheets.join(", ")}</div>}
        {action.kind === "apply_quote" && (r.applied || []).length > 0 && <div>{tx("Prices applied:")}{" "}{r.applied.map((a) => `${a.label} ${money(a.price)}/${a.unit || "unit"}`).join("; ")}</div>}
        {(r.not_applied || []).length > 0 && <div>{tx("Not applied:")}{" "}{r.not_applied.map((a) => `${a.item} (${a.why || tx("no match")})`).join("; ")}</div>}
        {(r.links_refused || []).length > 0 && <div>{tx("Links not fetched:")}{" "}{r.links_refused.map((l) => l.why).join("; ")}</div>}
        {action.kind === "apply_sub_quote" && (r.applied || []).length > 0 && (
          <div>{tx("Added:")}{" "}{r.applied.map((a) => `${a.line} ${a.amount === null || a.amount === undefined ? tx("(unpriced)") : money(a.amount)}`).join("; ")}</div>
        )}
        {action.kind === "apply_sub_quote" && (r.addenda?.recorded || []).length > 0 && (r.addenda.missing || []).length > 0 && (
          <div role="status" data-addenda-lag style={{ color: "var(--c-danger)", fontWeight: 600 }}>{!r.addenda.stated ? tx("Addenda not stated")
            : r.addenda.missing.length === 1 ? tx("Addendum {{n}} not confirmed", { n: r.addenda.missing[0] }) : tx("Addenda {{list}} not confirmed", { list: r.addenda.missing.join(", ") })}</div>)}
        {r.unpriced && <div>{tx("The mail states no base amount: enter it on the Estimate tab.")}</div>}
        {r.already_won && <div>{tx("This project was already won; its first award is kept.")}</div>}
        {r.award && r.status === "won" && <div>{tx("Won")}{r.award.total !== null && r.award.total !== undefined ? ` at ${money(r.award.total)}` : ""}{r.award.po_number ? " " + tx("· PO {{po_number}}", { po_number: r.award.po_number }) : ""}</div>}
        {r.customer_po && <div>PO {r.customer_po.number || tx("(no number)")}{r.customer_po.amount !== null ? ` · ${money(r.customer_po.amount)}` : ""}{r.customer_po.retainage_pct !== null && r.customer_po.retainage_pct !== undefined ? " " + tx("· {{retainage_pct}}% retainage", { retainage_pct: r.customer_po.retainage_pct }) : ""}{r.marked_won ? " " + tx("· project marked won") : ""}</div>}
        {r.change_order && <div>{r.change_order.id}: {r.change_order.title}{" "}{tx("(draft). Price it under Change orders on the Estimate tab.")}</div>}
        {r.bid_result && <div>{tx("Recorded:")}{" "}{r.bid_result.result}{r.bid_result.note ? ` (${r.bid_result.note})` : ""}</div>}
        {action.kind === "add_schedule_note" && <div>{(r.added || []).length ? tx("On the timeline: {{map2}}", { map2: r.added.map((e) => `${e.what} ${e.date}`).join("; ") }) : tx("Those dates were already on the timeline.")}</div>}
        {action.kind === "acknowledge_po" && <div>{r.po_number} {" "}<Tx k={"is <0/><1/>. See it under Purchasing on the Estimate tab."} c={[String(r.status || "").replace(/_/g, " "), r.expected_date ? " " + tx("· expected {{expected_date}}", { expected_date: r.expected_date }) : ""]} /></div>}
        {(r.kept_files || []).length > 0 && action.kind !== "apply_quote" && <div>{tx("Kept with the project:")}{" "}{r.kept_files.join(", ")}</div>}
      </div>
    );
  }
  const needsProject = action.kind !== "start_project" && !action.project_id;
  return (
    <div className="pf-action">
      <strong>{action.title}</strong>
      <div className="pf-muted">{action.detail}</div>
      {(action.quote_lines || []).length > 0 && (
        <div>{action.quote_lines.map((q) => `${q.item}: ${money(q.price)}/${q.unit || "unit"}`).join(" · ")}</div>
      )}
      {action.sub && (action.sub.alternates || []).length > 0 && (
        <div>{tx("Alternates:")}{" "}{action.sub.alternates.map((a) => `${a.label || a.description}${a.amount !== null && a.amount !== undefined ? ` ${money(a.amount)}` : " " + tx("(no amount stated)")}`).join(" · ")}</div>
      )}
      {action.sub && (action.sub.exclusions || []).length > 0 && <div>{tx("Exclusions:")}{" "}{action.sub.exclusions.join("; ")}</div>}
      {action.award && (action.award.po_number || action.award.retainage_pct !== null) && (
        <div>{action.award.po_number ? `PO ${action.award.po_number}` : ""}{action.award.retainage_pct !== null && action.award.retainage_pct !== undefined ? " " + tx("· {{retainage_pct}}% retainage", { retainage_pct: action.award.retainage_pct }) : ""}{action.award.scope_note ? ` · ${action.award.scope_note}` : ""}</div>
      )}
      {action.change_order && action.change_order.co_title && <div>{action.change_order.co_title}{action.change_order.co_amount !== null && action.change_order.co_amount !== undefined ? " " + tx("· stated {{money}}", { money: money(action.change_order.co_amount) }) : ""}</div>}
      {action.result && action.result.note && <div>{tx("Note:")}{" "}{action.result.note}</div>}
      {action.ack && (action.ack.backorders || []).length > 0 && <div>{tx("Backordered:")}{" "}{action.ack.backorders.join("; ")}</div>}
      {action.fields && (action.fields.bid_packages || []).length > 0 && <div>{tx("Bid packages:")}{" "}{action.fields.bid_packages.join(", ")}</div>}
      {action.fields && action.fields.bid_due_date && <div>{tx("Bids due")}{" "}{action.fields.bid_due_date}{action.fields.bid_due_time ? ` at ${action.fields.bid_due_time}` : ""}</div>}
      {(action.files || []).length > 0 && <div>{tx("Files:")}{" "}{action.files.join(", ")}</div>}
      {(action.links || []).length > 0 && <div>{tx("Links:")}{" "}{action.links.length}</div>}
      {needsProject && (
        <label style={{ display: "flex", gap: 8, alignItems: "center" }}>{tx("Project")}
          <select className="ot-input" value={pick} onChange={(e) => setPick(e.target.value)}>
            <option value="">{tx("Choose…")}</option>
            {(action.candidates || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
      )}
      <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || (needsProject && !pick)}
          onClick={() => onRun(action.kind, pick)}>{busy ? tx("Working…") : action.title}</button>
        <span className="pf-muted">{action.kind === "start_project" ? tx("The plans and specs start reading as soon as you click.") : tx("Nothing happens until you click.")}</span>
      </div>
      {why && <div className="pf-muted">{why}</div>}
    </div>
  );
}

export default function Inbox() {
  const [params, setParams] = useSearchParams();
  const openId = params.get("m") || "";
  const filter = ["unread", "archived"].includes(params.get("show")) ? params.get("show") : "all";
  const [box, setBox] = useState(null);
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState({ sync: false, apply: false, triage: false, action: false });
  const [err, setErr] = useState("");
  // Automatic job-mail ingestion (filing and reading job mail) is the Mail ingestion paid feature: a 402, or the
  // account saying it is off, shows PaidFeatureLocked where the feature would be. Connecting, reading and sending from a mailbox stay free.
  const [lock, setLock] = useState(null);
  const ka = usePaidFeatures();
  const lockedOr = (e, fallback) => { if (paidFeatureOf(e)) { setLock(paidFeatureOf(e)); return true; } fallback?.(e); return false; };
  const [auto, setAuto] = useState(null);   // Settings → Mail → Auto-import (null until read)
  const [autoBusy, setAutoBusy] = useState(false);
  const [mail, setMail] = useState(undefined);   // mailbox providers: can a mailbox be connected on this server?
  const listRef = useRef(null);
  useEffect(() => { api.mailboxes().then(setMail, () => setMail(null)); }, []);
  const setFilter = (f) => setParams((p) => { const q = new URLSearchParams(p); if (f === "all") q.delete("show"); else q.set("show", f); return q; }, { replace: true });
  const openMsg = (id) => setParams((p) => { const q = new URLSearchParams(p); if (id) q.set("m", id); else q.delete("m"); return q; }, { replace: !!openId && !!id });

  useEffect(() => {
    let live = true;
    api.getSettings().then((s) => { if (live) setAuto(s?.inbox_actions === "off" ? "actions_off" : (s?.inbox_auto_import || "on")); })
      .catch(() => { if (live) setAuto(null); });
    return () => { live = false; };
  }, []);

  async function flipAuto(on) {
    setAutoBusy(true);
    const was = auto;
    setAuto(on ? "on" : "off");
    try {
      await api.saveSettings({ inbox_auto_import: on ? "on" : "off" });
      toast.success(on ? tx("Auto-import is on. New bid invites with plans or specs become projects and start reading on their own.")
        : tx("Auto-import is off. Bid invites wait here with a Start project button."), { key: "inbox-auto" });
    } catch (e) {
      setAuto(was);
      if (lockedOr(e)) { setAutoBusy(false); return; }
      toast.error(/admin/i.test(e.message || "") ? tx("Only a company admin can change auto-import.") : e.message, { key: "inbox-auto" });
    }
    setAutoBusy(false);
  }

  const [limit, setLimit] = useState(100);   // how many messages are loaded: the newest first, more on request
  const load = useCallback(async () => {
    try {
      setBox(await api.inbox({ unread: filter === "unread", archivedOnly: filter === "archived", limit }));
      setErr("");
    } catch (e) { if (!lockedOr(e)) setErr(e.message); setBox((b) => b || { messages: [], unread: 0 }); }
  }, [filter, limit]);

  useEffect(() => { load(); return pollWhileVisible(load, 60000); }, [load]);

  useEffect(() => {
    if (!openId) { setMsg(null); return; }
    let live = true;
    (async () => {
      try {
        const m = await api.inboxMessage(openId);
        if (!live) return;
        setMsg(m);
        if (!m.read) { await api.markInbox(openId, { read: true }); window.dispatchEvent(new Event("otp-inbox-changed")); load(); }
      } catch (e) { if (live) toast.error(e.message, { key: "inbox-open" }); }
    })();
    return () => { live = false; };
  }, [openId, load]);

  async function sync() {
    setBusy((b) => ({ ...b, sync: true }));
    try {
      const r = await api.syncInbox();
      toast.info(r.new ? tx("{{new}} new message{{v1}}.", { new: r.new, v1: r.new === 1 ? "" : "s" }) : tx("Nothing new."), { key: "inbox-sync" });
      await load();
      window.dispatchEvent(new Event("otp-inbox-changed"));
    } catch (e) { lockedOr(e, (x) => toast.error(x.message, { key: "inbox-sync" })); }
    setBusy((b) => ({ ...b, sync: false }));
  }

  async function mark(fields) {
    try {
      const was = msg;
      setMsg(await api.markInbox(msg.id, fields)); await load(); window.dispatchEvent(new Event("otp-inbox-changed"));
      if ("archived" in fields) {
        toast.info(fields.archived ? tx("Archived.") : tx("Moved back to the inbox."), { key: "inbox-archive", action: { label: tx("Undo"), onClick: async () => {
          try { await api.markInbox(was.id, { archived: !fields.archived }); await load(); window.dispatchEvent(new Event("otp-inbox-changed")); } catch (e) { toast.error(e.message); }
        } } });
      }
    } catch (e) { toast.error(e.message, { key: "inbox-mark" }); }
  }

  async function retriage() {
    setBusy((b) => ({ ...b, triage: true }));
    try { const r = await api.triageInbox(msg.id); setMsg((m) => ({ ...m, triage: r.triage })); if (!r.triage) toast.warn(tx("The assistant couldn't read this one. Check that Kentucky AI is set up under Settings → Account & AI."), { key: "inbox-triage", action: { label: tx("Open Account & AI"), onClick: () => { window.location.assign("/library#account-ai"); } } }); }
    catch (e) { lockedOr(e, (x) => toast.error(x.message, { key: "inbox-triage" })); }
    setBusy((b) => ({ ...b, triage: false }));
  }

  async function applyToRfi() {
    const t = msg.thread;
    if (!t?.project_id || !t?.ref_id) return;
    setBusy((b) => ({ ...b, apply: true }));
    try {
      await api.edit(t.project_id, "rfi", { id: t.ref_id, fields: { answer: msg.triage?.resolution || "", status: "partial" } });
      toast.success(tx("Answer saved on the RFI and marked partly answered. Review it there, then resolve it."), { key: "inbox-rfi",
        action: { label: tx("Open the RFI"), onClick: () => { window.location.assign(`/projects/${encodeURIComponent(t.project_id)}#rfis`); } } });
    } catch (e) { toast.error(e.message, { key: "inbox-rfi" }); }
    setBusy((b) => ({ ...b, apply: false }));
  }

  async function answerIngest(choice) {
    setBusy((b) => ({ ...b, action: true }));
    try {
      await api.answerIngest(msg.id, choice);
      setMsg(await api.inboxMessage(msg.id));
      window.dispatchEvent(new Event("otp-projects-changed"));
      if (choice !== "ignore") toast.success(tx("Filed."), { key: "inbox-ingest" });
    } catch (e) { lockedOr(e, (x) => toast.error(x.message, { key: "inbox-ingest" })); }
    setBusy((b) => ({ ...b, action: false }));
  }

  async function undoIngest() {
    setBusy((b) => ({ ...b, action: true }));
    try {
      await api.undoIngest(msg.id);
      setMsg(await api.inboxMessage(msg.id));
      window.dispatchEvent(new Event("otp-projects-changed"));
      toast.info(tx("Undone. Tell it where this message goes."), { key: "inbox-ingest" });
    } catch (e) { toast.error(e.message, { key: "inbox-ingest" }); }
    setBusy((b) => ({ ...b, action: false }));
  }

  async function runAction(kind, projectId) {
    setBusy((b) => ({ ...b, action: true }));
    try {
      await api.runInboxAction(msg.id, { kind, project_id: projectId || "" });
      setMsg(await api.inboxMessage(msg.id));
      window.dispatchEvent(new Event("otp-projects-changed"));
    } catch (e) { toast.error(e.message, { key: "inbox-action" }); }
    setBusy((b) => ({ ...b, action: false }));
  }

  // J/K or ↑/↓ move through the messages and open each one.
  function onListKey(e) {
    const d = e.key === "ArrowDown" || e.key === "j" ? 1 : e.key === "ArrowUp" || e.key === "k" ? -1 : 0;
    if (!d || !box?.messages.length) return;
    e.preventDefault();
    const i = box.messages.findIndex((m) => m.id === openId);
    const next = box.messages[Math.max(0, Math.min(box.messages.length - 1, i + d))];
    if (next) { openMsg(next.id); requestAnimationFrame(() => listRef.current?.querySelector(`[data-msg="${CSS.escape(next.id)}"]`)?.focus()); }
  }

  const messages = box?.messages || [];
  const invites = messages.filter((m) => m.triage?.category === "bid_invite" && !m.action_done).length;
  const rfiReplies = messages.filter((m) => m.thread?.ref_id && m.thread?.kind !== "rfq").length;
  const loading = box === null;

  // Mail reaches this inbox only through a connected mailbox. Without one, "Check now" and the auto-import switch have
  // nothing to act on, so they are not shown; the page points to connecting a mailbox instead.
  const connected = (mail?.mine || []).length + (mail?.shared || []).length > 0;
  const receiving = connected;
  const canConnect = emailPossible(mail);
  const mailCell = canConnect
    ? { label: tx("Mail"), value: tx("Not connected"), tone: "muted", note: tx("connect a mailbox to receive"), href: "/library?focus=set-mailbox#account", title: tx("Connect your mailbox") }
    : { label: tx("Mail"), value: tx("Not set up"), tone: "muted", note: tx("mail is off in this copy") };
  const hasMail = inboxHasMail({ connected, messages: messages.length, total: box?.total || 0, ingestion: ka.loaded && ka.mail_ingestion });
  const cells = loading || mail === undefined ? loadingCells(["Inbox", "Bid invites waiting", "RFI replies", "Auto-import"]) : !hasMail ? [
    { label: tx("Inbox"), value: tx("No mail yet"), lead: true, tone: "muted", note: tx("nothing arrives until mail is on") },
    { label: tx("RFI replies"), value: tx("None yet"), tone: "muted", note: tx("answers to your RFIs") },
    mailCell,
  ] : [
    { label: tx("Inbox"), value: box.unread ? tx("{{unread}} unread", { unread: box.unread.toLocaleString(appLocale()) }) : tx("All read"), lead: true,
      note: filter === "archived" ? tx("showing archived") : filter === "unread" ? tx("{{plural}} unread", { plural: plural(box.total > messages.length ? box.total : messages.length, "message") }) : plural(box.total > messages.length ? box.total : messages.length, "message") },
    { label: tx("Bid invites waiting"), value: invites ? plural(invites, "invite") : tx("None"), status: invites ? "needs" : undefined, tone: invites ? "default" : "muted", note: invites ? tx("not started yet") : tx("nothing to start") },
    { label: tx("RFI replies"), value: rfiReplies ? plural(rfiReplies, "reply", "replies") : tx("None yet"), tone: rfiReplies ? "default" : "muted", note: tx("answers to your RFIs") },
    { label: tx("Auto-import"), ...autoImportCell(auto, { loaded: ka.loaded, added: ka.mail_ingestion }) },
  ];

  const list = (
    <div className="pf-inbox-list" ref={listRef} onKeyDown={onListKey} >
      {loading ? <LoadingTable rows={6} cols={[100]} label={tx("Loading mail")} />
        : messages.length === 0 ? (
          filter === "all"
            ? <EmptyState size="panel" icon="inbox" title={tx("No mail yet")} style={{ border: 0, borderRadius: 0, minHeight: "100%" }}
                body={connected
                  ? <>{tx("Bid invites, addenda and GC threads from your connected mailbox land here, and replies to RFIs you email from a project come back on their own.")}</>
                  : emailPossible(mail)
                    ? <>{tx("Connect your Outlook or Microsoft 365 mailbox: bid invites, addenda and the replies to the RFIs and RFQs you send come in here. Gmail is coming soon.")}</>
                    : <>{tx("Mail isn't turned on for this copy of OpenTakeoff, so nothing arrives here. You can still start a bid from New project, and RFIs go out from your own email.")}</>}
                action={connected ? { label: tx("Check now"), onClick: sync, icon: "refresh" }
                  : emailPossible(mail) ? { label: tx("Connect my mailbox"), to: "/library?focus=set-mailbox#account", icon: "inbox" }
                  : { label: tx("New project"), to: "/projects/start", icon: "plus" }}
                secondary={connected || emailPossible(mail) ? { label: tx("Start a project instead"), to: "/projects/start" } : { label: tx("Mail settings"), to: "/library?focus=set-mailbox#account" }} />
            : <EmptyState size="inline" mark="done" title={filter === "unread" ? tx("Nothing unread") : tx("Nothing archived")} style={{ border: 0, borderRadius: 0, minHeight: 240 }}
                action={{ label: tx("Show all mail"), onClick: () => setFilter("all") }} />
        ) : <div role="listbox" aria-label={tx("Messages")} style={{ display: "contents" }}>{messages.map((m) => (
          <button key={m.id} type="button" className="pf-inbox-row" data-msg={m.id} role="option" aria-selected={m.id === openId}
            onClick={() => openMsg(m.id)} aria-current={m.id === openId ? "true" : undefined} data-unread={m.read ? undefined : ""}>
            {!m.read && <span className="pf-unread" aria-label={tx("Unread")} role="img" />}
            <span className="pf-inbox-line"><b>{sender(m.from)}</b><time dateTime={m.received_at}>{when(m.received_at)}</time></span>
            <div className="pf-inbox-subj">{m.subject || tx("(no subject)")}</div>
            <div className="pf-inbox-prev">{m.triage?.summary || m.preview}</div>
            <div className="pf-inbox-tags">
              {m.triage?.category && <span className="pf-chip">{CATEGORY[m.triage.category] ? tx(CATEGORY[m.triage.category]) : m.triage.category}</span>}
              {m.thread?.kind === "rfq" ? <span className="pf-chip">{tx("RFQ reply")}</span> : m.thread?.ref_id && <span className="pf-chip">{tx("RFI reply")}</span>}
              {m.action_done?.kind === "start_project" && <span className="pf-chip" data-tone="accent">{m.action_done.auto ? tx("Imported") : tx("Project started")}</span>}
              {m.files.length > 0 && <span className="pf-chip"><Icon name="paperclip" size={11} />{m.files.length}</span>}
            </div>
          </button>
        ))}</div>}
      {!loading && box.total > messages.length && (
        <div style={{ padding: 12, textAlign: "center" }}>
          <span className="pf-muted"><Tx k={"Showing the newest <0/> of"} c={[messages.length]} />{" "} {box.total}. </span>
          {limit < 500
            ? <button type="button" className="ot-btn ot-btn-sm" onClick={() => setLimit((n) => Math.min(500, n + 200))}>{tx("Show older mail")}</button>
            : <span className="pf-muted">{tx("Older mail is filed to its jobs.")}</span>}
        </div>)}
    </div>
  );

  const reader = (
    <div className="pf-inbox-read" aria-live="polite">
      {!msg ? (
        <EmptyState size="panel" mark="none" title={messages.length ? tx("Pick a message to read it") : tx("Nothing to read yet")} style={{ border: 0, borderRadius: 0, minHeight: "100%" }}
          body={messages.length ? <>{tx("The assistant reads each message as it arrives: a summary, the next step and, for an RFI answer, the resolution it implies. Nothing it suggests happens until you click.")}</> : tx("New mail is checked every few minutes.")}
          action={messages.length ? { label: tx("Open the newest"), onClick: () => openMsg(messages[0].id) } : receiving ? { label: busy.sync ? tx("Checking…") : tx("Check now"), onClick: sync, icon: "refresh" } : undefined} />
      ) : (
        <div className="pf-inbox-read-in">
          <button type="button" className="ot-btn ot-btn-ghost ot-btn-sm pf-back" onClick={() => openMsg("")}><Icon name="chevronLeft" size={14} />{tx("All messages")}</button>
          <div>
            <h2>{msg.subject || tx("(no subject)")}</h2>
            <div className="pf-inbox-from">
              <span>{tx("From")}{" "}<b>{msg.from}</b> · {new Date(msg.received_at).toLocaleString(appLocale())}</span>
              {!msg.authenticated && <span className="pf-chip" style={{ color: "var(--set-needs)" }} title={tx("The sender's domain did not pass SPF or DKIM")}><StatusMark status="needs" decorative size="sm" />{tx("Unverified sender")}</span>}
            </div>
            {msg.thread?.project_id && !msg.thread.project_deleted && (
              <div className="pf-inbox-from">
                {tx("Reply to")}{" "}{msg.thread.ref_id ? <>RFI <code>{msg.thread.ref_id}</code>{" "}{tx("on")}{" "}</> : tx("the open RFIs on") + " "}
                <Link className="ot-link" to={`/projects/${encodeURIComponent(msg.thread.project_id)}#rfis`}>{tx("this project")}</Link>
              </div>
            )}
          </div>

          <div className="pf-ai">
            <div className="pf-ai-head">
              <Icon name="sparkle" size={14} /><b>{tx("Assistant")}</b>
              {msg.triage?.category && <span className="pf-chip">{CATEGORY[msg.triage.category] ? tx(CATEGORY[msg.triage.category]) : msg.triage.category}</span>}
            </div>
            {msg.triage ? (<>
              <div>{msg.triage.summary}</div>
              {msg.triage.action && <div><strong>{tx("Next step:")}</strong> {msg.triage.action}</div>}
              {msg.triage.resolution && (<>
                <div><strong>{tx("Suggested RFI answer:")}</strong> {msg.triage.resolution}</div>
                {msg.thread?.ref_id && (
                  <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" style={{ alignSelf: "flex-start" }} disabled={busy.apply} onClick={applyToRfi}>
                    {busy.apply ? tx("Saving…") : tx("Use as the RFI answer")}
                  </button>
                )}
              </>)}
            </>) : (
              <div className="pf-muted" style={{ display: "flex", gap: 10, alignItems: "center" }}>
                {tx("Not read yet.")}
                <button type="button" className="ot-btn ot-btn-sm" onClick={retriage} disabled={busy.triage}>{busy.triage ? tx("Reading…") : tx("Read it now")}</button>
              </div>
            )}
          </div>

          {msg.ingest && <IngestCard ingest={msg.ingest} busy={busy.action} onAnswer={answerIngest} onUndo={undoIngest} />}
          {msg.action && !(msg.ingest && msg.action.kind === "start_project" && msg.action.state !== "done") && <ActionCard key={msg.id} action={msg.action} busy={busy.action} onRun={runAction} why={notImportedWhy(msg, msg.action)} />}

          {msg.files.length > 0 && (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {msg.files.map((f) => f.skipped ? (
                <span key={f.name} className="ot-btn ot-btn-sm" aria-disabled="true" style={{ opacity: 0.75, cursor: "default" }}
                  title={tx("Too large to keep here. Open the original in your mailbox to get it.")}>
                  <Icon name="paperclip" size={14} />{f.name} <span className="pf-muted">{Math.max(1, Math.round(f.size / 1048576))}{" "}{tx("MB, not kept: open it in your mailbox")}</span>
                </span>
              ) : (
                <a key={f.name} className="ot-btn ot-btn-sm" href={`/api/inbox/${encodeURIComponent(msg.id)}/files/${encodeURIComponent(f.name)}`} target="_blank" rel="noreferrer">
                  <Icon name="paperclip" size={14} />{f.name} <span className="pf-muted">{Math.max(1, Math.round(f.size / 1024))}{" "}{tx("KB")}</span>
                </a>
              ))}
            </div>
          )}

          <pre className="pf-inbox-body">{msg.body}</pre>

          <div className="pf-inbox-foot">
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => mark({ read: !msg.read })}>{msg.read ? tx("Mark unread") : tx("Mark read")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => mark({ archived: !msg.archived })}><Icon name="archive" size={14} />{msg.archived ? tx("Move to inbox") : tx("Archive")}</button>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <PageFrame className="pf pf-inbox-frame" mainLabel={tx("Inbox")}
      titleBlock={{ cells, label: tx("Inbox summary"), actions: receiving || loading || mail === undefined
        ? <button type="button" className="ot-btn" onClick={sync} disabled={busy.sync || loading}><Icon name="refresh" size={15} />{busy.sync ? tx("Checking…") : tx("Check now")}</button>
        : null /* no mail service: the empty state below says how mail gets set up, with its one action */ }}>
      <div className="pf-body" style={{ paddingBottom: 12, gap: 12 }}>
        <SetupPrompt step="email" />
        {err && <ErrorState size="inline" title={tx("The inbox didn't load")} error={err} onRetry={load} />}
        {lock && <PaidFeatureLocked feature={lock.feature || "mail_ingestion"} detail={lock} onClose={() => setLock(null)} />}
        <div className="pf-bar">
          <ViewTabs label={tx("Show")} value={filter} onChange={setFilter}
            views={[{ id: "all", label: tx("All mail") }, { id: "unread", label: tx("Unread") }, { id: "archived", label: tx("Archived") }]} />
          <span className="pf-spacer" />
        </div>
        {!lock && ka.loaded && !ka.mail_ingestion && connected && <PaidFeatureLocked feature="mail_ingestion" compact />}
        {auto && auto !== "actions_off" && receiving && (!ka.loaded || ka.mail_ingestion) && (
          <div className="pf-switch">
            <input id="inbox-auto-import" type="checkbox" role="switch" checked={auto === "on"} disabled={autoBusy}
              onChange={(e) => flipAuto(e.target.checked)} aria-describedby="inbox-auto-import-help" />
            <label htmlFor="inbox-auto-import" style={{ cursor: "pointer" }}>
              <b>{tx("Auto-import bid invites")}{" "}{auto === "on" ? tx("is on") : tx("is off")}</b>
              <p id="inbox-auto-import-help">
                {auto === "on"
                  ? tx("A bid invite becomes a job with its GC, bid date and time zone, address, contact and links; addenda, bid-date changes, RFIs and GC mail are filed to their jobs. When it isn't sure, it asks you here with one click, and every filing can be undone. Quotes and awards still wait for your click.")
                  : tx("Bid invites wait here with a Start a new job button; other job mail is still filed to its job. Turn this on to have invites become jobs on their own.")}
              </p>
            </label>
          </div>
        )}
      </div>
      <div className="pf-inbox" data-reading={openId ? "" : undefined} data-empty={!loading && filter === "all" && !messages.length ? "" : undefined}>
        {list}
        {!(!loading && filter === "all" && !messages.length) && reader}
      </div>
    </PageFrame>
  );
}
