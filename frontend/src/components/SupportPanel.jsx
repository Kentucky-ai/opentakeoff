// Contact Kentucky AI support (the vendor), as opposed to "Send feedback", which goes to the company's own admins.
// The app has no authenticated platform call for support messages, so this shows the address (selectable, with a
// Copy button and a mailto link) and nothing is sent from here. Opens from the sidebar's Help group, or from
// anywhere that calls openSupport() / renders <SupportLink />.
import { useEffect, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";
import { track } from "../lib/track.js";

export const SUPPORT_EMAIL = "support@kentucky-ai.com";

/** `from` says where it was opened (analytics: support_opened {from}); a click handler passes its event, which is "other". */
export const openSupport = (from) => window.dispatchEvent(new CustomEvent("spline:support-open", { detail: { from: typeof from === "string" ? from : "other" } }));

/** The one-line pointer used in dialogs and error states: "<lead> Contact Kentucky AI support". */
export function SupportLink({ lead, className = "ot-help" }) {
  return (
    <p className={className} data-testid="support-link">
      {lead ? `${lead} ` : ""}
      <button type="button" className="ot-link" onClick={() => openSupport("link")} style={{ background: "none", border: 0, padding: 0, font: "inherit", color: "var(--ot-accent, inherit)", textDecoration: "underline", cursor: "pointer" }}>
        {tx("Contact Kentucky AI support")}
      </button>
    </p>
  );
}

export default function SupportPanel() {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const returnFocus = useRef(null);

  useEffect(() => {
    const onOpen = (e) => { track("support_opened", { from: /^[a-z_]{1,24}$/.test(String(e?.detail?.from)) ? e.detail.from : "other" }); returnFocus.current = document.activeElement; setCopied(false); setOpen(true); };
    window.addEventListener("spline:support-open", onOpen);
    return () => window.removeEventListener("spline:support-open", onOpen);
  }, []);

  const close = () => { setOpen(false); returnFocus.current?.focus?.(); };
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); close(); } };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  if (!open) return null;
  const copy = async () => {
    try { await navigator.clipboard.writeText(SUPPORT_EMAIL); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* select and copy by hand */ }
  };
  return (
    <div className="ot-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}>
      <div className="ot-dialog" role="dialog" aria-modal="true" aria-labelledby="ot-support-title">
        <div className="ot-dialog-head">
          <span className="ot-card-ico" aria-hidden="true"><Icon name="help" size={18} /></span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2 id="ot-support-title">{tx("Contact support")}</h2>
            <p>{tx("For billing, your Kentucky AI account, or a problem with the app itself.")}</p>
          </div>
          <button type="button" className="ot-icon-btn" onClick={close} aria-label={tx("Close")}><Icon name="close" size={17} /></button>
        </div>
        <div className="ot-dialog-body">
          <div className="ot-field">
            <span className="ot-label">{tx("Email Kentucky AI support")}</span>
            <p style={{ userSelect: "all", fontWeight: 600, margin: 0 }} data-testid="support-email">{SUPPORT_EMAIL}</p>
          </div>
          <p className="ot-help">{tx("Tell us what you were doing and what you saw. For a billing question, include your company name.")}</p>
        </div>
        <div className="ot-dialog-foot">
          <button type="button" className="ot-btn" onClick={close}>{tx("Close")}</button>
          <button type="button" className="ot-btn" onClick={copy} data-testid="support-copy">{copied ? tx("Copied") : tx("Copy")}</button>
          <a className="ot-btn ot-btn-primary" href={`mailto:${SUPPORT_EMAIL}`} data-testid="support-mailto">{tx("Email support")}</a>
        </div>
      </div>
    </div>
  );
}
