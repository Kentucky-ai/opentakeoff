// The scale cards float over the drawing (UI rewrite 2026-10-30, audit #11, #12, #49, #50). They never take a row
// above the canvas — the old calibrate band pushed the drawing down ~45 px between the two clicks, so the second
// point landed in the wrong place.
//
//   ScaleSetCard   — the first measure click on an unscaled sheet: the plan's printed scale as one click, a standard
//                    scale, Calibrate, or the AI read; any points already placed are kept and measure once it is set.
//   CalibrateCard  — two clicks along a known dimension, then its real length.
//   ViewportCard   — a detail drawn at its own scale: box it on the sheet, then give it a scale or calibrate inside it.
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// "This sheet prints 3 scales": from the Plan Indexer's scale read of the sheet's own text (nothing here reads the page); a
// detail beside the plan at its own scale is measured at the sheet's scale unless it is boxed as a Viewport scale.
export function PrintedScalesHint({ scales }) {
  if (!Array.isArray(scales) || scales.length < 2) return null;
  return <p className="cv-float-warn" role="status" data-printed-scales={scales.length}>
    <Tx k={"This sheet prints <0/> scales: <1/>. A view at another scale than the sheet's is measured at the sheet's scale unless you box it with Scale → Viewport scale."} c={[scales.length, scales.join(", ")]} /></p>;
}

const lenUnitWord = (units) => (units === "metric" ? "m" : "ft");

export function ScaleSetCard({ sheetName, printedScales, detected, standard = [], onUseDetected, onPickStandard, onCalibrate, onReadAi, aiOn = false, aiBusy = false, keptPoints = 0, notToScale = false, onClose }) {
  return (
    <div className="cv-float-card" role="dialog" aria-label={tx("Set the scale for {{sheetName}}", { sheetName })} onPointerDown={(e) => e.stopPropagation()}>
      <div className="cv-float-head"><Icon name="scaleRule" size={16} /><b>{tx("Set the scale for")}{" "}{sheetName}</b>
        <button type="button" className="ot-icon-btn" aria-label={tx("Not now")} onClick={onClose}><Icon name="close" size={13} /></button></div>
      <p>{keptPoints ? tx("Your {{keptPoints}} point{{v1}} kept — they measure as soon as the scale is set.", { keptPoints, v1: keptPoints === 1 ? " is" : "s are" }) : tx("Measurements need a scale first. Nothing has been placed yet.")}</p>
      <PrintedScalesHint scales={printedScales} />
      {notToScale && <p className="cv-float-warn" role="status" data-not-to-scale><Icon name="warning" size={13} />{" "}{tx("This sheet is marked not to scale — measurements may be wrong. You can still set a scale.")}</p>}
      <div className="cv-float-actions">
        {detected && (
          <button type="button" className="ot-btn ot-btn-primary" onClick={onUseDetected} autoFocus
            title={detected.multi ? tx("This sheet shows several scales — details are often larger. Check it against a known dimension.") : tx("Printed on the sheet")}>
            {tx("Use")}{" "}{detected.label}{detected.multi ? " ±" : ""} <span className="cv-float-sub">{detected.ai ? tx("AI read") : tx("from the plan")}</span>
          </button>
        )}
        {!detected && aiOn && <button type="button" className="ot-btn" disabled={aiBusy} onClick={onReadAi}>{aiBusy ? tx("Reading the title block…") : tx("Read the scale with AI")}</button>}
        <label className="cv-float-select">{tx("Standard scale")}
          <select className="ot-input" defaultValue="" onChange={(e) => { const s = standard.find((x) => x.label === e.target.value); if (s) onPickStandard(s); }}>
            <option value="" disabled>{tx("Choose…")}</option>
            {standard.map((s) => <option key={s.label} value={s.label}>{s.label}</option>)}
          </select>
        </label>
        <button type="button" className="ot-btn" onClick={onCalibrate} title={tx("Click both ends of a known dimension, then type its length (⇧K)")}>{tx("Calibrate…")}</button>
      </div>
    </div>
  );
}

