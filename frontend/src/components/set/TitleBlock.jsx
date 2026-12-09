// TitleBlock — a page header ruled like a drawing's title block: labelled cells divided by hairlines, no cards,
// no shadows. Labels are small tracked capitals; values are 14–16 px with tabular numerals. Cells wrap onto a
// second ruled row at narrow widths (the dividers follow), and an actions slot sits in its own cell on the right.
//
//   <TitleBlock cells={[
//     { label: "Project", value: "Set E", lead: true },
//     { label: "Bid due", value: "Nov 14", note: "in 14 days", mono: true },
//     { label: "Bid total", value: formatMoney(186420), mono: true },
//     { label: "Readiness", value: "7 / 11", tone: "needs", href: "#readiness", title: "4 checks open" },
//   ]} actions={<button className="ot-btn">Send</button>} />
import StatusMark from "./StatusMark.jsx";

/**
 * @typedef {object} TitleCell
 * @property {string} label            uppercase caption (sentence case in source; CSS sets the capitals)
 * @property {React.ReactNode} value   the value; "—" is shown for null/empty
 * @property {string} [note]           a quieter second line (countdown, "of 11", source)
 * @property {boolean} [mono]          set the value in Space Mono (codes, sheet numbers, money in grids)
 * @property {boolean} [lead]          the page's name: a larger value, the cell grows first
 * @property {"default"|"accent"|"needs"|"error"|"muted"} [tone]  needs/error also draw a mark (never colour alone)
 * @property {string} [status]         an explicit StatusMark before the value
 * @property {string} [href]           value becomes a link
 * @property {() => void} [onClick]    value becomes a button
 * @property {string} [title]          tooltip / accessible description for the value
 * @property {string} [id]
 */

function CellValue({ cell }) {
  const empty = cell.value == null || cell.value === "";
  const body = empty ? <span className="set-tb-empty">—</span> : cell.value;
  const mark = cell.status || (cell.tone === "needs" ? "needs" : null);
  const inner = (
    <>
      {mark && <StatusMark status={mark} decorative size="sm" />}
      {cell.tone === "error" && !mark && <span className="set-tb-err" aria-hidden="true">!</span>}
      <span className="set-tb-text">{body}</span>
    </>
  );
  // A value that goes somewhere looks like it (underlined, with an arrow) before the pointer finds it; a plain value looks like
  // text and takes no click (dead clicks 2026-12: people clicked plain values that looked the same as links).
  const go = <span className="set-tb-go" aria-hidden="true">›</span>;
  if (cell.href) return <a className="set-tb-value set-tb-link" href={cell.href} title={cell.title}>{inner}{go}</a>;
  if (cell.onClick) return <button type="button" className="set-tb-value set-tb-link" onClick={cell.onClick} title={cell.title}>{inner}{go}</button>;
  return <span className="set-tb-value" data-plain="" title={cell.title}>{inner}</span>;
}

/**
 * @param {object} p
 * @param {TitleCell[]} p.cells
 * @param {React.ReactNode} [p.actions]   buttons on the right (own ruled cell)
 * @param {string} [p.label]              accessible name for the block (default "Summary")
 * @param {"header"|"div"|"section"} [p.as]
 * @param {"default"|"compact"} [p.density]
 */
export default function TitleBlock({ cells = [], actions, label = "Summary", as: Tag = "header", density = "default", className = "" }) {
  return (
    <Tag className={`set-tb ${className}`.trim()} data-density={density} aria-label={label}>
      <dl className="set-tb-cells">
        {cells.filter(Boolean).map((cell, i) => (
          <div key={cell.id || cell.label || i} className="set-tb-cell" data-lead={cell.lead ? "" : undefined}
            data-tone={cell.tone && cell.tone !== "default" ? cell.tone : undefined} data-mono={cell.mono ? "" : undefined}>
            <dt className="set-tb-label">{cell.label}</dt>
            <dd className="set-tb-dd">
              <CellValue cell={cell} />
              {cell.note && <span className="set-tb-note">{cell.note}</span>}
            </dd>
          </div>
        ))}
      </dl>
      {actions && <div className="set-tb-actions">{actions}</div>}
    </Tag>
  );
}
