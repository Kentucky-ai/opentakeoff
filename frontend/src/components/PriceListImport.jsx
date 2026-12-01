// Price-list import for company setup (G-004) and Settings › Company: the Library's own import wizard
// (components/CostImportWizard.jsx, embedded) — the same guarded steps (source → columns → check → dry run → done),
// the same server checks, nothing saved until Commit, and every commit a named batch that rolls back.
//
// The setup sheets keep their contract: <PriceListImport onCommitted={(previewId, result) => …} onState openRef />.
// openRef.current() opens the wizard's file picker; onState reports { busy, file, done } for the sheet's footer.
// onFooter={(foot) => …} hands the wizard's footer to the sheet, so the page has ONE footer (e2e P1-2).
import { useEffect, useRef, useState } from "react";
import CostImportWizard from "./CostImportWizard.jsx";

export default function PriceListImport({ onCommitted, onState, openRef, onFooter }) {
  const root = useRef(null);
  const [done, setDone] = useState(null);   // {previewId, added, changed, batch}
  useEffect(() => {
    if (openRef) openRef.current = () => root.current?.querySelector('input[type="file"]')?.click();
  }, [openRef]);
  useEffect(() => { onState?.({ busy: false, file: false, done }); }, [done]);   // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div ref={root} className="price-import">
      <CostImportWizard kind="items" embedded onFooter={onFooter}
        onCommitted={(r) => {
          const result = { previewId: r.preview_id, added: r.added, changed: r.changed, batch: r.batch_name };
          setDone(result);
          onCommitted?.(r.preview_id, result);
        }} />
    </div>
  );
}
