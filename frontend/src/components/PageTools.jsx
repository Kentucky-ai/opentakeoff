// PDF page tools in the sheet gallery (phase 5 port of OpenTakeoff #578's page tools). Premium edits the PDF on its
// own server (backend/page_tools_api.py): the edited file is added as a NEW REVISION of the original — the original
// stays in the project — and every takeoff item on the moved pages moves with them (a turned page's shapes turn with
// it). The server refuses to delete a page that still carries takeoff, and to turn a page that is part of a stitch.
//
// Pure view + one callback: `onPageTool(body)` POSTs the body and resolves to the server's reply (or throws with
// its message); the canvas reloads the sheets and the takeoff afterwards.
import { useState } from "react";
import { parseSheetKey } from "../lib/sheets.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const pageOf = (k) => parseSheetKey(k).page;
const fileOf = (k) => parseSheetKey(k).file;

/** What the current selection allows. Pure, exported for tests. */
export function pageToolPlan(sel, pageCounts = {}) {
  const files = [...new Set(sel.map(fileOf))];
  const one = files.length === 1 ? files[0] : null;
  const pages = one ? [...new Set(sel.map(pageOf))].sort((a, b) => a - b) : [];
  const total = one ? pageCounts[one] || 0 : 0;
  const order = (dir) => {
    if (!one || !total || !pages.length) return null;
    const cur = Array.from({ length: total }, (_, i) => i + 1);
    const moving = new Set(pages);
    if (dir < 0 ? pages[0] === 1 : pages[pages.length - 1] === total) return null;
    const idx = dir < 0 ? [...cur.keys()] : [...cur.keys()].reverse();
    for (const i of idx) {
      const j = i + dir;
      if (moving.has(cur[i]) && j >= 0 && j < cur.length && !moving.has(cur[j])) [cur[i], cur[j]] = [cur[j], cur[i]];
    }
    return cur;
  };
  return {
    file: one, pages, files,
    canRotate: !!one && pages.length > 0,
    canDelete: !!one && pages.length > 0 && pages.length < total,
    canExtract: !!one && pages.length > 0 && pages.length < total,
    earlier: order(-1), later: order(1),
    canMerge: files.length >= 2 && files.length <= 50,
  };
}

