// Shared pieces of the setup sheets: the sheet frame (components/set/SetSheet), the one footer (Back · Skip for now ·
// the ONE next action), labelled fields, choice cards, a segmented toggle, number inputs with a unit, and the per-sheet
// draft that survives leaving and coming back (setupStore drafts).
import { draftAfterSave } from "../../lib/sheetDraft.js";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { SetSheet } from "../../components/set/index.js";
import { Icon } from "../../brand/icons.jsx";
import { indexIdFor, sheetById } from "../../lib/setupModel.js";
import { clearDraft, getDraft, putDraft } from "./setupStore.js";
import { tx } from "../../i18n/index.js";
import DecimalInput from "../../components/DecimalInput.jsx";
import { parseDecimalInput } from "../../lib/numericInput.js";

/** The sheet frame: index of steps, the one decision, the live preview. `flow` comes from SetupFlow / CompanyArea. */
export function SetupSheet({ flow, id, title, lead, preview, previewLabel = tx("What this sets up"), foot, wide = false, roomy = false, full = false, children }) {
  const meta = sheetById(id) || {};
  const cls = `setup-sheet${wide ? " setup-sheet-wide" : ""}${roomy ? " setup-sheet-roomy" : ""}${full ? " setup-sheet-full" : ""}`;
  return (
    <SetSheet steps={flow.steps} current={flow.mode === "setup" ? indexIdFor(id) : id} onSelect={flow.select} indexLabel={flow.indexLabel}
      number={flow.mode === "setup" ? meta.number : undefined} title={title || (flow.mode === "setup" ? meta.title : meta.label)}
      lead={lead ?? meta.lead} preview={preview} previewLabel={previewLabel} footer={foot} className={cls} grid={flow.mode === "setup"}>
      {children}
    </SetSheet>
  );
}

/**
 * The footer every sheet shares. In the setup flow: Back, Skip for now (when the maths does not need the sheet) and
 * the one next action. In Settings › Company: the unsaved state and Save.
 */
export function SheetFoot({ flow, id, onSave, label, canSkip = true, busy = false, disabled = false, hint = "", dirty = false, onDiscard }) {
  if (flow.mode !== "setup") {
    return (
      <>
        <span className="setup-foot-hint" role="status">{busy ? tx("Saving…") : dirty ? tx("Unsaved changes") : hint}</span>
        <div className="setup-foot-go">
          {dirty && onDiscard && <button type="button" className="ot-btn ot-btn-ghost" onClick={onDiscard} disabled={busy}>{tx("Discard")}</button>}
          {onSave && <button type="button" className="ot-btn ot-btn-primary" onClick={onSave} disabled={busy || disabled || !dirty}>{busy ? tx("Saving…") : label || tx("Save")}</button>}
        </div>
      </>
    );
  }
  const back = flow.prev(id);
  return (
    <>
      {back ? <button type="button" className="ot-btn ot-btn-ghost setup-back" onClick={() => flow.go(back)} disabled={busy}>
        <Icon name="chevronLeft" size={15} />{tx("Back")}</button> : <span />}
      <span className="setup-foot-hint" role="status">{hint}</span>
      <div className="setup-foot-go">
        {canSkip && <button type="button" className="ot-btn ot-btn-ghost" onClick={() => flow.skip(id)} disabled={busy}>{tx("Skip for now")}</button>}
        <button type="button" className="ot-btn ot-btn-primary setup-next" data-guide="setup-next" onClick={onSave} disabled={busy || disabled}>
          {busy ? tx("Saving…") : <>{label || tx("Save and continue")}<Icon name="arrowRight" size={15} /></>}</button>
      </div>
    </>
  );
}

export function Field({ id, label, help, error, optional, children, className = "" }) {
  return (
    <div className={`setup-field ${className}`.trim()}>
      <label className="setup-label" htmlFor={id}>{label}{optional && <span className="setup-opt">{tx("optional")}</span>}</label>
      {children}
      {error ? <p className="setup-error" id={`${id}-err`} role="alert">{error}</p> : help ? <p className="setup-help" id={`${id}-help`}>{help}</p> : null}
    </div>
  );
}

/** An input with a unit after it (%, days, /hr). A decimal comma is read ("6,5" is 6.5), and text that is not one number
 *  says so under the box (components/DecimalInput.jsx). */
export function UnitInput({ id, value, onChange, unit, min = 0, max, step: _step, placeholder, error, describedBy, width, ...rest }) {
  return (
    <div className="setup-unit-wrap" style={width ? { maxWidth: width } : undefined}>
      <div className="setup-unit">
        <DecimalInput id={id} value={value ?? ""} percent={unit === "%"} min={min} max={max} placeholder={placeholder}
          onChange={onChange} aria-invalid={!!error || undefined} aria-describedby={error ? `${id}-err` : describedBy} showError={false}
          errorId={`${id}-num-err`} {...rest} />
        {unit && <span className="setup-unit-mark" aria-hidden="true">{unit}</span>}
      </div>
      <UnitProblem id={id} value={value} percent={unit === "%"} min={min} max={max} />
    </div>
  );
}

