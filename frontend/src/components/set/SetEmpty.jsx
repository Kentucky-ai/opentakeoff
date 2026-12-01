// SetEmpty — the one empty-state pattern (art direction, 2026-10-31): a single fine line drawing in the drawing set's
// own idiom (plan / sheet / elevation, 1.5 px strokes, one teal detail), one sentence, one action — on the drafting
// grid. The drawing draws itself in once (stroke-dashoffset, 480 ms; still with reduced motion). Styles: set.css
// (.set-empty*). An optional quiet second action is allowed; never more.
//
//   <SetEmpty drawing="plan" title="No projects yet" body="Drop a plan set to start one."
//     action={<button className="ot-btn ot-btn-primary">Choose plan files</button>} />
import DraftingGrid from "./DraftingGrid.jsx";

// Each drawing sits in a 168 × 104 box. `a` marks the one accent stroke, `d` a dashed dimension / hidden line.
const DRAWINGS = {
  // a floor plan: two rooms, a door swing, a dimension line
  plan: (
    <>
      <rect x="14" y="14" width="140" height="70" />
      <line x1="92" y1="14" x2="92" y2="56" />
      <line x1="92" y1="72" x2="92" y2="84" />
      <path d="M92 56 A16 16 0 0 1 108 72" />
      <line x1="92" y1="72" x2="108" y2="72" />
      <line className="set-empty-accent" x1="14" y1="96" x2="154" y2="96" />
      <line className="set-empty-accent" x1="14" y1="92" x2="14" y2="100" />
      <line className="set-empty-accent" x1="154" y1="92" x2="154" y2="100" />
    </>
  ),
  // a drawing sheet with its title block
  sheet: (
    <>
      <rect x="24" y="8" width="120" height="88" />
      <rect x="30" y="14" width="108" height="76" className="set-empty-dim" />
      <rect className="set-empty-accent" x="98" y="70" width="40" height="20" />
      <line x1="98" y1="80" x2="138" y2="80" />
      <line x1="40" y1="30" x2="80" y2="30" />
      <line x1="40" y1="40" x2="70" y2="40" />
    </>
  ),
  // an envelope, drawn as an elevation with its flap in section
  inbox: (
    <>
      <rect x="34" y="22" width="100" height="62" />
      <polyline points="34,22 84,58 134,22" />
      <line x1="34" y1="84" x2="70" y2="54" className="set-empty-dim" />
      <line x1="134" y1="84" x2="98" y2="54" className="set-empty-dim" />
      <line className="set-empty-accent" x1="22" y1="96" x2="146" y2="96" />
    </>
  ),
  // a set of sheets and a reading glass
  search: (
    <>
      <rect x="20" y="20" width="64" height="48" />
      <rect x="28" y="12" width="64" height="48" className="set-empty-dim" />
      <circle className="set-empty-accent" cx="112" cy="62" r="20" />
      <line className="set-empty-accent" x1="126" y1="76" x2="146" y2="96" />
    </>
  ),
  // a bid calendar: one date ringed
  bids: (
    <>
      <rect x="30" y="14" width="108" height="80" />
      <line x1="30" y1="32" x2="138" y2="32" />
      <line x1="57" y1="32" x2="57" y2="94" className="set-empty-dim" />
      <line x1="84" y1="32" x2="84" y2="94" className="set-empty-dim" />
      <line x1="111" y1="32" x2="111" y2="94" className="set-empty-dim" />
      <line x1="30" y1="63" x2="138" y2="63" className="set-empty-dim" />
      <circle className="set-empty-accent" cx="97" cy="48" r="10" />
    </>
  ),
  // people on a job: three title-block cells, one taken
  team: (
    <>
      <rect x="18" y="30" width="40" height="44" />
      <rect x="64" y="30" width="40" height="44" />
      <rect x="110" y="30" width="40" height="44" className="set-empty-dim" />
      <circle className="set-empty-accent" cx="38" cy="46" r="7" />
      <path className="set-empty-accent" d="M27 66 Q38 54 49 66" />
      <circle cx="84" cy="46" r="7" />
      <path d="M73 66 Q84 54 95 66" />
    </>
  ),
  // a reviewed sheet: the double-rule stamp
  done: (
    <>
      <rect x="34" y="8" width="100" height="88" />
      <rect className="set-empty-accent" x="58" y="40" width="52" height="24" />
      <rect className="set-empty-accent" x="61" y="43" width="46" height="18" />
      <line x1="46" y1="22" x2="96" y2="22" className="set-empty-dim" />
    </>
  ),
  // something broke: a sheet with a break line
  error: (
    <>
      <rect x="34" y="8" width="100" height="88" />
      <polyline className="set-empty-accent" points="20,56 60,56 68,44 76,68 84,56 148,56" />
    </>
  ),
};
export const EMPTY_DRAWINGS = Object.keys(DRAWINGS);

/**
 * @param {object} p
 * @param {keyof DRAWINGS} [p.drawing]   which line drawing (default "sheet")
 * @param {string} p.title               the one sentence's headline (short)
 * @param {React.ReactNode} [p.body]     the one sentence
 * @param {React.ReactNode} [p.action]   the one action (a button / link element)
 * @param {React.ReactNode} [p.secondary] an optional quiet alternative
 * @param {string} [p.sheet]             a sheet number above the title ("A-000")
 * @param {"panel"|"page"|"inline"} [p.size]
 * @param {"default"|"error"} [p.tone]
 * @param {boolean} [p.framed]
 */
export default function SetEmpty({ drawing = "sheet", title, body, action, secondary, sheet, size = "panel", tone, framed, className = "", children, ...rest }) {
  return (
    <DraftingGrid className={`set-empty ${className}`.trim()} data-size={size} data-tone={tone} framed={framed ?? size === "panel"}
      role={tone === "error" ? "alert" : "status"} {...rest}>
      <div className="set-empty-in">
        <svg className="set-empty-art" viewBox="0 0 168 104" aria-hidden="true" focusable="false">{DRAWINGS[drawing] || DRAWINGS.sheet}</svg>
        {sheet && <span className="set-empty-sheet">{sheet}</span>}
        <h2 className="set-empty-title">{title}</h2>
        {body && <p className="set-empty-body">{body}</p>}
        {(action || secondary) && <div className="set-empty-actions">{action}{secondary}</div>}
        {children}
      </div>
    </DraftingGrid>
  );
}
