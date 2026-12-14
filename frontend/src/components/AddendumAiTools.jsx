// What an addendum says and what it changed (revisions plan 4.1-4.3), kept out of AddendaPanel so the record card only
// mounts it (one line each).
//
//   AddendumAiCard   per record: the FREE suggestions (sheet numbers and six-digit spec sections its own text names,
//                    cut into suggested items), and two PAID reads on the company's Kentucky AI models: the narrative
//                    into items (every sheet and section checked against the text) and "What changed for my trade" (every
//                    bullet names its sheet, region and whether the change is linework or text). Without the models the
//                    paid buttons show the locked card (402), never a smaller answer; the free part stays.
//   StagedAddenda    addenda job mail staged on this project (paid mail reading): their files wait outside the plan set
//                    until a person adds them; nothing is acknowledged.
//
// Server: backend/addendum_ai.py.
import { useEffect, useState } from "react";
import { request } from "../api.js";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { tx } from "../i18n/index.js";

const kindLabel = (k) => ({ drawing: tx("Drawing"), spec_section: tx("Spec section"), bid_form: tx("Bid form"), qa: tx("Q&A"),
  date_change: tx("Date change"), general: tx("General") })[k] || k;
const small = { fontSize: 13, color: "var(--ink-muted)" };
const enc = encodeURIComponent;

function Items({ items }) {
  if (!items?.length) return null;
  return (
    <ol className="aai-items" style={{ margin: "6px 0 0", paddingLeft: 20, display: "grid", gap: 4 }}>
      {items.map((it) => (
        <li key={it.id} data-item-kind={it.kind} style={{ fontSize: 13.5 }}>
          <strong>{kindLabel(it.kind)}</strong>
          {it.sheets?.length > 0 && <span style={{ fontFamily: "var(--f-mono)" }}>{" · "}{it.sheets.join(", ")}</span>}
          {it.spec_sections?.length > 0 && <span style={{ fontFamily: "var(--f-mono)" }}>{" · "}{it.spec_sections.join(", ")}</span>}
          {it.text && <div style={{ ...small, whiteSpace: "pre-wrap" }}>{it.text.length > 280 ? `${it.text.slice(0, 280)}…` : it.text}</div>}
        </li>
      ))}
    </ol>
  );
}

