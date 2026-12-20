// Shared empty / error / loading states for every page outside the canvas (redesign v2 §1, R4). They sit on the
// drafting grid (never behind data), say where you are in one line, and offer ONE clear next action (plus at most one
// quiet secondary). Loading is a skeleton in the final layout — the same title-block cells and table rows the page will
// draw — so nothing jumps when the data lands. Styles: styles/platform.css (.ps-*).
//
//   <EmptyState mark="none" title="No bids yet" body="…" action={{ label: "New project", to: "/projects/start" }} />
//   <ErrorState title="Projects didn't load" error={err} onRetry={load} />
//   <LoadingTable rows={6} cols={[40, 18, 12, 12, 10]} label="Loading projects" />
import { Link } from "react-router";
import { SetEmpty, StatusMark } from "../set/index.js";
import { Icon } from "../../brand/icons.jsx";
import { tx } from "../../i18n/index.js";

/**
 * One action: a route (`to`), a link (`href`) or a handler (`onClick`).
 * @typedef {{ label: string, to?: string, href?: string, onClick?: () => void, icon?: string, primary?: boolean, tour?: string }} StateAction
 */
export function StateAction({ action, primary = false }) {
  if (!action) return null;
  const cls = `ot-btn${primary || action.primary ? " ot-btn-primary" : " ot-btn-ghost"}`;
  const body = <>{action.icon && <Icon name={action.icon} size={16} />}{action.label}</>;
  const extra = action.tour ? { "data-tour": action.tour } : {};
  if (action.to) return <Link className={cls} to={action.to} {...extra}>{body}</Link>;
  if (action.href) return <a className={cls} href={action.href} {...extra}>{body}</a>;
  return <button type="button" className={cls} onClick={action.onClick} disabled={action.disabled} {...extra}>{body}</button>;
}

const DRAWING_FOR = { inbox: "inbox", search: "search", team: "team", archive: "sheet", upload: "plan", folder: "plan", calendar: "bids" };

/**
 * The shared empty state: the foundation's pattern (components/set/SetEmpty.jsx) — a fine line drawing, one sentence,
 * one action (plus at most one quiet alternative), on the drafting grid.
 * @param {object} p
 * @param {string} p.title
 * @param {React.ReactNode} [p.body]
 * @param {StateAction} [p.action]      the one next action (primary)
 * @param {StateAction} [p.secondary]   a quiet alternative
 * @param {string} [p.drawing]          plan · sheet · inbox · search · bids · team · done · error
 * @param {string} [p.icon]             legacy: picks a drawing (inbox → inbox, search → search, …)
 * @param {string} [p.mark]             legacy: "done" picks the reviewed-sheet drawing
 * @param {string} [p.sheet]            a sheet number above the title (e.g. "A-000")
 * @param {"page"|"panel"|"inline"} [p.size]
 */
export function EmptyState({ title, body, action, secondary, drawing, icon, mark, sheet, size = "panel", children, className = "", ...rest }) {
  const art = drawing || DRAWING_FOR[icon] || (mark === "done" ? "done" : "sheet");
  return (
    <SetEmpty drawing={art} title={title} body={body} sheet={sheet} size={size} className={className}
      action={action ? <StateAction action={action} primary /> : null} secondary={secondary ? <StateAction action={secondary} /> : null} {...rest}>
      {children}
    </SetEmpty>
  );
}

/** An error the page can recover from: what failed in words, the server's message, and Try again. */
export function ErrorState({ title = "This didn't load", error, onRetry, secondary, size = "panel", className = "" }) {
  const message = typeof error === "string" ? error : error?.message;
  return (
    <SetEmpty drawing="error" tone="error" title={title} body={message} size={size} className={className}
      action={onRetry ? <button type="button" className="ot-btn ot-btn-primary" onClick={onRetry}><Icon name="refresh" size={16} />{tx("Try again")}</button> : null}
      secondary={secondary ? <StateAction action={secondary} /> : null} />
  );
}

/** A skeleton of a `.set-table`: the real header height and 36 px rows, so the table lands without a jump. */
export function LoadingTable({ rows = 6, cols = [36, 18, 12, 12, 12], label = "Loading" }) {
  return (
    <div className="set-table-wrap ps-loading" aria-busy="true" aria-label={label} role="status">
      <table className="set-table" data-fixed="">
        <thead><tr>{cols.map((w, i) => <th key={i} style={{ width: `${w}%` }}><span className="set-skel" style={{ width: "40%" }} /></th>)}</tr></thead>
        <tbody>
          {Array.from({ length: rows }, (_, r) => (
            <tr key={r}>{cols.map((_, c) => <td key={c}><span className="set-skel" style={{ width: `${c === 0 ? 70 - (r % 3) * 12 : 55 - (r % 2) * 15}%` }} /></td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Title-block-shaped skeleton cells (same heights as TitleBlock) for a page whose numbers are still loading. */
export function loadingCells(labels) {
  return labels.map((label, i) => ({ label: tx(label), value: <span className="set-skel" style={{ width: i === 0 ? 96 : 28, height: 14 }} />, lead: i === 0,
    note: <span className="set-skel" style={{ width: i === 0 ? 72 : 56 }} /> }));
}

/** A row of saved views / filters (a segmented row of buttons with counts). Keyboard: ←/→ move, the pressed one is the view. */
export function ViewTabs({ views, value, onChange, label = "Views" }) {
  const onKey = (e, i) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const next = views[(i + d + views.length) % views.length];
    onChange(next.id);
    e.currentTarget.parentElement?.querySelectorAll("button")[(i + d + views.length) % views.length]?.focus();
  };
  return (
    <div className="ps-views" role="group" aria-label={label}>
      {views.map((v, i) => (
        <button key={v.id} type="button" className="ps-view" aria-pressed={value === v.id} onClick={() => onChange(v.id)} onKeyDown={(e) => onKey(e, i)}
          tabIndex={value === v.id ? 0 : -1} title={v.title}>
          {v.mark && <StatusMark status={v.mark} decorative size="sm" />}
          <span>{v.label}</span>
          {v.count != null && <span className="ps-view-n">{v.count}</span>}
        </button>
      ))}
    </div>
  );
}
