// A real modal for permanent project deletion — replaces window.confirm(), which
// an estimator can blow through with one reflex Enter/click without ever reading
// the message. Typing the project's exact name is the friction: it forces a
// beat of attention on what's about to be destroyed, and a stray click can no
// longer nuke a project with live takeoff work.
import { useEffect, useRef, useState } from "react";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function ConfirmDeleteProjectDialog({ project, onConfirm, onClose }) {
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const inputRef = useRef(null);
  useEffect(() => { inputRef.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  const name = project?.name || "";
  const match = typed === name;

  async function confirm() {
    if (!match || busy) return;
    setBusy(true);
    try { await onConfirm(); } finally { setBusy(false); }
  }

  return (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
      style={{ position: "fixed", inset: 0, zIndex: 60, background: "rgba(14,26,46,.28)", display: "flex", alignItems: "center", justifyContent: "center", padding: 20 }}>
      <div role="dialog" aria-label={tx("Delete project")} aria-modal="true"
        style={{ width: 440, maxWidth: "100%", display: "flex", flexDirection: "column", background: "var(--paper-bright)", border: "1px solid var(--c-danger)", boxShadow: "var(--shadow-pop)" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "10px 14px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-display)", fontSize: 14, color: "var(--c-danger)" }}>{tx("Delete project — permanent")}</strong>
          <button onClick={onClose} aria-label={tx("Close")}
            style={{ border: "none", background: "none", cursor: "pointer", fontSize: 17, lineHeight: 1, color: "var(--ink-muted)" }}>×</button>
        </div>

        <div style={{ padding: "14px 14px 4px", display: "flex", flexDirection: "column", gap: 10 }}>
          <div style={{ fontSize: 13, color: "var(--ink)", lineHeight: 1.5 }}>
            <Tx k={"This removes <0/>'s documents, model, and every version — <1>immediately and permanently</1>. There is no trash, no undo, and no automatic backup covers work from today."} c={[<b>{name}</b>, <b />]} />
          </div>
          <div style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
            {tx("Type the project name to confirm:")}
          </div>
          <input ref={inputRef} value={typed} onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); confirm(); } }}
            placeholder={name}
            style={{ padding: "6px 8px", border: `1px solid ${typed && !match ? "var(--c-danger)" : "var(--ink-faint)"}`, fontFamily: "var(--f-mono)", fontSize: 12.5, background: "var(--paper-bright)", color: "var(--ink)" }} />
        </div>

        <div style={{ padding: "14px", display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button onClick={onClose} className="btn-ghost" style={{ padding: "6px 14px" }}>{tx("Cancel")}</button>
          <button onClick={confirm} disabled={!match || busy}
            style={{ padding: "6px 14px", border: "none", background: match ? "var(--c-danger)" : "var(--ink-faint)", color: "var(--paper-bright)", cursor: match && !busy ? "pointer" : "default", fontFamily: "var(--f-mono)", fontSize: 11, letterSpacing: "0.08em", textTransform: "uppercase" }}>
            {busy ? tx("Deleting…") : tx("Delete permanently")}
          </button>
        </div>
      </div>
    </div>
  );
}
