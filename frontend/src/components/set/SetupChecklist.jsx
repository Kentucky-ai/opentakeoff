// SetupChecklist — the dashboard's "finish setting up" list. An item ticks off only when the work is really done
// (the caller decides `done`; a count still open keeps it open). Progress is a ruled line with a tick per item that
// drafts in (stroke-dashoffset) as items complete — instantly under reduced motion. The first open item is marked
// "Next". Dismissible through `onDismiss` (the caller keeps it reachable from Company settings).
//
//   <SetupChecklist title="Finish setting up" onDismiss={hide} items={[
//     { id: "company", label: "Company and region", done: true, href: "/settings#company" },
//     { id: "prices", label: "Replace sample prices", count: 23, detail: "Flooring starter kit", onClick: openLibrary },
//   ]} />
import { useEffect, useId, useState } from "react";
import { Icon } from "../../brand/icons.jsx";
import StatusMark from "./StatusMark.jsx";
import { checklistProgress, checklistSummary, markCount } from "./setModel.js";
import { tx } from "../../i18n/index.js";

/**
 * @typedef {object} ChecklistItem
 * @property {string} id
 * @property {string} label
 * @property {boolean} [done]
 * @property {number} [count]          things still to do (amber, mono)
 * @property {string} [detail]         a quieter second line
 * @property {string} [href]
 * @property {() => void} [onClick]
 */

/**
 * @param {object} p
 * @param {ChecklistItem[]} p.items
 * @param {string} [p.title]
 * @param {() => void} [p.onDismiss]       shows a dismiss button when given
 * @param {string|React.ComponentType} [p.linkAs]  "a" (default) or a router Link (receives `to`)
 * @param {2|3|4} [p.level]                heading level of the title (default 2)
 */
export default function SetupChecklist({ items = [], title = "Finish setting up", onDismiss, linkAs: LinkAs = "a", level = 2, className = "" }) {
  const id = useId();
  const p = checklistProgress(items);
  // draft the line in from zero on first paint, then follow progress
  const [drawn, setDrawn] = useState(0);
  useEffect(() => {
    const f = requestAnimationFrame(() => setDrawn(p.percent));
    return () => cancelAnimationFrame(f);
  }, [p.percent]);
  const H = `h${Math.min(6, Math.max(2, level))}`;
  return (
    <section className={`set-check ${className}`.trim()} aria-labelledby={`${id}-h`} data-complete={p.complete ? "" : undefined}>
      <div className="set-check-head">
        <H className="set-check-title" id={`${id}-h`}>{title}</H>
        <span className="set-check-sum" id={`${id}-sum`}>{checklistSummary(items)}</span>
        {onDismiss && (
          <button type="button" className="set-check-dismiss" onClick={onDismiss} aria-label={tx("Dismiss {{title2}}", { title2: title.toLowerCase() })} title={tx("Dismiss — always in Company settings")}>
            <Icon name="close" size={15} />
          </button>
        )}
      </div>
      <svg className="set-check-rule" height="7" role="progressbar" aria-valuemin={0} aria-valuemax={p.total} aria-valuenow={p.done}
        aria-labelledby={`${id}-sum`}>
        <line className="set-check-base" x1="0" y1="5.5" x2="100%" y2="5.5" />
        {Array.from({ length: p.total + 1 }, (_, i) => {
          const x = `${p.total ? (i / p.total) * 100 : 0}%`;   // the svg's overflow is visible, so the end ticks are whole
          return <line key={i} className="set-check-tick" data-on={i <= p.done ? "" : undefined} x1={x} y1="1" x2={x} y2="5.5" />;
        })}
        <line className="set-check-ink" x1="0" y1="5.5" x2="100%" y2="5.5" pathLength="100" strokeDasharray="100 100" strokeDashoffset={100 - drawn} />
      </svg>
      <ol className="set-check-list">
        {items.filter(Boolean).map((it) => {
          const isNext = p.next?.id === it.id;
          const n = it.done ? null : markCount(it.count);
          const body = (
            <>
              <StatusMark status={it.done ? "done" : "none"} decorative />
              <span className="set-check-text">
                <span className="set-check-label">{it.label}</span>
                {it.detail && <span className="set-check-detail">{it.detail}</span>}
              </span>
              {n != null && <span className="set-check-n" aria-label={tx("{{n}} to do", { n })}>{n}</span>}
              {isNext && <span className="set-check-next">{tx("Next")}</span>}
              {(it.href || it.onClick) && <span className="set-check-go" aria-hidden="true"><Icon name="chevronRight" size={14} /></span>}
            </>
          );
          const state = it.done ? tx("Done") : tx("To do");
          const common = { className: "set-check-row", "data-done": it.done ? "" : undefined, "data-next": isNext ? "" : undefined };
          let row;
          if (it.href) row = <LinkAs {...common} {...(LinkAs === "a" ? { href: it.href } : { to: it.href })} aria-describedby={`${id}-${it.id}-s`}>{body}</LinkAs>;
          else if (it.onClick) row = <button type="button" {...common} onClick={it.onClick} aria-describedby={`${id}-${it.id}-s`}>{body}</button>;
          else row = <div {...common}>{body}</div>;
          return <li key={it.id}>{row}<span className="set-sr" id={`${id}-${it.id}-s`}>{state}</span></li>;
        })}
      </ol>
    </section>
  );
}
