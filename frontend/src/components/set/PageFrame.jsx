// PageFrame — the frame every page wears, taken from the takeoff canvas: the canvas's graphite top bar, a title
// block under it, an optional sheet index on the left, the content, and one inspector slot on the right. Any
// page (dashboard, bids, inbox, library, settings, team, a project) is the same frame with different cells.
//
//   <PageFrame
//     bar={<FrameBar title="Set E" sub="Bid · Flooring" actions={<BarButton>Estimate</BarButton>} />}
//     titleBlock={{ cells: [...], actions: <button className="ot-btn ot-btn-primary">Send</button> }}
//     index={<SheetIndex items={stages} current="estimate" … />}
//     inspector={<Inspector placement="inline" open={!!sel} … />}>
//     …page content…
//   </PageFrame>
//
// scroll="frame" (default) fills its parent and scrolls the content area only — the app layout.
// scroll="page" lets the document scroll, with the bar, index and inspector sticky — long pages and galleries.
import TitleBlock from "./TitleBlock.jsx";

/**
 * The canvas's graphite top bar. Tokens are re-pointed inside it (as on the canvas and the shell's .ot-topbar), so
 * .ot-btn, .ot-icon-btn and links placed in it follow without extra rules.
 * @param {object} p
 * @param {React.ReactNode} [p.lead]     back button / brand at the far left
 * @param {React.ReactNode} [p.title]    bold name …
 * @param {React.ReactNode} [p.sub]      … with a quiet second line (save state, stage)
 * @param {React.ReactNode} [p.children] centre controls
 * @param {React.ReactNode} [p.actions]  right end
 */
export function FrameBar({ lead, title, sub, children, actions, className = "" }) {
  return (
    <header className={`set-bar ${className}`.trim()}>
      {lead}
      {(title || sub) && (
        <div className="set-bar-title">
          {title && <b>{title}</b>}
          {sub && <span>{sub}</span>}
        </div>
      )}
      {children && <div className="set-bar-mid">{children}</div>}
      {actions && <div className="set-bar-end">{actions}</div>}
    </header>
  );
}

/** A quiet top-bar button (the canvas's .cv-bar-btn); pass aria-pressed for toggles. */
export function BarButton({ children, className = "", ...rest }) {
  return <button type="button" className={`set-bar-btn ${className}`.trim()} {...rest}>{children}</button>;
}

/** A hairline divider between top-bar groups. */
export function BarRule() { return <span className="set-bar-rule" aria-hidden="true" />; }

/**
 * @param {object} p
 * @param {React.ReactNode} [p.bar]          usually a <FrameBar/>; omit inside the app shell that already has one
 * @param {object|React.ReactNode} [p.titleBlock]  TitleBlock props ({cells, actions}) or a ready element
 * @param {React.ReactNode} [p.index]        a <SheetIndex/>
 * @param {React.ReactNode} [p.inspector]    an <Inspector placement="inline"/> (renders nothing while closed)
 * @param {React.ReactNode} p.children
 * @param {"frame"|"page"} [p.scroll]
 * @param {string} [p.mainLabel]             accessible name of the content region (also its hidden h1 inside the app shell)
 * @param {boolean} [p.heading]              false when the page draws its own h1
 */
export default function PageFrame({ bar, titleBlock, index, inspector, children, scroll = "frame", mainLabel, heading = true, className = "", ...rest }) {
  const tb = titleBlock && !isElement(titleBlock) ? <TitleBlock {...titleBlock} /> : titleBlock;
  return (
    <div className={`set-frame ${className}`.trim()} data-scroll={scroll} {...rest}>
      {bar}
      {tb}
      <div className="set-frame-body" data-index={index ? "" : undefined}>
        {index && <div className="set-frame-index">{index}</div>}
        {/* the page's main landmark — unless it sits inside the app shell (no bar), whose <main> already is one */}
        {bar ? <main className="set-frame-main" aria-label={mainLabel}>{children}</main>
          : <div className="set-frame-main" role={mainLabel ? "region" : undefined} aria-label={mainLabel}>
            {/* the page's h1 for a screen reader (a page that draws its own passes heading={false}) */}
            {mainLabel && heading && <h1 className="ot-sr">{mainLabel}</h1>}{children}</div>}
        {inspector && <div className="set-frame-insp">{inspector}</div>}
      </div>
    </div>
  );
}

function isElement(x) { return x != null && typeof x === "object" && "$$typeof" in x; }