export function CalibrateCard({ points, units, length, onLength, parsedFeet, preview, onApply, onReset, onCancel, mismatch, refusal = "", lengthError = "" }) {
  const unit = lenUnitWord(units);
  return (
    <div className="cv-float-card" role="dialog" aria-label={tx("Calibrate the scale")} onPointerDown={(e) => e.stopPropagation()}>
      <div className="cv-float-head"><Icon name="calibrate" size={16} /><b>{tx("Calibrate")}</b>
        <button type="button" className="ot-icon-btn" aria-label={tx("Cancel calibration")} onClick={onCancel}><Icon name="close" size={13} /></button></div>
      {points < 2 ? (
        <p role="status"><Tx k={"Click both ends of a known dimension (<0/>/2). The longest one you can find gives the truest scale."} c={[points]} /></p>
      ) : (
        <>
          <label className="cv-float-len">{tx("Real length")}
            <input className="ot-input" autoFocus aria-label={tx("Known length in {{v1}}", { v1: unit === "m" ? tx("meters") : tx("feet") })} value={length}
              onChange={(e) => onLength(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (parsedFeet > 0 && !refusal) onApply(); } if (e.key === "Escape") onCancel(); }}
              placeholder={units === "metric" ? "meters" : `12'6 1/2"`} />
            <span>{unit}</span>
          </label>
          {preview && <p className="cv-float-sub" data-calibration-length>{preview}</p>}
          {String(length || "").trim() && !(parsedFeet > 0) && (
            <p className="cv-float-warn" role="alert" data-calibration-unreadable><Icon name="warning" size={13} /> {lengthError || (units === "metric"
              ? tx("That length can't be used. Type a number of meters greater than zero, like 12.5.")
              : tx("That length can't be used. Type feet and inches greater than zero, like 12'6 1/2\" or 12.5."))}</p>
          )}
          {refusal && <p className="cv-float-warn" role="alert" data-calibration-refused><Icon name="warning" size={13} /> {refusal}</p>}
          {mismatch && <p className="cv-float-warn" role="status"><Icon name="warning" size={13} /> {mismatch}</p>}
          <div className="cv-float-actions">
            <button type="button" className="ot-btn ot-btn-primary" disabled={!(parsedFeet > 0) || !!refusal} onClick={onApply}>{tx("Apply")}</button>
            <button type="button" className="ot-btn" onClick={onReset}>{tx("Pick again")}</button>
          </div>
        </>
      )}
    </div>
  );
}

export function ViewportCard({ printedScales, stage, units, name, onName, standard = [], scaleLabel, onPickStandard, length, onLength, parsedFeet, onCalibrate, onApply, onCancel, error, canApply }) {
  const unit = lenUnitWord(units);
  return (
    <div className="cv-float-card" role="dialog" aria-label={tx("Viewport scale")} onPointerDown={(e) => e.stopPropagation()}>
      <div className="cv-float-head"><Icon name="regionScale" size={16} /><b>{tx("Viewport scale")}</b>
        <button type="button" className="ot-icon-btn" aria-label={tx("Cancel viewport scale")} onClick={onCancel}><Icon name="close" size={13} /></button></div>
      <PrintedScalesHint scales={printedScales} />
      {stage === "box" && <p role="status">{tx("Click two opposite corners around the detail drawn at its own scale.")}</p>}
      {stage === "box2" && <p role="status">{tx("Now click the opposite corner.")}</p>}
      {(stage === "scale" || stage === "cal1" || stage === "cal2" || stage === "len") && <>
        <label className="cv-float-select">{tx("Name")}<input className="ot-input" value={name} onChange={(e) => onName(e.target.value)} maxLength={60} /></label>
        <label className="cv-float-select">{tx("Scale of this detail")}
          <select className="ot-input" value={scaleLabel || ""} onChange={(e) => { const s = standard.find((x) => x.label === e.target.value); if (s) onPickStandard(s); }}>
            <option value="">{tx("Choose, or calibrate below…")}</option>
            {standard.map((s) => <option key={s.label} value={s.label}>{s.label}</option>)}
          </select>
        </label>
        {stage === "scale" && <button type="button" className="ot-btn" onClick={onCalibrate}>{tx("Calibrate inside the box…")}</button>}
        {(stage === "cal1" || stage === "cal2") && <p role="status">{tx("Click both ends of a known dimension inside the box (")}{stage === "cal1" ? 0 : 1}/2).</p>}
        {stage === "len" && <label className="cv-float-len">{tx("Real length")}
          <input className="ot-input" autoFocus aria-label={tx("Known length in {{v1}}", { v1: unit === "m" ? tx("meters") : tx("feet") })} value={length} onChange={(e) => onLength(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (canApply) onApply(); } }} placeholder={units === "metric" ? "meters" : `4'0"`} /><span>{unit}</span></label>}
        {error && <p className="cv-float-warn" role="alert">{error}</p>}
        <div className="cv-float-actions">
          <button type="button" className="ot-btn ot-btn-primary" disabled={!canApply} onClick={onApply}>{tx("Apply to this box")}</button>
          <button type="button" className="ot-btn" onClick={onCancel}>{tx("Cancel")}</button>
        </div>
        <p className="cv-float-sub">{tx("Straight takeoffs fully inside the box use this scale. Once a sheet has viewports, takeoffs measure only inside them — box each detail you take off.")}</p>
      </>}
    </div>
  );
}
