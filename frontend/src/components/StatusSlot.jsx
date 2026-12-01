import { useEffect, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

// One fixed-height status line under the project header, in place of a stack of notices
// that pushed the page down each time one came or went. The newest notice shows on the
// line with its action; the rest are one click away. Errors still announce (role=alert).
//   notices: [{ id, tone: "danger"|"warn"|"info"|"positive", text, action?, onClose? }]
const TONE = { info: ["", "info"], warn: ["is-warn", "warning"], danger: ["is-danger", "warning"], positive: ["is-positive", "check"] };

export default function StatusSlot({ notices }) {
  const seen = useRef(new Map()), counter = useRef(0);
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  // Newest first: a notice is "new" when it first appears or its text changes.
  const sig = (n) => `${n.id}|${typeof n.text === "string" ? n.text : ""}`;
  for (const n of notices) if (!seen.current.has(sig(n))) seen.current.set(sig(n), ++counter.current);
  const ordered = [...notices].sort((a, b) => seen.current.get(sig(b)) - seen.current.get(sig(a)));
  useEffect(() => { if (notices.length < 2) setOpen(false); }, [notices.length]);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !ref.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close); document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  const row = (n, line) => {
    const [cls, icon] = TONE[n.tone] || TONE.info;
    return (
      <div key={n.id} role={n.tone === "danger" ? "alert" : "status"} className={`ot-notice ot-status-notice ${cls}${line ? " is-slot" : ""}`}>
        <span className="ot-notice-ico"><Icon name={icon} size={16} /></span>
        <span className="ot-status-text" title={line && typeof n.text === "string" ? n.text : undefined}>{n.text}</span>
        {n.action}
        {n.onClose && <button type="button" className="ot-icon-btn" onClick={n.onClose} aria-label={tx("Dismiss")} style={{ width: 24, height: 24, flexShrink: 0 }}><Icon name="close" size={14} /></button>}
      </div>
    );
  };
  const [first, ...rest] = ordered;
  return (
    <div ref={ref} className="ot-status-slot" data-status-slot>
      {first && row(first, true)}
      {rest.length > 0 && (
        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost ot-status-more" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          +{rest.length}{" "}{tx("more")}
        </button>
      )}
      {open && rest.length > 0 && <div className="ot-status-list">{rest.map((n) => row(n, false))}</div>}
    </div>
  );
}