export function AddendumAiCard({ projectId, record }) {
  const [open, setOpen] = useState(false);
  const [sugg, setSugg] = useState(null);
  const [items, setItems] = useState(null);
  const [brief, setBrief] = useState(null);
  const [trade, setTrade] = useState("");
  const [busy, setBusy] = useState("");
  const [locked, setLocked] = useState(null);
  const [err, setErr] = useState("");
  const base = `/projects/${enc(projectId)}/addenda/${enc(record.id)}`;
  useEffect(() => {
    if (!open || sugg) return;
    request(`${base}/item-suggestions`).then(setSugg).catch((e) => setErr(String(e.message || e)));
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (what, fn) => {
    setBusy(what); setErr(""); setLocked(null);
    try { await fn(); } catch (e) { const d = paidFeatureOf(e); if (d) setLocked(d); else setErr(String(e.message || e)); } finally { setBusy(""); }
  };
  const readItems = () => run("items", async () => setItems(await request(`${base}/read-items`, { method: "POST", body: "{}" })));
  const askBrief = (e) => {
    e.preventDefault();
    run("brief", async () => setBrief(await request(`${base}/brief`, { method: "POST", body: JSON.stringify({ trade: trade.trim() }) })));
  };
  return (
    <details data-addendum-ai className="aai" open={open} onToggle={(e) => setOpen(e.currentTarget.open)} style={{ borderTop: "1px solid var(--ink-faint)" }}>
      <summary style={{ padding: "8px 14px", cursor: "pointer", fontSize: 13, color: "var(--ink-muted)" }}>{tx("What this addendum says and changed")}</summary>
      <div style={{ padding: "4px 14px 12px", display: "grid", gap: 12 }}>
        <section data-addendum-suggestions>
          <strong style={{ fontSize: 13.5 }}>{tx("Named in its text")}</strong>
          {!sugg ? <p style={small}>{tx("Reading…")}</p> : (
            <>
              <p style={{ ...small, margin: "2px 0 0" }}>
                {tx("Sheets")}{": "}{sugg.sheets?.length ? sugg.sheets.map((s) => s.number + (s.known === false ? ` (${tx("new")})` : "")).join(", ") : "—"}
                {" · "}{tx("Spec sections")}{": "}{sugg.spec_sections?.length ? sugg.spec_sections.map((s) => s.section).join(", ") : "—"}
              </p>
              <p style={{ ...small, margin: "2px 0 0" }}>{tx("Suggested from the addendum's own text: check them against it.")}</p>
              {!items && <Items items={sugg.items} />}
            </>
          )}
        </section>
        <section data-addendum-items>
          <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={readItems}
            title={tx("Read the narrative into items with your company's Kentucky AI models")}>
            {busy === "items" ? tx("Reading…") : tx("Read the items with AI")}</button>
          {items && <>
            <Items items={items.items} />
            {items.dropped?.length > 0 && <p style={small}>{tx("Left out (not printed in the addendum): {{list}}", { list: items.dropped.join("; ") })}</p>}
          </>}
        </section>
        <form data-addendum-brief onSubmit={askBrief} style={{ display: "grid", gap: 6 }}>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <label style={small} htmlFor={`aai-trade-${record.id}`}>{tx("What changed for my trade")}</label>
            <input id={`aai-trade-${record.id}`} className="ot-input ot-input-sm" value={trade} onChange={(e) => setTrade(e.target.value)}
              placeholder={tx("Trade (optional), e.g. flooring")} maxLength={60} style={{ width: 220 }} />
            <button type="submit" className="ot-btn ot-btn-sm" disabled={!!busy}>{busy === "brief" ? tx("Comparing…") : tx("Brief me")}</button>
          </div>
          {brief && (brief.bullets?.length ? (
            <ul data-brief-bullets style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 4 }}>
              {brief.bullets.map((b, i) => (
                <li key={i} data-region={b.region} data-source={b.source} style={{ fontSize: 13.5 }}>
                  {b.text}{" "}<span style={{ ...small, fontFamily: "var(--f-mono)" }}>[{b.sheet_no || b.sheet_id} · {b.region} · {b.source === "text" ? tx("text") : tx("linework")}]</span>
                </li>
              ))}
            </ul>
          ) : <p data-brief-empty style={{ ...small, margin: 0 }}>{brief.message === "no changes found" ? tx("No changes found.") : brief.message}</p>)}
          <p style={{ ...small, margin: 0 }}>{tx("Nothing here acknowledges the addendum or moves a takeoff.")}</p>
        </form>
        {locked && <div data-addendum-ai-locked><PaidFeatureLocked feature="hosted_models" detail={locked} compact onClose={() => setLocked(null)} /></div>}
        {err && <p role="alert" style={{ color: "var(--c-danger)", fontSize: 13, margin: 0 }}>{err}</p>}
      </div>
    </details>
  );
}

export function StagedAddenda({ projectId, onUsed }) {
  const [drafts, setDrafts] = useState([]);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const load = () => request(`/projects/${enc(projectId)}/addenda/drafts`).then((r) => setDrafts(r.drafts || [])).catch(() => setDrafts([]));
  useEffect(() => { load(); }, [projectId]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!drafts.length && !msg) return null;
  const act = async (d, how) => {
    setBusy(d.id); setMsg("");
    try {
      if (how === "use") {
        const r = await request(`/projects/${enc(projectId)}/addenda/drafts/${enc(d.id)}/use`, { method: "POST", body: "{}" });
        setMsg(tx("Added {{files}}: tick them below and record {{label}}.", { files: (r.documents || []).join(", ") || tx("nothing new"), label: d.label }));
        onUsed?.(r);
      } else {
        await request(`/projects/${enc(projectId)}/addenda/drafts/${enc(d.id)}`, { method: "DELETE" });
      }
      await load();
    } catch (e) { setMsg(String(e.message || e)); } finally { setBusy(""); }
  };
  return (
    <div data-staged-addenda role="region" aria-label={tx("Addenda from email")} style={{ border: "1px dashed var(--ink-faint)", padding: "10px 14px", margin: "0 0 14px", display: "grid", gap: 6 }}>
      <strong style={{ fontSize: 13.5 }}>{tx("From email, not recorded yet")}</strong>
      {drafts.map((d) => (
        <div key={d.id} data-draft={d.id} style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap" }}>
          <span style={{ fontSize: 13.5 }}>{d.label}</span>
          <span style={small}>{(d.files || []).join(", ") || tx("no PDF attached")}{d.subject ? ` · ${d.subject}` : ""}</span>
          <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || !(d.files || []).length} onClick={() => act(d, "use")}>{tx("Add its files")}</button>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={!!busy} onClick={() => act(d, "discard")}>{tx("Discard")}</button>
        </div>
      ))}
      {msg && <p role="status" style={{ ...small, margin: 0 }}>{msg}</p>}
      <p style={{ ...small, margin: 0 }}>{tx("Nothing is acknowledged until you say so.")}</p>
    </div>
  );
}
