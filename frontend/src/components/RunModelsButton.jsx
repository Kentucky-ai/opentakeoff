// "Run models" on the canvas bar (Michael 2026-12-04): the Kentucky AI drawing models, one click from the plan, with no
// Assistant and no digging through More tools. Each entry hands off to the flow that already exists for the sheet:
//   Floors   the AI takeoff card with the floor model ("AI rooms") on this sheet (lib/assistantRun.js openLauncher)
//   Walls / Windows / Doors   the model suite for that kind, forced open whatever the trade picker says (otp:open-suite,
//            the event a takeoff's result sends; TakeoffCanvas sets suiteForced / suiteChoice)
// Floors, walls and windows are the company's Kentucky AI models, billed to its account per use; without them on the
// account the entry stays listed, locked, with the usual "add" pointer (AddFeatureAction). Doors is the free door finder.
import { useEffect, useRef, useState } from "react";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { openLauncher } from "../lib/assistantRun.js";
import { AddFeatureAction } from "./PaidFeatureLocked.jsx";
import { ScanStar } from "../brand/marks.jsx";
import { tx } from "../i18n/index.js";
import "./aiTakeoffLauncher.css";

const MODELS = [
  { id: "floors", paid: true },
  { id: "walls", paid: true },
  { id: "doors", paid: false },
  { id: "windows", paid: true },
];

function label(id) {
  return { floors: tx("Floors (AI rooms on this sheet)"), walls: tx("Walls"), doors: tx("Doors"), windows: tx("Windows") }[id];
}

export default function RunModelsButton({ projectId, sheetId }) {
  const ka = usePaidFeatures();
  const [open, setOpen] = useState(false);
  const wrap = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!projectId || !sheetId) return null;
  const hosted = !!ka.features?.hosted_models;
  const run = (id) => {
    setOpen(false);
    if (id === "floors") { openLauncher({ projectId, trade: "floors", sheets: [sheetId], autostart: true }); return; }
    window.dispatchEvent(new CustomEvent("otp:open-suite", { detail: { projectId, kind: id, sheetId }, cancelable: true }));
  };
  return (
    <span ref={wrap} className="rm-wrap" style={{ position: "relative", display: "inline-flex" }}>
      <button type="button" className="ait-trigger" aria-haspopup="menu" aria-expanded={open} data-testid="run-models"
        title={tx("Run the Kentucky AI drawing models on this sheet")} onClick={() => setOpen((o) => !o)}>
        <ScanStar size={13} /><span>{tx("Run models")}</span>
      </button>
      {open && (
        <div role="menu" className="rm-menu" data-testid="run-models-menu"
          style={{ position: "absolute", top: "calc(100% + 4px)", right: 0, zIndex: 400, width: 300, padding: "var(--sp-2)", background: "var(--paper-bright)",
            border: "1px solid var(--ink-faint)", borderRadius: "var(--r-1)", boxShadow: "var(--shadow-2)", display: "flex", flexDirection: "column", gap: 2 }}>
          {MODELS.map(({ id, paid }) => {
            const locked = paid && !hosted;
            return (
              <div key={id} className="rm-item" data-model={id} data-locked={locked ? "1" : undefined} style={{ padding: "6px 8px", borderRadius: "var(--r-1)" }}>
                <button type="button" role="menuitem" className="as-link-btn" disabled={locked} onClick={() => run(id)}
                  style={{ font: "600 var(--fs-m) var(--f-body)", padding: 0, textAlign: "left", opacity: locked ? 0.55 : 1 }}>
                  {label(id)}
                </button>
                <div style={{ font: "var(--fs-xs) var(--f-body)", color: "var(--ink-muted)" }}>
                  {paid ? tx("Billed to your company's Kentucky AI account per use.") : tx("Free: the door finder reads the sheet on this computer.")}
                </div>
                {locked && <div style={{ marginTop: 4 }}><AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" /></div>}
              </div>
            );
          })}
        </div>
      )}
    </span>
  );
}
