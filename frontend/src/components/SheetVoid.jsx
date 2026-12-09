// Voided sheets (backend/voided.py): a sheet an addendum deleted. Its takeoff stays on it, greyed and read-only, and is not
// counted in the quantities or the bid. One step each way; restoring puts every count back exactly.
import { useEffect, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { toast } from "../lib/toast.js";
import { confirmDialog } from "../lib/dialogs.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export const VOID_HINT = tx("This sheet is voided: its takeoff is kept but not counted. Restore the sheet to change it.");

export function SheetVoidBanner({ info, count, onRestore, onOpenAddenda, readOnlySeat }) {
  if (!info) return null;
  const byAddendum = info.source === "addendum";
  return (
    <div role="status" data-voided-sheet style={{ flexShrink: 0, padding: "5px 12px", fontSize: 12, lineHeight: 1.4, background: "var(--paper-bright)", color: "var(--ink-muted)", borderBottom: "1px solid var(--ink-faint)", display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <span><Tx k={"<0>Voided sheet</0><1/> — its takeoff<2/> stays here, greyed, and is not counted in the quantities or the bid."} c={[<b style={{ color: "var(--ink)" }} />, byAddendum ? ` (${info.reason})` : "", count ? ` (${count} ${count === 1 ? "item" : "items"})` : ""]} /></span>
      {!readOnlySeat && !byAddendum && <button type="button" className="ot-btn ot-btn-sm" data-restore-sheet onClick={onRestore}>{tx("Restore sheet")}</button>}
      {byAddendum && onOpenAddenda && <button type="button" className="ot-btn ot-btn-sm" onClick={onOpenAddenda}>{tx("Open the addendum")}</button>}
    </div>
  );
}

// "Void sheet" / "Restore sheet" beside the sheet's lock chip.
export function SheetVoidControl({ api, projectId, sheetId, sheetName, voided, onChanged, readOnlySeat }) {
  const [busy, setBusy] = useState(false);
  if (!sheetId || readOnlySeat) return null;
  const isVoid = !!voided;
  const fromAddendum = voided?.source === "addendum";
  const run = async () => {
    if (!isVoid && !(await confirmDialog({ title: tx("Void {{sheetName}}?", { sheetName }), body: tx("Its takeoff stays on the sheet but stops counting in the quantities and the bid. Restore the sheet any time to count it again."), confirmLabel: tx("Void sheet") }))) return;
    setBusy(true);
    try {
      const r = await api.voidSheet(projectId, sheetId, !isVoid);
      onChanged?.(r);
      toast(isVoid ? tx("{{sheetName}} restored: its takeoff counts again.", { sheetName }) : tx("{{sheetName}} voided: {{v1}} takeoff item(s) no longer counted.", { sheetName, v1: r.takeoffs_not_counted || 0 }), { tone: "positive" });
    } catch (e) { toast.warn(e?.detail?.message || e?.message || tx("That didn't save. Try again.")); }
    finally { setBusy(false); }
  };
  return (
    <button type="button" className="ot-btn ot-btn-sm" data-void-sheet={isVoid ? "restore" : "void"} disabled={busy || fromAddendum} onClick={run}
      title={fromAddendum ? tx("{{reason}}: unlink that addendum page to bring the sheet back", { reason: voided.reason }) : isVoid ? tx("Count this sheet's takeoff again") : tx("This sheet was deleted: keep its takeoff but stop counting it")}>
      <Icon name={isVoid ? "unlock" : "flag"} size={13} /> <span className="cv-bar-word">{isVoid ? tx("Restore sheet") : tx("Void sheet")}</span>
    </button>
  );
}

// The Estimate tab's line: how many takeoff items sit on voided sheets and are left out of the price, with a way to review them.
export function VoidedNotice({ api, projectId, rev, Link }) {
  const [info, setInfo] = useState(null);
  useEffect(() => { let live = true; api.voidedSheets(projectId).then((r) => { if (live) setInfo(r); }).catch(() => { if (live) setInfo(null); }); return () => { live = false; }; }, [api, projectId, rev]);
  if (!info?.takeoffs_not_counted) return null;
  const first = info.voided.find((v) => v.takeoffs > 0)?.sheet_id;
  return (
    <div role="status" data-voided-estimate-note className="es-note" style={{ padding: "6px 12px", fontSize: 13 }}>
      <b>{info.takeoffs_not_counted} {info.takeoffs_not_counted === 1 ? "item" : "items"}{" "}{tx("on voided sheets, not counted.")}</b>{" "}
      <Link to={`/projects/${projectId}/canvas?sheet=${encodeURIComponent(first || "")}`}>{tx("Review them")}</Link>
    </div>
  );
}
