// Connected mailboxes (backend/mailbox_api.py, mailboxes/). scope="mine": the person's own Gmail / Outlook, on My
// account. scope="shared": the company's shared estimating mailbox, on Company → Mail (admins). Job mail from a
// connected mailbox comes into the Inbox; OpenTakeoff email (RFIs, RFQs) leaves from it, as a draft or sent,
// per Settings → Mail. Tokens never reach the browser: only the address, status and filter.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import Notice from "./Notice.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { connectedNotice } from "../lib/mailAutoImport.js";
import { tx, appLocale } from "../i18n/index.js";

const PROVIDER = { gmail: "Gmail", outlook: "Outlook / Microsoft 365" };
// Outlook and Microsoft 365 only for now (owner 2026-12-01): Gmail waits on Google's verification of the app.
const GMAIL_SOON = true;
const when = (t) => (t ? new Date(t * 1000).toLocaleString(appLocale()) : tx("not yet"));

function MailboxRow({ box, onChanged, setMsg }) {
  const [labels, setLabels] = useState(null);
  const [busy, setBusy] = useState("");
  // "Check now" files job mail into the Inbox: that is the Mail ingestion paid feature (a 402 says so here)
  const [lock, setLock] = useState(null);
  async function run(kind, fn) {
    setBusy(kind); setMsg({});
    try { await fn(); setLock(null); } catch (e) { if (paidFeatureOf(e)) setLock(paidFeatureOf(e)); else setMsg({ tone: "danger", text: e.message }); }
    setBusy("");
  }
  const loadLabels = () => run("labels", async () => setLabels((await api.mailboxLabels(box.id)).labels || []));
  const setMode = (mode) => run("filter", async () => {
    if (mode === "label" && !box.filter_label) { await loadLabels(); return; }
    await api.updateMailbox(box.id, { filter_mode: mode }); onChanged();
  });
  const pickLabel = (id) => run("filter", async () => {
    const lb = (labels || []).find((x) => x.id === id);
    await api.updateMailbox(box.id, { filter_mode: "label", filter_label: id, filter_label_name: lb?.name || id }); onChanged();
  });
  const label = box.provider === "gmail" ? "label" : "folder";
  return (
    <div className="ot-card" style={{ padding: 14, display: "flex", flexDirection: "column", gap: 10 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <Icon name="inbox" size={18} />
        <div style={{ minWidth: 0, flex: 1 }}>
          <div style={{ fontWeight: 600 }}>{box.address}</div>
          <div className="ot-help" style={{ margin: 0 }}>
            {PROVIDER[box.provider] || box.provider}{box.shared ? " · shared" : box.owner_name ? ` · ${box.owner_name}` : ""}{" "}{tx("· last checked")}{" "}{when(box.last_sync)}
            {" " + tx("· {{v1}} job message{{v2}} brought in, {{v3}} other{{v4}} left alone", { v1: box.kept || 0, v2: box.kept === 1 ? "" : "s", v3: box.skipped || 0, v4: box.skipped === 1 ? "" : "s" })}
          </div>
        </div>
        <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || box.status !== "connected"}
          onClick={() => run("sync", async () => { await api.syncMailbox(box.id); onChanged(); })}>
          <Icon name="refresh" size={15} />{busy === "sync" ? tx("Checking…") : tx("Check now")}</button>
        <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy}
          onClick={() => run("remove", async () => { await api.disconnectMailbox(box.id); onChanged(); setMsg({ tone: "positive", text: tx("{{address}} disconnected; its tokens are deleted. Mail already in the Inbox stays.", { address: box.address }) }); })}>
          <Icon name="trash" size={15} />{tx("Disconnect")}</button>
      </div>
      {lock && <PaidFeatureLocked feature={lock.feature || "mail_ingestion"} detail={lock} compact onClose={() => setLock(null)} />}
      {box.status !== "connected" && <Notice tone="warn">{tx("This mailbox needs connecting again")}{box.last_error ? `: ${box.last_error}` : "."}</Notice>}
      {box.status === "connected" && box.last_error && <Notice tone="warn">{box.last_error}</Notice>}
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
        <label className="ot-label" htmlFor={`mbx-mode-${box.id}`} style={{ margin: 0 }}>{tx("Bring in")}</label>
        <select id={`mbx-mode-${box.id}`} className="ot-input" style={{ maxWidth: 460 }} disabled={!!busy}
          value={box.filter_mode === "label" && box.filter_label ? "label" : "job"} onChange={(e) => setMode(e.target.value)}>
          <option value="job">{tx("Job mail only (bids, addenda, quotes, POs, known GCs and vendors)")}</option>
          <option value="label">{tx("Only mail in one")}{" "}{label}</option>
        </select>
        {box.filter_mode === "label" && box.filter_label && !labels && (
          <span className="ot-help" style={{ margin: 0 }}>{label}: <b>{box.filter_label_name || box.filter_label}</b>{" "}
            <button type="button" className="ot-btn ot-btn-sm" onClick={loadLabels} disabled={!!busy}>{tx("Change")}</button></span>)}
        {labels && (
          <select className="ot-input" style={{ maxWidth: 260 }} aria-label={tx("Choose the {{label}}", { label })} value={box.filter_label || ""} onChange={(e) => pickLabel(e.target.value)}>
            <option value="" disabled>{tx("Choose the")}{" "}{label}…</option>
            {labels.map((lb) => <option key={lb.id} value={lb.id}>{lb.name}</option>)}
          </select>)}
      </div>
    </div>
  );
}

