// SheetIndex — vertical navigation read like a drawing index: numbered stages (00 Overview · 01 Documents …) each
// with a status mark, then a rule and unnumbered utilities (Questions · Purchasing · Settings). Never a blocking
// stepper: every item is one click away.
//
// Accessibility: a <nav> landmark with its own name; the current item carries aria-current="page"; ↑/↓ (and
// Home/End) move focus through the items; the collapse toggle reports aria-expanded. Collapsed, the labels become
// visually hidden (still read aloud) and show as tooltips, so the rail keeps only numbers and marks.
//
//   <SheetIndex label="Project" current="estimate" onSelect={(id) => go(id)}
//     items={[{ id: "overview", number: "00", label: "Overview", status: "done" },
//             { id: "estimate", number: "03", label: "Estimate", status: "needs", count: 2 }]}
//     secondary={[{ id: "questions", label: "Questions", status: "needs", count: 3 }]} />
import { useRef, useState } from "react";
import StatusMark from "./StatusMark.jsx";
import { rovingIndex, sheetNumber } from "./setModel.js";
import { tx } from "../../i18n/index.js";

/**
 * @typedef {object} IndexItem
 * @property {string} id
 * @property {string} [number]   "01" (numbered items only; a number is formatted to two digits)
 * @property {string} label
 * @property {"none"|"progress"|"done"|"needs"} [status]
 * @property {number} [count]    shown with a needs mark
 * @property {string} [short]    one or two letters for a collapsed unnumbered item (default: first letter)
 * @property {string} [href]     navigate (rendered with `linkAs`)
 * @property {(id:string)=>void} [onSelect]
 * @property {boolean} [disabled]
 */

function Item({ item, numbered, current, onSelect, linkAs: LinkAs, collapsed }) {
  const isCurrent = current != null && item.id === current;
  const num = numbered ? sheetNumber(item.number) : null;
  const short = item.short || String(item.label || "").slice(0, 1);
  const content = (
    <>
      <span className="set-index-num" aria-hidden={numbered ? undefined : true}>{numbered ? num : collapsed ? short : ""}</span>
      <span className="set-index-label">{item.label}</span>
      {item.status && <StatusMark status={item.status} count={item.count} size="sm" />}
    </>
  );
  const common = {
    className: "set-index-item",
    "data-set-index-item": "",
    "aria-current": isCurrent ? "page" : undefined,
    title: collapsed ? (numbered ? `${num} ${item.label}` : item.label) : undefined,
  };
  const select = (e) => {
    if (item.disabled) { e.preventDefault(); return; }
    item.onSelect?.(item.id, item);
    onSelect?.(item.id, item);
  };
  if (item.href && !item.disabled) {
    const linkProps = LinkAs === "a" ? { href: item.href } : { to: item.href };
    return <li><LinkAs {...common} {...linkProps} onClick={select}>{content}</LinkAs></li>;
  }
  return <li><button type="button" {...common} disabled={item.disabled} onClick={select}>{content}</button></li>;
}

/**
 * @param {object} p
 * @param {IndexItem[]} p.items           numbered stages
 * @param {IndexItem[]} [p.secondary]     utilities below the rule (no numbers)
 * @param {string} [p.current]            id of the item showing now (aria-current="page")
 * @param {(id:string, item:IndexItem)=>void} [p.onSelect]
 * @param {string} [p.label]              the nav landmark's name (default "Sheets")
 * @param {string} [p.heading]            a visible caption above the list
 * @param {boolean} [p.collapsible]       show the collapse toggle (default true)
 * @param {boolean} [p.collapsed]         controlled collapsed state …
 * @param {boolean} [p.defaultCollapsed]  … or uncontrolled
 * @param {(collapsed:boolean)=>void} [p.onCollapsedChange]
 * @param {string|React.ComponentType} [p.linkAs]  "a" (default) or a router Link (receives `to`)
 */
export default function SheetIndex({
  items = [], secondary = [], current, onSelect, label = "Sheets", heading, collapsible = true,
  collapsed: collapsedProp, defaultCollapsed = false, onCollapsedChange, linkAs = "a", className = "",
}) {
  const [own, setOwn] = useState(defaultCollapsed);
  const collapsed = collapsedProp ?? own;
  const ref = useRef(null);
  const toggle = () => { const next = !collapsed; setOwn(next); onCollapsedChange?.(next); };
  const onKeyDown = (e) => {
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
    const list = [...(ref.current?.querySelectorAll("[data-set-index-item]:not(:disabled)") || [])];
    const at = list.indexOf(document.activeElement);
    if (at < 0) return;
    const next = rovingIndex(at, e.key, list.length, "vertical");
    if (next == null) return;
    e.preventDefault();
    list[next].focus();
  };
  const shared = { current, onSelect, linkAs, collapsed };
  return (
    <nav ref={ref} className={`set-index ${className}`.trim()} aria-label={label} data-collapsed={collapsed ? "" : undefined} onKeyDown={onKeyDown}>
      {(heading || collapsible) && (
        <div className="set-index-head">
          {heading && <span className="set-index-heading">{heading}</span>}
          {collapsible && (
            <button type="button" className="set-index-toggle" onClick={toggle} aria-expanded={!collapsed}
              aria-label={collapsed ? tx("Show {{label2}} names", { label2: label.toLowerCase() }) : tx("Numbers only", {  })} title={collapsed ? tx("Show names") : tx("Numbers only")}>
              <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" focusable="false">
                <path d="M2.5 3h11M2.5 13h11" stroke="currentColor" strokeWidth="1.3" fill="none" />
                <path d={collapsed ? "M6.5 6l2 2-2 2" : "M9.5 6l-2 2 2 2"} stroke="currentColor" strokeWidth="1.3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          )}
        </div>
      )}
      <ol className="set-index-list">
        {items.filter(Boolean).map((item) => <Item key={item.id} item={item} numbered {...shared} />)}
      </ol>
      {secondary.length > 0 && (
        <>
          <hr className="set-index-rule" />
          <ul className="set-index-list" data-secondary="">
            {secondary.filter(Boolean).map((item) => <Item key={item.id} item={item} numbered={false} {...shared} />)}
          </ul>
        </>
      )}
    </nav>
  );
}
