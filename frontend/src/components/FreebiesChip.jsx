// What is left of the starter allowance (Plan Indexer pages, AI takeoff runs, Assistant questions), in the canvas status bar
// while any is left and no card is on file (lib/billing.js freeLeft). Gone with a card on file or once all are used.
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { anyFree, freeLeft, useBilling } from "../lib/billing.js";
import { AddCardButton } from "./AddCardCard.jsx";
import { useAddedModels } from "../hooks/useKentuckyExtensions.js";
import { freebiesRows } from "../lib/takeoffPrice.js";
import { tx } from "../i18n/index.js";

export default function FreebiesChip({ strip = false }) {
  const billing = useBilling();
  const added = useAddedModels();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const pop = useRef(null);
  const [at, setAt] = useState(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!ref.current?.contains(e.target) && !pop.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!anyFree(billing)) return null;
  const pages = freeLeft(billing, "pages"), runs = freeLeft(billing, "model_sheets"), qs = freeLeft(billing, "questions");
  const rows = freebiesRows({ pages, runs, questions: qs }, added);
  return (
    <span ref={ref} className="cv-free" style={{ position: "relative", marginLeft: strip ? 0 : 12, display: "inline-flex" }} data-freebies="">
      {strip
        ? <button type="button" aria-expanded={open} className="cv-strip-card cv-strip-free" title={tx("Free with your account, no card needed")}
            onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt({ left: r.left, top: r.bottom + 8 }); setOpen((v) => !v); }}>
            <span className="cv-strip-text"><b>{tx("Free to start")}</b><span>{rows.map((r) => `${r[0]} ${r[3]}`).join(" · ")}</span></span>
          </button>
        :       <button type="button" aria-expanded={open} onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt({ left: r.left, bottom: window.innerHeight - r.top + 8 }); setOpen((v) => !v); }} title={tx("Free with your account, no card needed")}
        style={{ font: "inherit", fontSize: 11, height: 20, padding: "0 8px", border: "1px solid color-mix(in srgb, #9AF0C0 45%, transparent)",
          background: "transparent", color: "#9AF0C0", borderRadius: 10, cursor: "pointer", whiteSpace: "nowrap" }}>
        {tx("Free")} · {rows.map((r) => `${r[0]} ${r[3]}`).join(" · ")}
      </button>}
      {open && at && createPortal(
        <div ref={pop} className="cv-popover" role="dialog" aria-label={tx("Free to start")}
          style={{ position: "fixed", ...(at.top != null ? { top: at.top } : { bottom: at.bottom }), left: Math.min(at.left, window.innerWidth - 316), width: 300, padding: "12px 14px", zIndex: 70, whiteSpace: "normal", fontSize: 12.5, lineHeight: 1.45 }}>
          <strong style={{ display: "block", marginBottom: 8 }}>{tx("Free to start, no card needed")}</strong>
          {rows.map((r) => (
            <div key={r[1]} style={{ marginBottom: 8 }}>
              <b style={{ fontVariantNumeric: "tabular-nums" }}>{r[0]}</b> {r[1]}
              <div style={{ color: "var(--ink-soft)" }}>{r[2]}</div>
            </div>))}
          <p style={{ margin: "4px 0 10px" }}>{tx("When one runs out, that one asks for a card. The rest keep working.")}</p>
          <AddCardButton className="ot-btn ot-btn-sm" label={tx("Add a card")} from="freebies_chip" />
        </div>, document.body)}
    </span>
  );
}
