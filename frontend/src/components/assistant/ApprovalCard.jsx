import { useEffect, useState } from "react";
import { assistantApi } from "./assistantApi.js";
import { safeWebHref } from "../../lib/safeHref.js";
import { carryOnTarget as carryOnFrom } from "../../lib/assistantTurns.js";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const describe = (value) => value == null || value === "" ? "blank" : Array.isArray(value) ? value.map(describe).join("; ") :
  typeof value === "object" ? Object.entries(value).map(([key, v]) => `${key.replaceAll("_", " ")}: ${describe(v)}`).join(", ") : String(value);

// Always load the server-owned preview, even when revisiting a saved conversation.
// Text in the model reply is never the decision or the preview authority.
//
// One click (live 2026-11-05: every price took "Approve change", then "Make the change", then another model round):
// a price or a typed quantity is saved by the approval itself; any other action, once approved, goes straight on to
// the assistant without a second button. Several cards in one answer share "Approve all" (Turn.jsx).
const money = (v) => typeof v === "number" ? `$${v.toLocaleString(appLocale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : "unpriced";
export const DIRECT_ACTIONS = ["propose_price_edit", "propose_quantity_edit", "propose_estimate_changes", "propose_coverage_edit",
  "propose_shape_review"];
const qty = (v, unit) => v == null ? "—" : `${Number(v).toLocaleString(appLocale(), { maximumFractionDigits: 2 })} ${unit}`;
export const APPROVALS_CHANGED = "otp:approvals-changed";
export const carryOnTarget = (records, now) => carryOnFrom(records, DIRECT_ACTIONS, now);

export async function approveAndApply(link) {
  const record = await assistantApi.decideApproval(link.project_id, link.approval_id, true, true);
  if (record?.state === "committed") window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId: link.project_id } }));
  return record;
}

export default function ApprovalCard({ link, onContinue, onSettled, onRecord, busy }) {
  const [record, setRecord] = useState(null);
  const [error, setError] = useState("");
  const [deciding, setDeciding] = useState(false);
  const [tick, setTick] = useState(0);
  const [undoneHere, setUndone] = useState(false);
  useEffect(() => {
    const again = () => setTick((n) => n + 1);
    window.addEventListener(APPROVALS_CHANGED, again);
    return () => window.removeEventListener(APPROVALS_CHANGED, again);
  }, []);
  useEffect(() => {
    let active = true;
    assistantApi.approval(link.project_id, link.approval_id).then((r) => { if (active) setRecord(r); })
      .catch((e) => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [link.project_id, link.approval_id, busy, tick]);
  useEffect(() => { onRecord?.(record); }, [record]);   // eslint-disable-line react-hooks/exhaustive-deps
  const decide = async (approve) => {
    setDeciding(true); setError("");
    try {
      const r = approve ? await approveAndApply(link) : await assistantApi.decideApproval(link.project_id, link.approval_id, false);
      setRecord(r);
      // an action the assistant carries out continues at once: the approval was the person's one click
      if (r?.state === "approved" && !DIRECT_ACTIONS.includes(r.action))
        onContinue({ text: tx("Continue the approved request."), label: tx("Make the approved change"), approvalId: r.approval_id });
    }
    catch (e) { setError(e.message); }
    finally {
      setDeciding(false); window.dispatchEvent(new CustomEvent(APPROVALS_CHANGED));
      // an approved change wrote to the project: every open estimate / header view re-reads now (live 2026-11-06, Coffee Shop
      // run B: 16 price changes saved, the Estimate tab and bid total kept the old $15,455.51 until a page reload)
      if (approve) {
        const detail = { projectId: link.project_id };
        window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail }));
        window.dispatchEvent(new CustomEvent("otp:estimate-changed", { detail }));
      }
      onSettled?.();
    }
  };
  // a keep / delete the card did, put back exactly (backend shape_review.undo)
  const undo = async () => {
    setDeciding(true); setError("");
    try {
      await assistantApi.undoShapeReview(link.project_id, record.result.undo_id);
      setUndone(true);
      const detail = { projectId: link.project_id };
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail }));
      window.dispatchEvent(new CustomEvent("otp:estimate-changed", { detail }));
    } catch (e) { setError(e.message); }
    finally { setDeciding(false); }
  };
  const undone = undoneHere || !!record?.result?.undone;
  const preview = record?.preview;
  const plan = preview?.changes;
  const expired = record && Date.parse(record.expires_at) <= Date.now();
  const pending = record?.state === "pending" && !expired;
  return <section className="as-approval as-job" aria-label={tx("Action approval")} data-approval-id={link.approval_id}>
    <div className="as-job-body">
      <strong>{preview?.title || tx("Review proposed change")}</strong>
      {!record && !error && <p>{tx("Loading the current request…")}</p>}
      {preview?.submitted_bid_override && <p>{tx("Changes the working estimate of a submitted bid. A manager must approve.")}</p>}
      {preview?.documents && <>
        <p>{preview.documents.files} {" "}<Tx k={"source document(s), <0/> pages."} c={[preview.documents.pages]} /></p>
        {preview.documents.sheets?.length > 0 && <ul aria-label={tx("Selected pages")}>
          {preview.documents.sheets.map((sheet) => <li key={sheet}>{sheet}</li>)}
        </ul>}
        {preview.documents.profile && <p>{tx("Reader:")}{" "}{preview.documents.profile === "flooring"
          ? tx("Flooring document reader") : tx("General document reader")}.</p>}
        <p>{tx("Reads only the selected pages.")}</p>
      </>}
      {preview?.removed_rfi && <>
        <p>{tx("Remove the RFI “")}{preview.removed_rfi.title || "untitled"}”.</p>
        <p>{tx("Status:")}{" "}{preview.removed_rfi.status}. {preview.removed_rfi.rationale}</p>
        <p>{preview.warning}</p>
        {preview.scope_status_changes.length > 0 ? <ul>{preview.scope_status_changes.map((c) =>
          <li key={c.scope_id}>{c.finish_tag || tx("Scope item")}: {c.from} → {c.to}</li>)}</ul> :
          <p>{tx("No scope status holds will be lifted.")}</p>}
      </>}
      {record?.action === "propose_price_edit" && preview && <>
        <p>{preview.target === "labor_override" ? tx("Labor rate") : preview.target === "installed_price" ? tx("Installed price (labor and material)") : tx("Material price")}: {preview.label}</p>
        <p>{describe(preview.from)} → {describe(preview.to)}</p><p>{preview.warning}</p>
      </>}
      {record?.action === "propose_quantity_edit" && preview && <>
        <p>{preview.line || tx("Estimate line")}: {preview.override_from ?? preview.from ?? tx("no quantity")} → {preview.to} {String(preview.unit || "").toUpperCase()}</p>
        <p>{tx("Source:")}{" "}{preview.source}</p>
        {preview.unit_cost != null && <p>{tx("Unit cost:")}{" "}{preview.unit_cost}</p>}
        <p>{preview.warning}</p>
      </>}
      {record?.action === "propose_estimate_changes" && preview && <>
        <ul aria-label={tx("Changes")}>{(preview.items || []).map((c, i) => <li key={i}>{c.summary}{c.math ? ` (${c.math})` : ""}</li>)}</ul>
        {preview.not_included_note && <p role="note">{preview.not_included_note}</p>}
        {preview.total_before != null && <p>{tx("Estimate total:")}{" "}{money(preview.total_before)} → {money(preview.total_after)}</p>}
        {(preview.rows || []).length > 0 && <details><summary>{tx("Every line it changes (")}{preview.rows.length})</summary>
          <table><thead><tr><th>{tx("Finish")}</th><th>{tx("Line")}</th><th>{tx("Qty")}</th><th>{tx("Unit price")}</th><th>{tx("Extended")}</th></tr></thead>
            <tbody>{preview.rows.map((r, i) => <tr key={i}>
              <td>{r.finish_tag}</td><td>{r.line}</td>
              <td>{r.qty_from ?? "—"} {String(r.unit_from || "").toUpperCase()} → {r.qty ?? "—"} {String(r.unit || "").toUpperCase()}</td>
              <td>{money(r.from)} → {money(r.to)}</td><td>{money(r.extended_from)} → {money(r.extended_to)}{r.issue ? ` (${r.issue})` : ""}</td>
            </tr>)}</tbody></table>
        </details>}
        <p>{preview.warning}</p>
      </>}
      {record?.action === "propose_shape_review" && preview && <>
        <table aria-label={tx("Shapes")}><thead><tr><th>{tx("Condition")}</th><th>{tx("Sheet")}</th><th>{tx("Quantity")}</th><th>{tx("Label")}</th></tr></thead>
          <tbody>{(preview.rows || []).map((r) => <tr key={r.shape_id}>
            <td>{r.finish_tag}</td><td>{r.sheet}</td><td>{qty(r.qty, r.unit)}</td><td>{r.label || (r.cut_out_of ? "cut-out" : "")}</td>
          </tr>)}</tbody></table>
        <ul aria-label={tx("Kept totals")}>{(preview.totals || []).map((t, i) =>
          <li key={i}>{t.finish_tag}{" "}{tx("kept:")}{" "}{qty(t.from, t.unit)} → {qty(t.to, t.unit)}</li>)}</ul>
        <p>{preview.warning}</p>
      </>}
      {record?.action === "propose_coverage_edit" && preview && <>
        <p>{preview.mode === "price_list_item" ? tx("Price-list item") : tx("Estimate line")}: {preview.line} {" "}<Tx k={"— coverage <0/> → <1/> <2/> per"} c={[preview.from ?? "none", preview.to, preview.measure]} />{" "} {preview.per_unit}</p>
        <blockquote className="as-quote">“{preview.quote}”</blockquote>
        <p>{tx("Source:")}{" "}{safeWebHref(preview.url) ? <a href={safeWebHref(preview.url)} target="_blank" rel="noopener noreferrer">{preview.title_of_page || preview.url}</a> : <span>{preview.title_of_page || preview.url}</span>}
          {preview.manufacturer ? ` (${preview.manufacturer})` : ""}{tx(", retrieved")}{" "}{String(preview.retrieved_at || "").slice(0, 10)}</p>
        {preview.range_note && <p>{preview.range_note}</p>}
        {Object.keys(preview.assumes || {}).length > 0 && <p>{tx("Published for:")}{" "}{describe(preview.assumes)}</p>}
        {(preview.differs || []).length > 0 && <ul aria-label={tx("Conditions that differ")}>
          {preview.differs.map((d, i) => <li key={i} role="note">{d.note}</li>)}</ul>}
        <p>{preview.warning}</p>
      </>}
      {plan && <>
        <p>{tx("Template:")}{" "}{preview.template_name}</p>
        <ul>{plan.markups.map((c) => <li key={c.field}>{c.label}: {c.from} → {c.to}</li>)}
          {plan.add.map((c, i) => <li key={`add-${i}`}><Tx k={"Add <0/>: <1/> <2/>, unit cost"} c={[c.name, c.qty ?? tx("quantity missing"), c.unit]} />{" "} {c.unit_cost ?? "missing"}{c.qty_formula ? " " + tx("(quantity formula: {{qty_formula}})", { qty_formula: c.qty_formula }) : ""}</li>)}
          {plan.keep.map((c, i) => <li key={`keep-${i}`}>{tx("Keep existing")}{" "}{c.name}</li>)}</ul>
        {plan.errors.map((message, i) => <p key={i} role="alert">{message}</p>)}
      </>}
      {preview?.keeper && <>
        <p>{tx("Keep")}{" "}{preview.keeper.finish_tag || tx("this scope item")}.</p>
        <ul>{preview.removed_items.map((row) => <li key={row.id}>{tx("Remove")}{" "}{row.finish_tag || tx("a duplicate scope item")}</li>)}</ul>
        <p>{preview.warning}</p>
        <p>{preview.relinked_conditions.length}{" "}{tx("canvas condition(s) will be relinked.")}</p>
        <ul>{preview.keeper_changes.map((c, i) => <li key={i}>{c.field.replaceAll("_", " ").replace("measure.", "Quantity ")}: {describe(c.from)} → {describe(c.to)}</li>)}</ul>
        <details><summary>{tx("Compare scope quantities")}</summary>
          <table><thead><tr><th>{tx("Item")}</th><th>{tx("Area (SF)")}</th><th>{tx("Length (LF)")}</th><th>{tx("Wall (SF)")}</th><th>{tx("Count")}</th><th>{tx("Volume (CY)")}</th></tr></thead>
            <tbody>{[preview.keeper, ...preview.removed_items, preview.keeper_after].map((row, i) => <tr key={i}>
              <th>{i === preview.removed_items.length + 1 ? tx("Kept item after the merge") : row.finish_tag || (i === 0 ? tx("Kept item") : tx("Removed item"))}</th>
              {["area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy"].map((key) => <td key={key}>{row.measure?.[key] ?? "—"}</td>)}
            </tr>)}</tbody></table>
        </details>
      </>}
      {record && <p>{expired && record.state !== "committed" ? tx("Expired — request a fresh preview.") :
        record.state === "pending" ? tx("Nothing has changed yet. Approve exactly this change, or decline it.") :
        record.state === "approved" ? (DIRECT_ACTIONS.includes(record.action) ? tx("Approved, not saved yet. Approve again or ask the assistant to make it.") : tx("Approved. The assistant is making exactly this change.")) :
        record.state === "committed" ? (undone ? tx("Undone: the shapes are back as they were.") : tx("Done: the change is saved.{{v1}}", { v1: record.result?.note ? ` ${record.result.note}` : "" })) :
        record.state === "declined" ? tx("Declined. Nothing changed.") : tx("We couldn’t confirm whether this change ran. Check the project before changing it again.")}</p>}
      {error && <p role="alert">{error}</p>}
      <div className="as-error-actions">
        {pending && <><button type="button" className="as-btn" disabled={deciding || busy} onClick={() => decide(true)}>{DIRECT_ACTIONS.includes(record.action) ? tx("Approve and save") : tx("Approve")}</button>
          <button type="button" className="as-btn as-btn-quiet" disabled={deciding || busy} onClick={() => decide(false)}>{tx("Decline")}</button></>}
        {record?.state === "committed" && record.result?.undo_id && !undone && <button type="button" className="as-btn as-btn-quiet"
          disabled={deciding} onClick={undo}>{tx("Undo")}</button>}
        {record?.state === "approved" && !expired && <button type="button" className="as-btn" disabled={busy || deciding}
          onClick={() => onContinue({ text: tx("Continue the approved request."), label: tx("Make the approved change"), approvalId: record.approval_id })}>{tx("Make the change")}</button>}
      </div>
    </div>
  </section>;
}
