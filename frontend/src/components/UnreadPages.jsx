// What could not be read in the plan set, with the way back (UX audit #9): per file, "Re-read these pages" (the
// authenticated POST /plan-index/reread, which reads the original again) and per page "Open page" on the canvas.
// Shared by the Docs tab, the plan-set index chip and the project home's document card. Pages whose TEXT was read but
// some details were not (tables, layout, hand-drawn marks) are listed apart, folded: they are not missing drawings.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { unreadGroups } from "../lib/planIndexStatus.js";
import { isPlanIndexerLocked } from "../lib/planContentGate.js";
import { notePlanIndexer } from "./PaidFeatureLocked.jsx";
import { toast } from "../lib/toast.js";
import "../styles/intake.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const canvasHref = (projectId, sheet) => `/projects/${encodeURIComponent(projectId)}/canvas?sheet=${encodeURIComponent(sheet)}`;

function PageRows({ pages, limit, open }) {
  return (
    <ul className="ot-unread-list">
      {pages.slice(0, limit).map((p) => (
        <li key={p.sheet_id} className="ot-unread-item">
          <span className="ot-unread-what"><b>{p.label}</b><span className="ot-unread-why">{p.why}</span></span>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => open(p.sheet_id)} aria-label={tx("Open {{label}}", { label: p.label })}>{tx("Open page")}</button>
        </li>
      ))}
      {pages.length > limit && <li className="ot-unread-why"><Tx k={"and <0/> more"} c={[pages.length - limit]} /></li>}
    </ul>
  );
}

export default function UnreadPages({ projectId, index, labelOf = null, onOpenPage, onRereading, compact = false, minor = true }) {
  const [busy, setBusy] = useState("");
  const [labels, setLabels] = useState(null);   // sheet_id -> sheet number, when the caller has none
  const raw = unreadGroups(index, labelOf || (labels ? (k) => labels.get(k) : null));
  const groups = raw.map((g) => ({ ...g, serious: g.pages.filter((p) => !p.minor), minorPages: minor ? g.pages.filter((p) => p.minor) : [] }))
    .filter((g) => g.whole || g.serious.length || g.minorPages.length);
  const failedPass = index?.state === "error" && !groups.length;
  const want = !labelOf && raw.some((g) => g.pages.length);
  useEffect(() => {
    if (!want || labels || !projectId) return undefined;
    let live = true;
    api.planIndex(projectId, true).then((r) => {
      if (live) setLabels(new Map((r.sheets || []).filter((s) => s.sheet_no).map((s) => [s.sheet_id, s.sheet_no])));
    }).catch(() => {});
    return () => { live = false; };
  }, [want, labels, projectId]);
  if (!groups.length && !failedPass) return null;
  const limit = compact ? 6 : 40;
  const open = (sheet) => (onOpenPage ? onOpenPage(sheet) : window.location.assign(canvasHref(projectId, sheet)));
  async function reread(group) {
    setBusy(group?.file || "*");
    try {
      const r = group ? await api.planIndexReread(projectId, group.sha256 ? [group.sha256] : []) : await api.planIndexRebuild(projectId);
      const names = r.rereading || [];
      toast(group && !names.length ? tx("{{file}} has nothing left to re-read.", { file: group.file }) : tx("Reading {{v1}} again. You'll get a notification when it's done.", { v1: names.length > 1 ? `${names.length} files` : names[0] || tx("the drawings") }),
        { tone: "info", key: `reread:${projectId}` });
      onRereading?.(r);
    } catch (e) {
      if (isPlanIndexerLocked(e)) { notePlanIndexer(tx("Reading the drawings again needs the Plan Indexer."), "reread"); return; }
      toast(tx("Couldn't start the re-read: {{message}}", { message: e.message }), { tone: "danger", key: `reread:${projectId}`, action: { label: tx("Retry"), onClick: () => reread(group) } });
    } finally { setBusy(""); }
  }
  if (failedPass) {
    return (
      <div className="ot-unread" data-unread-pages>
        <p className="ot-help" style={{ margin: 0 }}>{tx("The last reading of these drawings stopped before it finished.")}</p>
        <div><button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => reread(null)}>
          <Icon name="refresh" size={14} />{busy ? tx("Starting…") : tx("Read the drawings again")}</button></div>
      </div>
    );
  }
  return (
    <div className="ot-unread" data-unread-pages>
      {groups.map((g) => {
        const rereadBtn = (
          <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => reread(g)} title={tx("Read this file's pages again from the original PDF")}>
            <Icon name="refresh" size={14} />{busy === g.file ? tx("Starting…") : g.whole ? tx("Re-read this file") : tx("Re-read these pages")}</button>
        );
        return (
          <div key={g.file} data-unread-file={g.file} style={{ display: "grid", gap: "var(--sp-1)" }}>
            {(g.whole || g.serious.length > 0) && <>
              <div style={{ display: "flex", alignItems: "center", gap: "var(--sp-2)", flexWrap: "wrap" }}>
                <Icon name="warning" size={15} />
                <b style={{ flex: "1 1 auto", minWidth: 0, overflowWrap: "anywhere" }}>{g.file}{g.whole ? " " + tx("could not be read") : tx(": {{length}} page{{v1}} could not be read", { length: g.serious.length, v1: g.serious.length === 1 ? "" : "s" })}</b>
                {rereadBtn}
                {g.whole && <button type="button" className="ot-btn ot-btn-sm" onClick={() => open(g.file)}>{tx("Open page")}</button>}
              </div>
              {g.whole && <p className="ot-unread-why" style={{ margin: 0 }}>{g.why}{" "}{tx("You can still open it and measure by hand.")}</p>}
              {g.serious.length > 0 && <PageRows pages={g.serious} limit={limit} open={open} />}
            </>}
            {g.minorPages.length > 0 && (
              <details className="ot-disclosure">
                <summary>{g.minorPages.length} {" "}<Tx k={"page<0/> of <1/> read without some details (tables or layout). Their text is searchable."} c={[g.minorPages.length === 1 ? "" : "s", g.file]} /></summary>
                <div className="ot-disclosure-body">
                  {!g.whole && !g.serious.length && <div style={{ marginBottom: "var(--sp-2)" }}>{rereadBtn}</div>}
                  <PageRows pages={g.minorPages} limit={limit} open={open} />
                </div>
              </details>
            )}
          </div>
        );
      })}
    </div>
  );
}
