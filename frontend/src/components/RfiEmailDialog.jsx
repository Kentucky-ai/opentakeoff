// Email to GC — the RFI draft, editable, sent from the server.
//
// The button used to hand the draft to a mailto: link, which does nothing at all for an
// estimator whose mail lives in a browser tab (live 2026-10-19: "the email to GC buttons dont
// work"). Send goes through the workspace (POST …/send → the control plane's mailer): from our
// domain under the estimator's and company's name, replies and a copy to the estimator, the RFI
// PDF attached. Gmail, Outlook and the mail app stay as drafts for anyone who prefers their own
// outbox — and are all a self-hosted workspace (no mailer, 501) offers.
import { useEffect, useState } from "react";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function RfiEmailDialog({ draft, onSend, onClose }) {
  const [to, setTo] = useState(draft.to || "");
  const [subject, setSubject] = useState(draft.subject || "");
  const [body, setBody] = useState(draft.body || "");
  const [ccMe, setCcMe] = useState(true);
  const [attach, setAttach] = useState(true);
  const [state, setState] = useState({ busy: false, err: "", sent: null, noServer: false });

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const q = encodeURIComponent;
  const gmail = `https://mail.google.com/mail/?view=cm&fs=1&to=${q(to)}&su=${q(subject)}&body=${q(body)}`;
  const outlook = `https://outlook.office.com/mail/deeplink/compose?to=${q(to)}&subject=${q(subject)}&body=${q(body)}`;
  const mailto = `mailto:${q(to)}?subject=${q(subject)}&body=${q(body)}`;

  async function send() {
    setState({ busy: true, err: "", sent: null, noServer: false });
    try {
      const r = await onSend({ to: to.trim(), subject, body, cc_me: ccMe, attach_pdf: attach });
      setState({ busy: false, err: "", sent: r, noServer: false });
    } catch (e) {
      const noServer = e.status === 501;
      setState({ busy: false, err: noServer ? "" : (e.message || "Send failed."), sent: null, noServer });
    }
  }
  async function copy() {
    try { await navigator.clipboard.writeText(`To: ${to}\nSubject: ${subject}\n\n${body}`); setState((s) => ({ ...s, err: "", copied: true })); }
    catch { setState((s) => ({ ...s, err: "Copy was blocked by the browser — select the text and copy it." })); }
  }

  const valid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(to.trim()) && subject.trim() && body.trim();
  return (
    <div className="ot-overlay" style={{ zIndex: 60 }}>
      <div role="dialog" aria-label={tx("Email RFI to the GC")} className="ot-dialog"
        style={{ width: 640, maxWidth: "calc(100vw - 32px)", maxHeight: "86vh", display: "flex", flexDirection: "column" }}>
        <div style={{ padding: "16px 18px 12px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontSize: 15, fontWeight: 600 }}>{draft.title || tx("Email RFI to the GC")}</strong>
          <div style={{ marginTop: 4, fontSize: 12, color: "var(--ink-muted)" }}>
            {tx("Sent from OpenTakeoff in your name. Replies come back to your email.")}
          </div>
        </div>
        {state.sent ? (
          <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 12 }}>
            <div className="ot-badge is-success" style={{ alignSelf: "flex-start" }}>{state.sent.drafted ? tx("Draft saved") : tx("Sent")}</div>
            <div style={{ fontSize: 14 }}>
              {state.sent.drafted
                ? <><Tx k={"A draft to <0/> is waiting in <1/><2/>. Open your mail to review and send it."} c={[<b>{state.sent.to}</b>, <b>{state.sent.mailbox}</b>, state.sent.attached ? tx(", with the RFI PDF attached") : ""]} /></>
                : <>{tx("Sent to")}{" "}<b>{state.sent.to}</b>{state.sent.mailbox ? ` from ${state.sent.mailbox}` : ""}{state.sent.cc?.length ? tx(", copy to {{cc2}}", { cc2: state.sent.cc.join(", ") }) : ""}
                  {state.sent.attached ? tx(", with the RFI PDF attached.") : "."}</>}
            </div>
            <div style={{ display: "flex", justifyContent: "flex-end" }}>
              <button type="button" className="ot-btn ot-btn-primary" onClick={onClose}>{tx("Done")}</button>
            </div>
          </div>
        ) : (
          <>
            <div style={{ padding: "14px 18px", display: "flex", flexDirection: "column", gap: 10, overflowY: "auto", minHeight: 0 }}>
              <div className="ot-field">
                <label className="ot-label" htmlFor="rfi-mail-to">{tx("To")}</label>
                <input id="rfi-mail-to" className="ot-input" type="email" value={to} onChange={(e) => setTo(e.target.value)}
                  placeholder="name@contractor.com" />
              </div>
              <div className="ot-field">
                <label className="ot-label" htmlFor="rfi-mail-subject">{tx("Subject")}</label>
                <input id="rfi-mail-subject" className="ot-input" value={subject} onChange={(e) => setSubject(e.target.value)} />
              </div>
              <div className="ot-field">
                <label className="ot-label" htmlFor="rfi-mail-body">{tx("Message")}</label>
                <textarea id="rfi-mail-body" className="ot-input" rows={12} value={body} onChange={(e) => setBody(e.target.value)}
                  style={{ fontFamily: "var(--f-body)", lineHeight: 1.5, resize: "vertical" }} />
              </div>
              <div style={{ display: "flex", gap: 18, flexWrap: "wrap", fontSize: 13 }}>
                <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input type="checkbox" checked={ccMe} onChange={(e) => setCcMe(e.target.checked)} />{" "}{tx("Send me a copy")}
                </label>
                <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input type="checkbox" checked={attach} onChange={(e) => setAttach(e.target.checked)} />{" "}{tx("Attach the RFI as a PDF")}
                </label>
              </div>
              {state.noServer && (
                <div className="ot-card" style={{ padding: "10px 12px", fontSize: 13 }}>
                  <Tx k={"Connect your mailbox to send from here (<0>Settings → My mailbox</0>), or open the draft in your own email below."} c={[<a href="/settings?focus=set-mailbox#account" />]} />
                </div>
              )}
              {state.err && <div role="alert" style={{ color: "var(--c-danger)", fontSize: 13 }}>{state.err}</div>}
              {state.copied && <div style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>{tx("Copied to the clipboard.")}</div>}
            </div>
            <div style={{ padding: "12px 18px", borderTop: "1px solid var(--ink-faint)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>{tx("Or open in")}</span>
              <a className="ot-btn ot-btn-sm" href={gmail} target="_blank" rel="noreferrer">Gmail</a>
              <a className="ot-btn ot-btn-sm" href={outlook} target="_blank" rel="noreferrer">Outlook</a>
              <a className="ot-btn ot-btn-sm" href={mailto}>{tx("Mail app")}</a>
              <button type="button" className="ot-btn ot-btn-sm" onClick={copy}>{tx("Copy")}</button>
              <span className="ot-spacer" style={{ flex: 1 }} />
              <button type="button" className="ot-btn" onClick={onClose}>{tx("Cancel")}</button>
              {!state.noServer && (
                <button type="button" className="ot-btn ot-btn-primary" disabled={!valid || state.busy} onClick={send}>
                  {state.busy ? tx("Sending…") : tx("Send")}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