export default function PageTools({ sel, pageCounts, onPageTool, onDone, labelOf = (k) => k, files = [] }) {
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState({ text: "", bad: false });
  const plan = pageToolPlan(sel, pageCounts);
  // deleting a page that carries takeoff asks first (the open-source app's delete-page dialog, OpenTakeoff #647)
  const [confirmDrop, setConfirmDrop] = useState(null);   // { body, sheets: {key: count} }
  const [insertFrom, setInsertFrom] = useState("");
  const others = files.filter((f) => f !== plan.file);
  const run = async (label, body) => {
    if (busy) return;
    setBusy(label); setMsg({ text: "", bad: false });
    try {
      const r = await onPageTool(body);
      const n = Object.keys(r?.moved || {}).length;
      const review = (r?.review || []).map((x) => tx("{{v1}} on {{sheet_id}}: {{reason}}", { v1: x.finish_tag || x.condition_id, sheet_id: x.sheet_id, reason: x.reason }));
      setMsg({ text: (r?.op === "extract"
        ? tx("Extracted into {{new_file}}. The original is unchanged.", { new_file: r.new_file })
        : tx("Saved as {{new_file}} (a revision of {{file}}; the original is kept).{{v1}}", { new_file: r.new_file, file: r.file, v1: n ? " " + tx("Takeoff moved with {{n}} page{{v1}}.", { n, v1: n === 1 ? "" : "s" }) : "" }))
        + (review.length ? " " + tx("Check the roll goods — {{review2}}.", { review2: review.join("; ") }) : ""), bad: false });
      onDone?.(r);
    } catch (e) {
      if (body.op === "delete" && !body.drop_takeoff && e?.detail?.code === "page_has_takeoff") setConfirmDrop({ body, sheets: e.detail.sheets || {} });
      else setMsg({ text: e?.message || String(e), bad: true });
    } finally { setBusy(""); }
  };
  const btn = (label, enabled, body, title) => (
    <button type="button" className="ssb-quiet" disabled={!enabled || !!busy} title={title}
      onClick={() => run(label, body)} data-page-tool={label}>
      {busy === label ? tx("Working…") : label}
    </button>
  );
  const named = plan.file ? `${plan.pages.length} page${plan.pages.length === 1 ? "" : "s"} of ${plan.file}` : "";
  return (
    <section className="ssb-scale-plan" aria-label={tx("Page tools")} data-page-tools>
      <strong>{plan.file ? tx("Page tools — {{named}}", { named }) : plan.canMerge ? tx("Merge {{length}} files", { length: plan.files.length }) : tx("Page tools")}</strong>
      <p>{tx("Edits make a new revision of the file; the original stays in the project and your takeoff moves with its pages.")}</p>
      {plan.file && (
        <div role="group" aria-label={tx("Edit pages")} style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {btn(tx("Rotate right"), plan.canRotate, { op: "rotate", file: plan.file, pages: plan.pages, angle: 90 }, tx("Turn the selected pages 90° clockwise — shapes on them turn too"))}
          {btn(tx("Rotate left"), plan.canRotate, { op: "rotate", file: plan.file, pages: plan.pages, angle: 270 }, tx("Turn the selected pages 90° counter-clockwise"))}
          {btn(tx("Rotate 180°"), plan.canRotate, { op: "rotate", file: plan.file, pages: plan.pages, angle: 180 }, tx("Turn the selected pages upside down"))}
          {btn(tx("Move earlier"), !!plan.earlier, { op: "reorder", file: plan.file, order: plan.earlier }, tx("Move the selected pages one place earlier in the file"))}
          {btn(tx("Move later"), !!plan.later, { op: "reorder", file: plan.file, order: plan.later }, tx("Move the selected pages one place later in the file"))}
          {btn(tx("Extract to new file"), plan.canExtract, { op: "extract", file: plan.file, pages: plan.pages }, tx("Copy the selected pages into a new file; this file is unchanged and no takeoff is copied"))}
          {btn(tx("Delete pages"), plan.canDelete, { op: "delete", file: plan.file, pages: plan.pages }, tx("Remove the selected pages — a page that carries takeoff asks first"))}
          {others.length > 0 && plan.pages.length === 1 && <span style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
            <select aria-label={tx("Insert pages from")} value={insertFrom} onChange={(e) => setInsertFrom(e.target.value)}>
              <option value="">{tx("Insert pages from…")}</option>
              {others.map((f) => <option key={f} value={f}>{labelOf(f)}</option>)}
            </select>
            {btn("Insert after this page", !!insertFrom, { op: "insert", file: plan.file, source_file: insertFrom, insert_after: plan.pages[0] }, "Put every page of the chosen file after the selected page (a new revision of this file; the takeoff on later pages moves with them)")}
          </span>}
        </div>
      )}
      {confirmDrop && (
        <div className="ot-overlay" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget) setConfirmDrop(null); }}
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setConfirmDrop(null); } }}>
          <div role="alertdialog" aria-modal="true" aria-labelledby="pt-drop-title" className="ot-dialog" data-delete-page-dialog style={{ maxWidth: 440, padding: "16px 18px" }}>
            <strong id="pt-drop-title">{Object.keys(confirmDrop.sheets).length > 1 ? tx("Delete these pages and their takeoff?") : tx("Delete this page and its takeoff?")}</strong>
            <ul style={{ margin: "8px 0", paddingLeft: 18 }}>
              {Object.entries(confirmDrop.sheets).map(([k, n]) => <li key={k}><Tx k={n === 1 ? "<0/> carries {{n}} takeoff item" : "<0/> carries {{n}} takeoff items"} values={{ n }} c={[<b>{labelOf(k)}</b>]} /></li>)}
            </ul>
            <p style={{ color: "var(--ink-muted)" }}>{Object.keys(confirmDrop.sheets).length > 1
              ? tx("The takeoff on them is deleted with the pages. A takeoff revision is saved first (Revisions → Restore brings it back) and the original file stays in the project as the earlier revision.")
              : tx("The takeoff on it is deleted with the page. A takeoff revision is saved first (Revisions → Restore brings it back) and the original file stays in the project as the earlier revision.")}</p>
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button type="button" className="ot-btn ot-btn-sm" autoFocus onClick={() => setConfirmDrop(null)}>{tx("Cancel")}</button>
              <button type="button" className="ot-btn ot-btn-sm ot-btn-danger" data-confirm-delete
                onClick={() => { const body = { ...confirmDrop.body, drop_takeoff: true }; setConfirmDrop(null); run(tx("Delete pages"), body); }}>{tx("Delete page and takeoff")}</button>
            </div>
          </div>
        </div>
      )}
      {plan.canMerge && (
        <div role="group" aria-label={tx("Merge files")} style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
          <span>{plan.files.map((f) => labelOf(f)).join(" + ")}</span>
          {btn(tx("Merge files"), true, { op: "merge", file: plan.files[0], files: plan.files.slice(1) }, tx("One file with every page of these files, in the order you picked them; their takeoff moves onto the merged pages"))}
        </div>
      )}
      {!plan.file && !plan.canMerge && <p>{tx("Select pages of one file to rotate, move, extract or delete them, or pages of two or more files to merge the files.")}</p>}
      {msg.text && <p role={msg.bad ? "alert" : "status"} style={{ color: msg.bad ? "var(--c-danger)" : "var(--ink-soft)", margin: "6px 0 0" }}>{msg.text}</p>}
    </section>
  );
}
