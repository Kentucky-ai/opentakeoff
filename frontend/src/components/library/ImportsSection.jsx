// Library → 07 Price lists & imports: start an import of any list, every committed batch (imports and reviewed table
// edits) with a one-click roll-back while nothing has changed it since, and the column mappings saved per supplier.
import { useState } from "react";
import { api } from "../../api.js";
import { confirmDialog } from "../../lib/dialogs.js";
import { toast } from "../../lib/toast.js";
import { formatDay } from "../../lib/displayFormat.js";
import Stamp from "../set/Stamp.jsx";
import { EmptySheet, SectionHead, TableSkeleton } from "./parts.jsx";
import ListMore from "../ListMore.jsx";
import LibraryDrop from "./LibraryDrop.jsx";
import { batchNameText } from "../../lib/storedWords.js";
import { tx, appLocale } from "../../i18n/index.js";

const KINDS = [["items", tx("Price list (items)")], ["labor_classes", tx("Labor rates")], ["crews", tx("Crews")], ["productivity", tx("Productivity")], ["equipment", tx("Equipment rates")], ["cost_codes", tx("Cost codes")], ["taxes", tx("Tax rates")]];
const KIND_WORD = Object.fromEntries(KINDS);
const when = (s) => new Date(s).toLocaleString(appLocale(), { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });

export default function ImportsSection({ drop, canEdit, batches, reloadBatches, onImport, reloadBook, error, currency = "USD", onShowItems, onBuild }) {
  const [busy, setBusy] = useState("");
  const list = batches?.batches || [];
  const mappings = batches?.mappings || [];
  const [limit, setLimit] = useState(10);   // the newest batches; a long import history opens on request
  async function rollback(b) {
    if (!(await confirmDialog({ title: tx("Roll back “{{name}}”?", { name: batchNameText(b.name) }), tone: "danger", confirmLabel: tx("Roll back"),
      body: tx("The {{added}} {{entries}} it added are removed and the {{changed}} it changed get their earlier values back. If anything was edited since, nothing is changed and you are told which entries.", { added: b.added, entries: b.added === 1 ? tx("entry") : tx("entries"), changed: b.changed }) }))) return;
    setBusy(b.id);
    try { const r = await api.costbookRollback(b.id); toast.success(tx("Rolled back: {{removed}} removed, {{restored}} restored", { removed: r.removed, restored: r.restored })); await Promise.all([reloadBatches(), reloadBook()]); }
    catch (e) { toast.error(e.message); }
    setBusy("");
  }
  async function sharePack() {
    setBusy("pack");
    try { await api.libraryPricePack(); } catch (e) { toast.error(e.message); }
    setBusy("");
  }
  async function forget(m) {
    if (!(await confirmDialog({ title: tx("Forget the mapping for {{name}}?", { name: m.name }), confirmLabel: tx("Forget"), body: tx("The next file from this supplier opens with the columns matched by name instead.") }))) return;
    try { await api.costbookDeleteMapping(m.id); await reloadBatches(); } catch (e) { toast.error(e.message); }
  }
  return (
    <div className="lib-imports">
      <SectionHead number="07" title={tx("Price lists & imports")} lead={tx("Bring a supplier's list in, see every suspect row before it lands, and roll a whole batch back if it was wrong.")}>
        {/* with no batches yet the empty sheet below carries the one Import a price list */}
        {canEdit && <button type="button" className="ot-btn" disabled={busy === "pack"} onClick={sharePack}
          title={tx("Saves your prices, labor, sources and dates, markups and wording as one file. A colleague drops it in the same box.")}>{tx("Share with your company")}</button>}
        {canEdit && list.length > 0 && <button type="button" className="ot-btn" onClick={() => onImport("items")}>{tx("Import a price list")}</button>}
      </SectionHead>
      <LibraryDrop canEdit={canEdit} currency={currency} reloadBook={reloadBook} reloadBatches={reloadBatches} onBuild={onBuild} onWizard={onImport} onShowItems={onShowItems} flow={drop} idleOnly={!!drop} />
      {canEdit && <div className="lib-import-kinds" role="group" aria-label={tx("Import another list")}>
        <span className="lib-import-kinds-l">{tx("Also import")}</span>
        {KINDS.slice(1).map(([k, name]) => <button key={k} type="button" className="ot-btn ot-btn-sm" onClick={() => onImport(k)}>{name}</button>)}
      </div>}
      <section aria-label={tx("Import history")}>
        <h2 className="set-h">{tx("Batches")}<span className="lib-list-n">{list.length || ""}</span></h2>
        {error ? <p className="ciw-error">{error}</p> : !batches ? <TableSkeleton rows={4} label={tx("Loading imports")} /> : !list.length
          ? <EmptySheet title={tx("No imports yet")} actions={canEdit ? <button type="button" className="ot-btn ot-btn-primary" onClick={() => onImport("items")}>{tx("Import a price list")}</button> : null}>
              {tx("Each commit is listed here as a named batch: what it added and changed, who did it, and a roll-back.")}</EmptySheet>
          : <div className="set-table-wrap" style={{ "--set-table-min": "760px" }}>
            <table className="set-table lib-batches">
              <thead><tr><th>{tx("Batch")}</th><th>{tx("List")}</th><th>{tx("Committed")}</th><th data-num="">{tx("New")}</th><th data-num="">{tx("Updated")}</th><th aria-label={tx("Status and actions")} /></tr></thead>
              <tbody>{list.slice(0, limit).map((b) => (
                <tr key={b.id}>
                  <td><b>{batchNameText(b.name)}</b>{b.filename && b.filename !== b.name && <span className="lib-sub">{b.filename}{b.mapping_profile ? " " + tx("· mapping “{{mapping_profile}}”", { mapping_profile: b.mapping_profile }) : ""}</span>}</td>
                  <td>{b.grid ? tx("Reviewed table edits") : KIND_WORD[b.kind] || b.kind}</td>
                  <td>{when(b.committed_at)}{b.by && <span className="lib-sub">{tx("by")}{" "}{b.by}</span>}</td>
                  <td data-num="">{b.added}</td><td data-num="">{b.changed}</td>
                  <td className="lib-row-act">{b.rolled_back_at ? <Stamp kind="lost" size="sm" tone="muted" date={new Date(b.rolled_back_at).toLocaleDateString(appLocale(), { month: "short", day: "numeric" })}>{tx("Rolled back")}</Stamp>
                    : canEdit ? <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => rollback(b)}>{busy === b.id ? tx("Rolling back…") : tx("Roll back")}</button> : null}</td>
                </tr>))}</tbody>
            </table>
            <ListMore shown={Math.min(limit, list.length)} total={list.length} page={10} onLimit={setLimit} noun="batches" />
          </div>}
      </section>
      <section aria-label={tx("Saved supplier mappings")}>
        <h2 className="set-h">{tx("Saved supplier mappings")}<span className="lib-list-n">{mappings.length || ""}</span></h2>
        {!mappings.length ? <p className="lib-list-empty">{tx("None yet. Tick “Remember this mapping for the supplier” on an import's dry run, and that supplier's next file opens already mapped.")}</p>
          : <div className="set-table-wrap"><table className="set-table">
            <thead><tr><th>{tx("Supplier")}</th><th>{tx("List")}</th><th>{tx("Columns")}</th><th>{tx("Saved")}</th><th aria-label={tx("Actions")} /></tr></thead>
            <tbody>{mappings.map((m) => (
              <tr key={m.id}><td><b>{m.name}</b></td><td>{KIND_WORD[m.kind] || m.kind}</td><td data-wrap="">{Object.values(m.mapping).join(", ")}</td>
                <td>{formatDay(m.updated_at)}</td>
                <td className="lib-row-act">{canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => forget(m)}>{tx("Forget")}</button>}</td></tr>))}</tbody>
          </table></div>}
      </section>
    </div>
  );
}