// plumbing=false (company setup): say a sign-in is not turned on, without the OAuth redirect URI an estimator cannot use.
export default function MailboxSettings({ scope = "mine", plumbing = true }) {
  const [state, setState] = useState(null);
  const [msg, setMsg] = useState({});
  const [n, setN] = useState(0);
  const ka = usePaidFeatures();
  // local mode: one person on this computer, no server admin (Settings › Password reads the same flag)
  const [local, setLocal] = useState(false);
  useEffect(() => { api.authConfig().then((c) => setLocal(c?.provider === "local")).catch(() => {}); }, []);
  const reload = () => setN((x) => x + 1);
  useEffect(() => {
    let live = true;
    api.mailboxes().then((s) => { if (live) setState(s); }).catch((e) => { if (live) setMsg({ tone: "danger", text: e.message }); });
    return () => { live = false; };
  }, [n]);
  const [back, setBack] = useState(null);   // back from the provider's consent page (mailbox_api.mailbox_callback)
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const outcome = q.get("mailbox");
    if (!outcome) return;
    setBack({ outcome, why: q.get("why") || "" });
    q.delete("mailbox"); q.delete("why");
    const rest = q.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${rest ? `?${rest}` : ""}${window.location.hash}`);
  }, []);
  useEffect(() => {   // the "connected" line waits for the account answer: it says whether job mail is filed on its own
    if (!back || (back.outcome === "connected" && !ka.loaded)) return;
    if (back.outcome === "connected") setMsg({ tone: "positive", text: connectedNotice({ loaded: ka.loaded, added: ka.mail_ingestion }) });
    else if (back.outcome === "declined") setMsg({ tone: "warn", text: tx("The mailbox was not connected (the sign-in was cancelled).") });
    else setMsg({ tone: "danger", text: back.why || tx("The mailbox could not be connected.") });
    setBack(null);
  }, [back, ka.loaded, ka.mail_ingestion]);
  async function connect(provider) {
    setMsg({});
    try { const { url } = await api.connectMailbox(provider, scope === "shared"); window.location.assign(url); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
  }
  if (!state) return msg.text ? <Notice tone={msg.tone}>{msg.text}</Notice> : <div className="skeleton" style={{ height: 80, borderRadius: 12 }} />;
  const rows = scope === "shared" ? state.shared || [] : state.mine || [];
  const others = scope === "shared" ? state.others || [] : [];
  const configured = Object.entries(state.providers || {}).filter(([, p]) => p.configured).map(([k]) => k);
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <Notice tone={msg.tone} onClose={() => setMsg({})}>{msg.text}</Notice>
      {rows.map((b) => <MailboxRow key={b.id} box={b} onChanged={reload} setMsg={setMsg} />)}
      {!rows.length && (
        <p className="ot-help" style={{ margin: 0 }}>
          {scope === "shared"
            ? tx("Connect the company's shared estimating mailbox. Its job mail comes into the Inbox, and anyone without their own mailbox sends from it.")
            : tx("Connect your mailbox and bids, addenda, vendor quotes and purchase orders come into the Inbox on their own. RFIs and RFQs then go out from your own address, as drafts in your mailbox unless the company chose to send them.")}
          {" "}{tx("Personal mail is never brought in.")}
        </p>)}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {["outlook", "gmail"].map((p) => p === "gmail" && GMAIL_SOON
          ? <button key={p} type="button" className="ot-btn" disabled title={tx("Gmail is coming soon")}>{tx("Gmail: coming soon")}</button>
          : <button key={p} type="button" className="ot-btn" disabled={!configured.includes(p)} onClick={() => connect(p)}
            title={configured.includes(p) ? "" : local ? tx("Mail isn’t available yet") : tx("Not set up for this workspace yet")}>
            <Icon name="plus" size={15} />{tx("Connect")}{" "}{PROVIDER[p]}</button>)}
      </div>
      {GMAIL_SOON && <p className="ot-help" style={{ margin: 0 }} data-testid="mail-outlook-only">
        {tx("Job mail works with Outlook and Microsoft 365 for now. Gmail is coming soon.")}</p>}
      {configured.length === 0 && local && (
        // Gmail/Outlook waits on Google's and Microsoft's app security review. Bring-your-own isn't offered: a person
        // can't register their own OAuth app in the desktop app (owner 2026-11-21: say mail isn't available yet).
        <p className="ot-help" style={{ margin: 0 }} data-testid="mailbox-review">
          {tx("Mail isn't available yet. Until it is, start each bid from New project with its plans, and send RFIs and RFQs from your own email.")}
        </p>)}
      {configured.filter((p) => !(p === "gmail" && GMAIL_SOON)).length < (GMAIL_SOON ? 1 : 2) && !(configured.length === 0 && local) && (
        <p className="ot-help" style={{ margin: 0 }}>
          {configured.length ? `${PROVIDER[["gmail", "outlook"].find((p) => !configured.includes(p))]} sign-in` : tx("Mailbox sign-in")}{" "}{tx("is not set up for this workspace yet")}{plumbing
            ? <>{tx(": an admin adds the OAuth app's client ID and secret to the server (redirect URI")}{" "}<code style={{ overflowWrap: "anywhere" }}>{state.redirect_uri}</code>).</>
            : tx(". Whoever runs your OpenTakeoff server can turn it on; you can connect a mailbox later in Settings.")}
        </p>)}
      {others.length > 0 && (
        <>
          <p className="ot-help" style={{ margin: "6px 0 0" }}>{tx("Team members' own mailboxes (you can disconnect one, for example when someone leaves):")}</p>
          {others.map((b) => <MailboxRow key={b.id} box={b} onChanged={reload} setMsg={setMsg} />)}
        </>)}
    </div>
  );
}
