// "What's new" — a server-driven announcement shown to a signed-in user on login
// until they dismiss it. Body supports plain text with line breaks and "- " bullets.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

function Body({ text }) {
  // Render line breaks; lines starting with "- " become bullets; "## " a subhead.
  const lines = String(text || "").split("\n");
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 7 }}>
      {lines.map((ln, i) => {
        const t = ln.trimEnd();
        if (t.startsWith("## ")) return <div key={i} style={{ font: "600 13px var(--f-body)", color: "var(--ink)", marginTop: 8 }}>{t.slice(3)}</div>;
        if (t.startsWith("- ")) return <div key={i} style={{ display: "flex", gap: 10, fontSize: 13.5, lineHeight: 1.5, color: "var(--ink-soft)" }}><span style={{ color: "var(--cobalt)", display: "flex", marginTop: 2 }}><Icon name="check" size={15} /></span><span>{t.slice(2)}</span></div>;
        if (!t) return <div key={i} style={{ height: 2 }} />;
        return <div key={i} style={{ fontSize: 13.5, lineHeight: 1.55, color: "var(--ink-soft)" }}>{t}</div>;
      })}
    </div>
  );
}

export default function AnnouncementModal() {
  const { signedIn } = useAuth();
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!signedIn) { setItems([]); return; }
    let off = false;
    api.announcements().then((d) => { if (!off) setItems(d.items || []); }).catch(() => {});
    return () => { off = true; };
  }, [signedIn]);

  if (!signedIn || items.length === 0) return null;
  const a = items[0];

  async function dismiss() {
    setBusy(true);
    try { await api.ackAnnouncement(a.id); } catch { /* best-effort */ }
    setItems((xs) => xs.slice(1));
    setBusy(false);
  }

  return (
    <div className="ot-overlay" style={{ zIndex: 80 }}>
      <div className="ot-dialog" role="dialog" aria-modal="true" aria-labelledby="ot-announce-title" style={{ width: "min(560px, 100%)" }}>
        <div className="ot-dialog-head">
          <span className="ot-card-ico"><Icon name="sparkle" size={18} /></span>
          <div style={{ minWidth: 0 }}>
            <p style={{ margin: 0 }}>{tx("What's new in OpenTakeoff")}{items.length > 1 ? " " + tx("· 1 of {{length}}", { length: items.length }) : ""}</p>
            <h2 id="ot-announce-title" style={{ marginTop: 2 }}>{a.title}</h2>
          </div>
        </div>
        <div className="ot-dialog-body"><Body text={a.body} /></div>
        <div className="ot-dialog-foot">
          <button type="button" onClick={dismiss} disabled={busy} className="ot-btn ot-btn-primary" autoFocus>
            {busy ? "…" : items.length > 1 ? tx("Next") : tx("Got it")}
          </button>
        </div>
      </div>
    </div>
  );
}
