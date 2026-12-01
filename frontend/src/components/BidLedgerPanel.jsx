import { formatMoney } from "../lib/displayFormat.js";
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { isBidLocked } from "../lib/bidLock.js";
import { revealEstimateSection } from "../lib/estimatingWorkspace.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const money = (n, currency = "USD") => formatMoney(n || 0, currency);

export default function BidLedgerPanel({ id, project, priced, onPriced }) {
  const [saved, setSaved] = useState(null);
  const [live, setLive] = useState(null);
  const [reason, setReason] = useState("");
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [reload, setReload] = useState(0);
  const saving = useRef(false);
  const request = useRef(0);
  const locked = isBidLocked(project);
  useEffect(() => {
    const token = ++request.current;
    if (!locked) { setSaved(null); setLive(null); setLoadErr(""); setLoading(false); return; }
    setLoading(true); setLoadErr("");
    Promise.all([api.pricedEstimate(id), api.pricedEstimate(id, true)]).then(([frozen, working]) => {
      if (token === request.current) { setSaved(frozen.freeze ? frozen : null); setLive(working); }
    }).catch((e) => { if (token === request.current) setLoadErr(e.message); })
      .finally(() => { if (token === request.current) setLoading(false); });
    return () => { if (token === request.current) request.current++; };
  }, [id, locked, priced, project?.materials, reload]);
  if (!locked || (!saved && !loadErr)) return null;
  const frozen = saved?.freeze;
  const currency = saved?.currency || "USD";
  const delta = live && saved ? live.totals.bid_total - saved.totals.bid_total : 0;
  async function reprice(e) {
    e.preventDefault();
    if (saving.current || loading || loadErr || !frozen?.verified || !reason.trim()) return;
    saving.current = true; request.current++; setBusy(true); setErr("");
    try {
      // The mutation returns the exact saved bid. A later read failure must not
      // turn a successful write into a retry that creates another bid number.
      const receipt = await api.repriceBid(id, reason, frozen.number);
      const next = { ...receipt.priced, freeze: receipt.freeze };
      setSaved(next); onPriced(next); setEditing(false); setReason("");
    } catch (error) {
      if (error.detail?.code === "bid_changed") { setErr(""); setLoadErr(error.message); setEditing(false); }
      else setErr(error.message);
    }
    finally { saving.current = false; setBusy(false); }
  }
  return <section className="ot-card" aria-label={tx("Frozen bid")}>
    <div className="ot-card-head"><div><h2>{frozen?.reason === "Award" ? tx("Frozen at award") : tx("Frozen at submission")}</h2>
      {saved && <p><Tx k={"Bid #<0/> · <1/> · hash <2/> · live differs by"} c={[frozen.number, money(saved.totals.bid_total, currency), <span title={frozen.seal}>{frozen.seal?.slice(0, 12)}</span>]} />{" "} {money(delta, currency)}</p>}</div>
      {saved && <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <button className="ot-btn ot-btn-sm" disabled={!live || busy || loading || !!loadErr} onClick={() => onPriced(priced?.freeze?.live ? saved : live)}>{priced?.freeze?.live ? tx("View frozen") : tx("View live")}</button>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => revealEstimateSection("versions")}>{tx("Compare line by line")}</button>
        <button className="ot-btn ot-btn-sm" disabled={busy || loading || !!loadErr || !frozen.verified} onClick={() => setEditing(!editing)}>{tx("Reprice…")}</button>
      </div>}</div>
    <div className="ot-card-body">
      <p className="ot-help">{tx("Exports keep this saved bid. Confirmed edits change the working estimate; Reprice saves a new bid number.")}</p>
      {frozen && !frozen.verified && <p role="alert" style={{ color: "var(--c-danger)" }}>{tx("The bid seal does not match. Restore the audited file before sending documents.")}</p>}
      {err && <p role="alert" style={{ color: "var(--c-danger)" }}>{err}</p>}
      {loadErr && <div><p role="alert" style={{ color: "var(--c-danger)" }}>{loadErr}</p>
        <button className="ot-btn ot-btn-sm" disabled={loading || busy} onClick={() => setReload((n) => n + 1)}>{tx("Retry bid")}</button></div>}
      {editing && <form onSubmit={reprice} style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "end" }}>
        <label className="ot-label" style={{ flex: 1 }}>{tx("Reason for repricing")}<input className="ot-input" required disabled={busy} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} placeholder={tx("Describe the reviewed estimate change")} /></label>
        <button className="ot-btn ot-btn-primary" disabled={busy || loading || !!loadErr || !reason.trim()}>{busy ? tx("Saving…") : tx("Save Bid #{{v1}} · {{money}}", { v1: frozen.number + 1, money: money(live?.totals.bid_total, currency) })}</button>
      </form>}
    </div>
  </section>;
}
