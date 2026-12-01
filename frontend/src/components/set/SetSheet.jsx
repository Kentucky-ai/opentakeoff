// SetSheet — the onboarding / setup layout: a sheet index of the steps on the left (○ ● △, every step reachable,
// never a blocking stepper), one decision in the centre, and a live preview of what the choice sets up on the
// right. The whole sheet sits on the drafting grid; the preview is a framed sheet on it. Narrow screens stack it:
// steps (numbers only), the decision, then the preview below.
//
//   <SetSheet steps={steps} current="trades" onSelect={go} number="G-002" title="Trades"
//     lead="Pick every trade you bid. Each one brings its own measures, conditions and schedules."
//     preview={<TradePreview …/>} footer={<><button className="ot-btn">Back</button>…</>}>
//     <TradePicker …/>
//   </SetSheet>
import { useId } from "react";
import SheetIndex from "./SheetIndex.jsx";

/**
 * @param {object} p
 * @param {import("./SheetIndex.jsx").IndexItem[]} p.steps
 * @param {string} [p.current]
 * @param {(id:string)=>void} [p.onSelect]
 * @param {string} [p.indexLabel]      the steps' nav name (default "Setup")
 * @param {string} [p.number]          the sheet number shown above the title ("G-002")
 * @param {React.ReactNode} p.title
 * @param {React.ReactNode} [p.lead]   one or two sentences under the title
 * @param {React.ReactNode} p.children the decision
 * @param {React.ReactNode} [p.preview]
 * @param {string} [p.previewLabel]
 * @param {React.ReactNode} [p.footer] Back / Skip / Continue
 * @param {boolean} [p.grid]           drafting grid behind the sheet (default true)
 */
export default function SetSheet({
  steps = [], current, onSelect, indexLabel = "Setup", number, title, lead, children, preview,
  previewLabel = "Preview", footer, grid = true, className = "",
}) {
  const titleId = `${useId()}-title`;
  return (
    <div className={`set-sheet ${grid ? "set-grid" : ""} ${className}`.trim()} data-preview={preview ? "" : undefined}>
      <div className="set-sheet-grid">
        <div className="set-sheet-index">
          <SheetIndex items={steps} current={current} onSelect={onSelect} label={indexLabel} heading={indexLabel} collapsible={false} />
        </div>
        <section className="set-sheet-main" aria-labelledby={titleId}>
          <header className="set-sheet-head">
            {number && <span className="set-sheet-no">{number}</span>}
            <h1 className="set-sheet-title" id={titleId}>{title}</h1>
            {lead && <p className="set-sheet-lead">{lead}</p>}
          </header>
          <div className="set-sheet-body">{children}</div>
          {footer && <footer className="set-sheet-foot">{footer}</footer>}
        </section>
        {preview && (
          <aside className="set-sheet-preview" aria-label={previewLabel}>
            <div className="set-sheet-preview-cap">{previewLabel}</div>
            <div className="set-sheet-preview-body">{preview}</div>
          </aside>
        )}
      </div>
    </div>
  );
}
