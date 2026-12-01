import { useEffect, useState } from "react";
import { DraftInput, DraftSelect, DraftTextarea } from "./DraftField.jsx";
import { EmptyState } from "./shared.jsx";
import { Icon } from "../../brand/icons.jsx";
import { tx } from "../../i18n/index.js";

export default function RfqTab({ api, buildRfq, model, patchRfq, rfqBusy, rfqDraft, rfqEdit, rfqEditEmail, rfqOpen, setErr, setRfqDraft, setRfqOpen, setVendorDir, vendorDir }) {
  // Sending from OpenTakeoff is the company's choice (Settings → Mail, rfq_send); off = Compose in your own mail only.
  // With the person's own mailbox connected (My account) and drafts chosen (mail_send_mode), the button saves a draft
  // there instead, which is allowed while sending is off.
  const [sendOn, setSendOn] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [sent, setSent] = useState({});
  useEffect(() => {
    let live = true;
    Promise.all([api.getSettings?.().catch(() => null), api.mailboxes?.().catch(() => null)]).then(([s, m]) => {
      if (!live) return;
      const box = (m?.mine || []).concat(m?.shared || []).some((b) => b.status === "connected");
      const draft = box && (s?.mail_send_mode || "draft") === "draft";
      setDrafting(draft);
      setSendOn(s?.rfq_send === "on" || draft);
    });
    return () => { live = false; };
  }, [api]);
  async function send(d) {
    setSent((x) => ({ ...x, [d.vendor_key]: "sending" }));
    try {
      const r = await api.sendRfq(model.project_id, { vendor_key: d.vendor_key, to: rfqDraft[d.vendor_key]?.email ?? d.vendor_email });
      setSent((x) => ({ ...x, [d.vendor_key]: r.drafted ? `Draft to ${r.to} saved in ${r.mailbox}` : `Sent to ${r.to}` }));
    } catch (e) { setSent((x) => ({ ...x, [d.vendor_key]: "" })); setErr?.(e.message); }
  }
  return (
    (() => {
      const rfq = model.vendor_rfq || {};
      const drafts = rfq.drafts || [];
      const lines = rfq.line_items || [];
      const omitted = rfq.omitted || [];
      const targets = drafts.map((d) => ({ key: d.vendor_key, label: d.vendor_name || d.vendor_key }));
      return (
        <div>
          {/* Rebuild and the request count live in the Purchasing bar (one toolbar, 2026-10-31) */}
          {!drafts.length && (
            <EmptyState icon="rfq" title={tx("No pricing requests yet")}
              actions={<button type="button" className="ot-btn" onClick={buildRfq}>{tx("Build requests")}</button>}>
              {tx("This bid’s materials, grouped by vendor, to review and send from your own email.")}
            </EmptyState>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {drafts.map((d) => {
              const mine = lines.filter((l) => l.vendor_key === d.vendor_key);
              const open = rfqOpen === d.vendor_key;
              // TO a spec rep → CC our account rep
              const cc = d.account_email && d.vendor_email && d.account_email.toLowerCase() !== d.vendor_email.toLowerCase()
                && (d.vendor_contacts || []).some((c) => c.email.toLowerCase() === d.vendor_email.toLowerCase()) ? d.account_email : "";
              const mailto = d.vendor_email ? `mailto:${d.vendor_email}?${cc ? `cc=${encodeURIComponent(cc)}&` : ""}subject=${encodeURIComponent(d.subject)}&body=${encodeURIComponent(d.body)}` : null;
              const contacts = [
                ...(d.account_email ? [{ name: `${d.generated_name} (account rep)`, email: d.account_email }] : []),
                ...(d.vendor_contacts || []).map((c) => ({ name: c.note ? `${c.name} — ${c.note}` : c.name, email: c.email })),
              ];
              return (
                <div className="spline-rfq-card" key={d.vendor_key} style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, padding: 14 }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8, gap: 10, flexWrap: "wrap" }}>
                    <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
                      {open
                        ? <DraftInput
                            value={rfqDraft[d.vendor_key]?.name ?? d.vendor_name}
                            aria-label={tx("Vendor contact name")} placeholder={tx("rep name")}
                            onChange={(e) => rfqEdit(d.vendor_key, "name", e.target.value, "name_overrides")}
                            style={{ fontFamily: "var(--f-body)", fontSize: 13.5, fontWeight: 600, padding: "3px 6px", width: 240,
                              border: "1px solid var(--ink-faint)", background: "var(--paper)" }} />
                        : <span style={{ fontFamily: "var(--f-body)", fontSize: 13.5, fontWeight: 600, color: d.vendor_key === "sundries" ? "var(--cobalt)" : "var(--ink)" }}>{d.vendor_name}</span>}
                      <span style={{ fontSize: 13, color: "var(--ink-muted)" }}>{d.item_count}{" "}{tx("item")}{d.item_count === 1 ? "" : "s"}</span>
                      {d.edited && <span className="ot-badge no-dot is-info">{tx("Edited")}</span>}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <DraftInput
                        value={rfqDraft[d.vendor_key]?.email ?? d.vendor_email}
                        aria-label={tx("Email for {{v1}}", { v1: d.vendor_name || d.vendor_key })} type="email"
                        list={contacts.length > 1 ? `rfq-contacts-${d.vendor_key}` : undefined}
                        title={contacts.length > 1 ? tx("Pick a spec rep from the list — Compose CCs the account rep") : undefined}
                        onChange={(e) => rfqEditEmail(d, e.target.value)}
                        style={{ fontFamily: "var(--f-body)", fontSize: 13, padding: "4px 8px", width: 210,
                          border: `1px solid ${d.vendor_email ? "var(--ink-faint)" : "var(--c-warning)"}`, background: "var(--paper)" }} />
                      {contacts.length > 1 && (
                        <datalist id={`rfq-contacts-${d.vendor_key}`}>
                          {contacts.map((c) => <option key={c.email} value={c.email}>{c.name}</option>)}
                        </datalist>
                      )}
                      {cc && <span style={{ fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-muted)", whiteSpace: "nowrap" }} title={`CC ${cc}`}>{tx("CC: account rep")}</span>}
                      <button type="button" className="ot-btn ot-btn-sm"
                        onClick={() => setRfqOpen(open ? "" : d.vendor_key)}>{open ? tx("Done") : tx("Edit")}</button>
                      {mailto ? <a href={mailto} className={`ot-btn ot-btn-sm${sendOn ? "" : " ot-btn-primary"}`}>{tx("Compose email")}</a>
                        : <button type="button" className="ot-link rfq-noemail" onClick={() => setRfqOpen(d.vendor_key)}>{tx("Add the vendor's email to send")}</button>}
                      {sendOn && mailto && (sent[d.vendor_key] && sent[d.vendor_key] !== "sending"
                        ? <span className="ot-badge no-dot is-info">{sent[d.vendor_key]}</span>
                        : <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={sent[d.vendor_key] === "sending"}
                            title={drafting ? tx("Save this RFQ as a draft in your own mailbox; send it from there") : tx("Send it; the vendor's reply comes back to the Inbox")}
                            onClick={() => send(d)}>{sent[d.vendor_key] === "sending" ? (drafting ? tx("Saving…") : tx("Sending…")) : (drafting ? tx("Save as draft") : tx("Send"))}</button>)}
                    </div>
                  </div>
    
                  {open && (
                    <div style={{ borderTop: "1px solid var(--ink-faint)", paddingTop: 10, marginBottom: 10 }}>
                      <div className="t-label" style={{ marginBottom: 6 }}>{tx("Lines — move one to another vendor, or drop it")}</div>
                      <div style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 12 }}>
                        {mine.map((l) => (
                          <div key={l.key} style={{ display: "grid", gridTemplateColumns: "1fr 150px 62px", gap: 8, alignItems: "center",
                            fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)" }}>
                            <span style={{ wordBreak: "break-word" }}>
                              {l.finish_tag ? <b>{l.finish_tag}: </b> : null}{l.sku || l.material}
                              {l.qty != null && <span style={{ color: "var(--ink-muted)" }}> — {l.qty} {l.unit}</span>}
                              {/* a finish product in the sundries request (or a sundry in a finish rep's) is the routing mistake the audit found: say so where the move is made */}
                              {d.vendor_key === "sundries" && l.role === "finish" && <span className="rfq-misroute">{" "}{tx("· a finish product: move it to its rep")}</span>}
                            </span>
                            <DraftSelect aria-label={tx("Vendor for {{v1}}", { v1: l.sku || l.material })} value={l.vendor_key}
                              onChange={(e) => patchRfq({ assignments: { [l.key]: e.target.value } })}
                              style={{ fontFamily: "var(--f-body)", fontSize: 13, padding: "3px 4px", background: "var(--paper)", border: "1px solid var(--ink-faint)" }}>
                              {targets.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
                            </DraftSelect>
                            <button className="ot-btn ot-btn-sm"
                              onClick={() => patchRfq({ assignments: { [l.key]: "__drop__" } })}>{tx("Drop")}</button>
                          </div>
                        ))}
                      </div>
                      <div className="t-label" style={{ marginBottom: 6 }}>{tx("Subject")}</div>
                      <DraftInput aria-label={tx("RFQ subject")} value={rfqDraft[d.vendor_key]?.subject ?? d.subject}
                        onChange={(e) => rfqEdit(d.vendor_key, "subject", e.target.value, "subject_overrides")}
                        style={{ width: "100%", fontFamily: "var(--f-body)", fontSize: 13, padding: "5px 8px", marginBottom: 10,
                          border: "1px solid var(--ink-faint)", background: "var(--paper)" }} />
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                        <div className="t-label">{tx("Body")}</div>
                        {d.edited && <button className="ot-btn ot-btn-sm"
                          onClick={() => { setRfqDraft((x) => ({ ...x, [d.vendor_key]: {} })); patchRfq({ body_overrides: { [d.vendor_key]: null } }); }}>{tx("Revert to generated")}</button>}
                      </div>
                      <DraftTextarea aria-label={tx("RFQ message")} value={rfqDraft[d.vendor_key]?.body ?? d.body}
                        onChange={(e) => rfqEdit(d.vendor_key, "body", e.target.value, "body_overrides")}
                        rows={16}
                        style={{ width: "100%", fontFamily: "var(--f-body)", fontSize: 13, lineHeight: 1.5, padding: 8,
                          border: "1px solid var(--ink-faint)", background: "var(--paper)", color: "var(--ink-soft)", resize: "vertical" }} />
                    </div>
                  )}
    
                  {!open && (
                    <div className="spline-rfq-preview" style={{ whiteSpace: "pre-wrap", fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)", lineHeight: 1.5, maxHeight: 220, overflow: "auto", borderTop: "1px solid var(--ink-faint)", paddingTop: 8 }}>{d.body}</div>
                  )}
                </div>
              );
            })}
          </div>
    
          {/* Withheld on purpose. A hole nobody mentions is worse than one that's listed. */}
          {!!omitted.length && (
            <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, padding: 14, marginTop: 12 }}>
              <div className="t-label" style={{ marginBottom: 8 }}>{tx("Not on any RFQ ·")}{" "}{omitted.length}</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                {omitted.map((o, i) => (
                  <div key={i} style={{ fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)" }}>
                    {o.finish_tag ? <b>{o.finish_tag}: </b> : null}{o.material}
                    {o.manufacturer ? <span style={{ color: "var(--ink-muted)" }}> · {o.manufacturer}</span> : null}
                    <span style={{ color: "var(--ink-muted)" }}> — {o.reason}</span>
                    {o.key && o.restore_vendor && <button type="button" className="ot-btn ot-btn-sm" disabled={rfqBusy}
                      aria-label={tx("Restore {{material}} to RFQ", { material: o.material })} style={{ marginLeft: 8 }}
                      onClick={() => patchRfq({ assignments: { [o.key]: null } })}>{tx("Restore")}</button>}
                  </div>
                ))}
              </div>
            </div>
          )}
    
          {/* The whole vendors.yaml directory — everyone the company sends RFQs to, not just this job's. */}
          <details style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, padding: "10px 14px", marginTop: 12 }}
            onToggle={(e) => { if (e.currentTarget.open && !vendorDir) api.vendors().then(setVendorDir).catch((x) => setErr(x.message)); }}>
            <summary style={{ cursor: "pointer", fontWeight: 500, fontSize: 13.5 }}>{tx("Vendor directory")}{vendorDir ? " " + tx("· {{length}} reps", { length: vendorDir.vendors.length }) : ""}</summary>
            {!vendorDir ? <div style={{ fontSize: 13, color: "var(--ink-muted)", marginTop: 8 }}>{tx("Loading…")}</div> : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 10, fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)" }}>
                <div><b style={{ color: "var(--cobalt)" }}>{vendorDir.sundries.name}</b> · <a href={`mailto:${vendorDir.sundries.email}`}>{vendorDir.sundries.email}</a>
                  <span style={{ color: "var(--ink-muted)" }}>{" "}{tx("— all sundries, setting materials and distributor-stocked lines")}</span></div>
                {vendorDir.vendors.map((v) => (
                  <div key={v.email}>
                    <div><b>{v.name}</b> · <a href={`mailto:${v.email}`}>{v.email}</a>
                      <span style={{ color: "var(--ink-muted)" }}> — {v.routes.join(", ")}</span></div>
                    {v.contacts.map((c) => (
                      <div key={c.email} style={{ paddingLeft: 14 }}>
                        {c.name} · <a href={`mailto:${c.email}`}>{c.email}</a>
                        {c.note && <span style={{ color: "var(--ink-muted)" }}> — {c.note}</span>}
                      </div>
                    ))}
                  </div>
                ))}
                {!!vendorDir.unassigned.length && (
                  <div style={{ color: "var(--c-warning)" }}>{tx("No rep yet:")}{" "}{vendorDir.unassigned.join(", ")}</div>
                )}
              </div>
            )}
          </details>
        </div>
      );
    })()
  );
}
