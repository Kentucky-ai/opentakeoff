// The compact "Template: [select]" a project uses to pick from the Company Library
// (pages/Library.jsx). A project with no pick of its own follows the company default,
// which is what the select shows preselected. The estimate picker also previews and
// applies a template — non-destructively, through the same decision log as typed edits.
import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { api } from "../api.js";
import "../pages/Library.css";
import { tx, formatCurrency } from "../i18n/index.js";
import { formatPrice } from "../lib/displayFormat.js";
import { templateName } from "../lib/builtinNames.js";

const TAB = { bidsheet: "bidsheets", estimate: "estimate", proposal: "proposal", rfi: "rfi" };

export function useProjectLibrary(projectId) {
  const [lib, setLib] = useState(null);
  const [choice, setChoice] = useState(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    let live = true;
    Promise.all([api.library(), api.projectLibrary(projectId)])
      .then(([l, c]) => { if (live) { setLib(l); setChoice(c); } })
      .catch((e) => live && setErr(e.message));
    return () => { live = false; };
  }, [projectId]);
  const pick = useCallback(async (kind, value) => {
    setErr("");
    try { setChoice(await api.setProjectLibrary(projectId, { [kind]: value })); return true; }
    catch (e) { setErr(e.message); return false; }
  }, [projectId]);
  return { lib, choice, pick, err };
}

function options(lib, kind) {
  if (!lib) return [];
  if (kind === "bidsheet") return lib.bidsheets.filter((b) => b.builtin || b.mapped);
  return lib.templates[kind] || [];
}

// `onPicked(kind)`: once a pick is saved (the Proposal stage renders its preview again: W10 a, the preview kept the old
// template until the drawer was reopened)
export function TemplatePick({ kind, label, state, onPicked }) {
  const { id: projectId } = useParams();   // the Library offers "Back to estimate" when it is opened from a project (audit #69)
  const { lib, choice, pick } = state;
  const rows = options(lib, kind);
  if (!lib || !choice) return <span className="lib-pick">{label} <span className="skeleton" style={{ width: 120, height: 18, display: "inline-block" }} /></span>;
  const value = choice.choice[kind];
  return (
    <label className="lib-pick" title={tx("From your Company Library — the default is preselected")}>
      {label}
      <select name={`library-${kind}`} value={value} onChange={(e) => pick(kind, e.target.value === choice.defaults[kind] ? "" : e.target.value).then((ok) => { if (ok) onPicked?.(kind); })}>
        {rows.map((t) => <option key={t.id} value={t.id}>{templateName(t)}{t.id === choice.defaults[kind] ? " " + tx("· default") : ""}</option>)}
      </select>
      <Link to={`/library?tab=${TAB[kind]}${projectId ? `&project=${encodeURIComponent(projectId)}` : ""}`}>{tx("Library")}</Link>
    </label>
  );
}

const fmtV = (field, v) => (field === "round_to" ? (v ? formatCurrency(Number(v), "USD", { minimumFractionDigits: 0, maximumFractionDigits: 2 }) : tx("off")) : `${Number(v)}%`);

export function ApplyEstimateTemplate({ projectId, state, onApplied, disabled, client = api }) {
  const [plan, setPlan] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const tid = state.choice?.choice?.estimate;
  async function open() {
    setErr(""); setBusy(true);
    try { setPlan(await api.estimateTemplatePreview(projectId, tid)); } catch (e) { setErr(e.message); }
    setBusy(false);
  }
  async function apply() {
    setBusy(true);
    try { const r = await client.estimateTemplateApply(projectId, plan.template.id, plan.rev); setPlan(null); onApplied?.(r.model, r); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  }
  const nothing = plan && !plan.markups.length && !plan.add.length && !plan.initializes;
  return (
    <>
      <button className="ot-btn ot-btn-sm" style={{ fontSize: 11, padding: "5px 10px" }} disabled={disabled || busy || !tid} onClick={open}
        title={tx("Preview what the template changes on this estimate, then apply")}>{busy && !plan ? tx("Checking…") : tx("Apply template…")}</button>
      {err && !plan && <span style={{ fontFamily: "var(--f-body)", fontSize: 11, color: "var(--c-danger)" }}>{err}</span>}
      {plan && (
        <div className="lib-modal-scrim" onClick={() => !busy && setPlan(null)}>
          <div className="lib-modal" role="dialog" aria-label={tx("Apply estimate template")} onClick={(e) => e.stopPropagation()}>
            <div>
              <div className="lib-section-title">{tx("Apply estimate template")}</div>
              <h3>{plan.template.name}</h3>
            </div>
            {plan.initializes && <p>{tx("This creates your first estimate using the template defaults.")}</p>}
            {nothing ? <div className="map-hint">{tx("This estimate already matches the template — nothing to change.")}</div> : (
              <div className="lib-diff">
                {plan.markups.map((c) => (
                  <div key={c.field} className="r"><span className="k">{c.label}</span><span className="keep">{fmtV(c.field, c.from)}</span><span>→</span><span className="add">{fmtV(c.field, c.to)}</span></div>
                ))}
                {plan.add.map((a) => (
                  <div key={`add-${a.name}`} className="r"><span className="k">+ {a.name}</span><span className="add">{a.qty ?? "—"} {a.unit}{a.unit_cost != null ? ` × ${formatPrice(a.unit_cost)}` : ""}</span><span className="keep">{a.cost_section}</span></div>
                ))}
                {plan.keep.map((a) => (
                  <div key={`keep-${a.name}`} className="r"><span className="k">{a.name}</span><span className="keep">{tx("already on the estimate — kept as typed")}</span></div>
                ))}
              </div>
            )}
            {plan.errors.length > 0 && <div style={{ fontFamily: "var(--f-body)", fontSize: 12, color: "var(--c-warning)" }}>{plan.errors.join(" · ")}</div>}
            <div className="map-hint" style={{ fontSize: 11.5 }}>{tx("Nothing on the estimate is removed or overwritten except the markups listed. Every change goes through the decision log, so it survives a reparse.")}</div>
            {err && <div style={{ fontFamily: "var(--f-body)", fontSize: 12, color: "var(--c-danger)" }}>{err}</div>}
            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
              <button className="ot-btn ot-btn-sm" onClick={() => setPlan(null)} disabled={busy}>{tx("Cancel")}</button>
              <button className="ot-btn ot-btn-sm ot-btn-primary" onClick={apply} disabled={disabled || busy || nothing || !!plan.errors.length}>{busy ? tx("Applying…") : tx("Apply to this estimate")}</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
