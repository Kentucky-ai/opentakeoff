// The price-list drop over the canvas (lib/priceDropOffer.js): "Drop your price list while I read" opens the Library's
// own drop (components/library/LibraryDrop.jsx: the same useDropFlow, the same backend/library_drop.py, nothing read
// here) in a dialog, so the prices come in while the plans are read instead of in a trip to the Library afterwards.
// Nothing is saved until Accept, as in the Library; labor rates a file holds are shown for Accept and never put on a
// condition by themselves. The dialog stays open across a reload (priceDropKept), and the drop flow brings the review
// back where it was (lib/libraryDrop.js reviewKept). Closing it while files are read leaves the drop going: open it
// again, or the Library, and it is there.
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import LibraryDrop, { useDropFlow } from "./library/LibraryDrop.jsx";
import { PRICE_DROP_OPEN, priceDropKept, takeHeldPriceFiles } from "../lib/priceDropOffer.js";
import { tx } from "../i18n/index.js";
import "../pages/Library.css";

const tabStore = () => { try { return globalThis.sessionStorage || null; } catch { return null; } };

/** Listens for openPriceDrop() and holds the dialog's open state for this project (kept across a reload). */
export default function PriceDropHost({ projectId, onCanEdit, onOpenChange }) {
  const [open, setOpen] = useState(() => priceDropKept.get(tabStore(), projectId));
  useEffect(() => { onOpenChange?.(open); }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [currency, setCurrency] = useState("USD");
  useEffect(() => { if (open) api.getSettings().then((v) => v?.currency && setCurrency(v.currency)).catch(() => {}); }, [open]);
  useEffect(() => {
    const on = () => { setOpen(true); priceDropKept.set(tabStore(), projectId); };
    globalThis.addEventListener(PRICE_DROP_OPEN, on);
    return () => globalThis.removeEventListener(PRICE_DROP_OPEN, on);
  }, [projectId]);
  // whether this person can change the company Library (the offer is for them only), asked once
  const [canEdit, setCanEdit] = useState(null);
  useEffect(() => {
    let dead = false;
    const take = (v) => { if (!dead) { setCanEdit(v); onCanEdit?.(v); } };
    api.library().then((v) => take(!!v?.can_edit)).catch(() => take(false));
    return () => { dead = true; };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const close = useCallback(() => { setOpen(false); priceDropKept.set(tabStore(), null); }, []);
  return open ? <PriceDropDialog projectId={projectId} currency={currency} canEdit={canEdit} onClose={close} /> : null;
}

function PriceDropDialog({ projectId, currency, canEdit, onClose }) {
  const navigate = useNavigate();
  const ref = useRef(null);
  const flow = useDropFlow({ canEdit: canEdit === true, reloadBook: null, reloadBatches: null });
  const busy = flow.phase === "uploading" || flow.phase === "accepting";
  useEffect(() => { ref.current?.focus(); }, []);
  // price lists handed over from elsewhere (the blank canvas: lib/priceDropOffer.js sendToPriceDrop) are read as if dropped here
  useEffect(() => {
    if (canEdit !== true) return;
    const files = takeHeldPriceFiles();
    if (files.length) flow.start(files);
  }, [canEdit]);   // eslint-disable-line react-hooks/exhaustive-deps
  // "Look over your items": the Library's items, with its way back to this job
  const showItems = () => { flow.reset(); onClose(); navigate(`/library?tab=cost_items${projectId ? `&project=${encodeURIComponent(projectId)}` : ""}`); };
  return (
    <div className="ot-overlay" style={{ zIndex: 1000 }} onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="price-drop-title" className="ot-dialog price-drop-dialog" data-testid="price-drop-dialog"
        style={{ width: "min(1180px, 96vw)", maxWidth: "96vw", maxHeight: "92vh", display: "flex", flexDirection: "column" }}
        onKeyDown={(e) => { if (e.key === "Escape" && !busy) { e.stopPropagation(); onClose(); } }}>
        <div style={{ display: "flex", alignItems: "flex-start", gap: "var(--sp-3)", padding: "var(--sp-3) var(--sp-4)", borderBottom: "1px solid var(--line, rgba(0,0,0,.1))" }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2 id="price-drop-title" style={{ margin: 0 }}>{tx("Your price list")}</h2>
            <p className="ot-help" style={{ margin: "4px 0 0" }}>{tx("Your plans keep reading behind this. Nothing is saved to your Library until you accept, and labor rates are only offered.")}</p>
          </div>
          <button type="button" className="ot-icon-btn" aria-label={tx("Close")} title={tx("Close")} onClick={onClose} disabled={busy}>×</button>
        </div>
        <div className="lib-main lm-pane" style={{ overflow: "auto", padding: "var(--sp-3) var(--sp-4)", flex: 1, minHeight: 0 }}>
          {canEdit === null ? <p role="status" className="ot-help">{tx("Loading…")}</p>
            : !canEdit ? <p role="status" className="ot-help">{tx("A company admin adds prices to the Library.")}</p>
            : <LibraryDrop flow={flow} layout="flow" currency={currency} onShowItems={showItems} />}
        </div>
      </div>
    </div>
  );
}