function UnitProblem({ id, value, percent, min, max }) {
  const r = parseDecimalInput(value, { grouping: !percent, min, max: max ?? Infinity });
  // the plain decimal DecimalInput hands on parses clean; only text that is not one number reaches here with an error
  if (!r.error || /^-?\d*\.?\d+$/.test(String(value ?? "").trim())) return null;
  return <span className="setup-error" id={`${id}-num-err`} role="alert">{tx(r.error)}</span>;
}

/** Radio cards: one choice, each with a title and a sentence. Arrow keys move like a radio group. */
export function ChoiceCards({ name, value, onChange, options, label, columns = 1 }) {
  return (
    <div className="setup-choices" role="radiogroup" aria-label={label} data-columns={columns}>
      {options.map((o) => (
        <label key={o.value} className="setup-choice" data-on={value === o.value ? "" : undefined} data-disabled={o.disabled ? "" : undefined}>
          <input type="radio" name={name} value={o.value} checked={value === o.value} disabled={o.disabled} onChange={() => onChange(o.value)} />
          <span className="setup-choice-mark" aria-hidden="true" />
          <span className="setup-choice-text">
            <span className="setup-choice-title">{o.title}{o.badge && <span className="setup-badge">{o.badge}</span>}</span>
            {o.body && <span className="setup-choice-body">{o.body}</span>}
          </span>
        </label>
      ))}
    </div>
  );
}

/** A segmented toggle (aria-pressed buttons in a labelled group). */
export function Segmented({ label, value, onChange, options, id }) {
  const own = useId();
  const labelId = id || `${own}-l`;
  return (
    <div className="setup-seg-wrap">
      {label && <span className="setup-label" id={labelId}>{label}</span>}
      <div className="setup-seg" role="group" aria-labelledby={label ? labelId : undefined}>
        {options.map((o) => (
          <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)} title={o.title}>{o.label}</button>
        ))}
      </div>
    </div>
  );
}

/**
 * A sheet's draft: starts from the saved draft (typed before, not saved) or from `fromSaved()` once the data it needs
 * is loaded; every change is kept (sessionStorage) until saved. → [draft, update, { dirty, reset, saved }]
 */
export function useSheetDraft(sheet, fromSaved, ready) {
  const [draft, setDraft] = useState(() => getDraft(sheet));
  const base = useMemo(() => (ready ? fromSaved() : null), [ready, fromSaved]);   // eslint-disable-line react-hooks/exhaustive-deps
  const first = useRef(true);
  // a stored draft with an empty company name, kept from before the saved name was read, is dropped once the saved name
  // shows up: it would blank the name on the sheet (checked once, on the draft the sheet opened with)
  const checked = useRef(false);
  useEffect(() => {
    if (checked.current || !base) return;
    checked.current = true;
    if (draft && "company_name" in draft && !String(draft.company_name || "").trim() && String(base.company_name || "").trim()) {
      clearDraft(sheet); setDraft(null);
    }
  }, [base]);   // eslint-disable-line react-hooks/exhaustive-deps
  // No draft until something is typed: the sheet shows the saved settings as they arrive. (A copy of the first read used
  // to become the draft, so a read made before sign-in had filled the company name in froze an empty name on the sheet,
  // even across reloads, while the sidebar showed the real one.)
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    if (draft && base && JSON.stringify(draft) !== JSON.stringify(base)) putDraft(sheet, draft);
    else clearDraft(sheet);
  }, [draft, base, sheet]);
  const update = (patch) => setDraft((d) => ({ ...(d || base || {}), ...(typeof patch === "function" ? patch(d || base || {}) : patch) }));
  const dirty = !!(draft && base && JSON.stringify(draft) !== JSON.stringify(base));
  const reset = () => { clearDraft(sheet); setDraft(null); };
  // saved(sent): the save of `sent` (the draft when Save was pressed) succeeded. A draft typed into meanwhile is kept
  // (lib/sheetDraft.js); otherwise the sheet shows the saved settings. saved() with nothing settles the draft.
  const saved = (sent) => { setDraft((current) => { const next = draftAfterSave(current, sent); if (next == null) clearDraft(sheet); return next; }); };
  return [draft || base, update, { dirty, reset, saved }];
}

/** The empty-state line drawing: a fine plan fragment (rooms, a door swing, a dimension), 1.5 px, in hairline ink. */
export function PlanDrawing() {
  return (
    <svg className="setup-drawing" viewBox="0 0 160 88" width="160" height="88" aria-hidden="true" focusable="false">
      <path d="M8 12h96v64H8zM64 12v40M64 52h40M8 44h32" />
      <path d="M40 44a14 14 0 0 1 14 14" /><path d="M40 44v14" />
      <path d="M112 12h40M112 8v8M152 8v8M112 76h40v-28h-40z" />
      <path d="M120 56l24 0M120 64l16 0" />
    </svg>
  );
}

/** A skeleton in the sheet's final layout, so nothing jumps when the data arrives. */
export function SheetSkeleton({ rows = 4 }) {
  return (
    <div className="setup-skeleton" role="status" aria-label={tx("Loading")}>
      {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" style={{ height: i ? 44 : 20, width: i ? "100%" : "40%" }} />)}
    </div>
  );
}
