// Inspector — the one right-side drawer (400 px) that replaces pop-up editors and nested modals: details, source,
// history, "used in" as tabs; a title and subtitle; a footer for the decisive buttons.
//
// Behaviour
// - Esc closes (unless something inside already handled it, or a modal dialog above it has focus).
// - Opening moves focus into the drawer; closing returns it to whatever opened it.
// - Wide screens: `placement="inline"` takes a column of the page (PageFrame's inspector slot) and the page stays
//   usable beside it; `placement="fixed"` floats it at the right edge, still non-modal.
// - Narrow screens (≤ 900 px): always an overlay with a scrim — modal, focus kept inside, a click on the scrim closes.
// - Tabs follow the WAI-ARIA tabs pattern: ←/→ (Home/End) move between tabs, the panel is labelled by its tab.
//
//   <Inspector open={!!line} onClose={() => setLine(null)} title="RB-1 rubber base" subtitle="09 65 13 · Flooring"
//     tabs={[{ id: "details", label: "Details", content: <Fields …/> }, { id: "source", label: "Source", content: … }]}
//     footer={<button className="ot-btn ot-btn-primary">Mark reviewed</button>} />
import { useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import { Icon } from "../../brand/icons.jsx";
import { rovingIndex } from "./setModel.js";
import { tx } from "../../i18n/index.js";

const NARROW = "(max-width: 900px)";
function subscribeNarrow(fn) {
  let mq;
  try { mq = matchMedia(NARROW); mq.addEventListener?.("change", fn); } catch { /* no matchMedia */ }
  return () => mq?.removeEventListener?.("change", fn);
}
const isNarrow = () => { try { return matchMedia(NARROW).matches; } catch { return false; } };
/** True while the viewport is at most 900 px wide. */
export function useNarrow() { return useSyncExternalStore(subscribeNarrow, isNarrow, () => false); }

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * @param {object} p
 * @param {boolean} p.open
 * @param {() => void} p.onClose
 * @param {React.ReactNode} p.title
 * @param {React.ReactNode} [p.subtitle]
 * @param {React.ReactNode} [p.eyebrow]       a small caption above the title ("Estimate line")
 * @param {{id:string,label:string,content:React.ReactNode,count?:number}[]} [p.tabs]
 * @param {string} [p.tab]                    controlled active tab id …
 * @param {string} [p.defaultTab]             … or uncontrolled (default: first tab)
 * @param {(id:string)=>void} [p.onTabChange]
 * @param {React.ReactNode} [p.footer]
 * @param {React.ReactNode} [p.children]      body when there are no tabs (or extra content above them)
 * @param {"fixed"|"inline"} [p.placement]
 * @param {string} [p.label]                  accessible name when the title is not plain text
 */
export default function Inspector({
  open, onClose, title, subtitle, eyebrow, tabs, tab: tabProp, defaultTab, onTabChange, footer, children,
  placement = "fixed", label, className = "",
}) {
  const narrow = useNarrow();
  const modal = narrow;
  const ref = useRef(null);
  const opener = useRef(null);
  const uid = useId();
  const titleId = `${uid}-title`;
  const [ownTab, setOwnTab] = useState(defaultTab || tabs?.[0]?.id);
  const active = tabProp ?? (tabs?.some((t) => t.id === ownTab) ? ownTab : tabs?.[0]?.id);
  const setTab = (id) => { setOwnTab(id); onTabChange?.(id); };

  // focus in on open, back to the opener on close
  useEffect(() => {
    if (!open) return undefined;
    opener.current = document.activeElement;
    const panel = ref.current;
    panel?.focus({ preventScroll: true });
    // while open, the page beside it stays usable (wide screens): the last thing focused outside the drawer —
    // e.g. the next row the user opened — is where focus goes back to
    const track = (e) => { if (panel && !panel.contains(e.target)) opener.current = e.target; };
    document.addEventListener("focusin", track);
    return () => {
      document.removeEventListener("focusin", track);
      const back = opener.current;
      if (back && typeof back.focus === "function" && document.contains(back)) {
        const inside = !document.activeElement || document.activeElement === document.body || panel?.contains(document.activeElement);
        if (inside) back.focus({ preventScroll: true });
      }
    };
  }, [open]);

  // Esc closes, from anywhere on the page, unless a modal dialog other than this one holds focus
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      const t = e.target instanceof Element ? e.target : null;
      const otherModal = t?.closest?.('[aria-modal="true"]');
      // a modal around this one (the project's page drawer) is not "another dialog on top"
      if (otherModal && otherModal !== ref.current && !otherModal.contains(ref.current)) return;
      e.preventDefault();
      onClose?.();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const trap = (e) => {
    if (!modal || e.key !== "Tab") return;
    const list = [...ref.current.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null);
    if (!list.length) { e.preventDefault(); return; }
    const first = list[0], last = list[list.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === ref.current)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };
  const onTabKey = (e, i) => {
    const next = rovingIndex(i, e.key, tabs.length, "horizontal");
    if (next == null) return;
    e.preventDefault();
    setTab(tabs[next].id);
    ref.current?.querySelector(`#${CSS.escape(`${uid}-tab-${tabs[next].id}`)}`)?.focus();
  };
  const activeTab = tabs?.find((t) => t.id === active);

  return (
    <>
      {modal && <div className="set-insp-scrim" onClick={onClose} aria-hidden="true" />}
      <aside ref={ref} className={`set-insp ${className}`.trim()} data-placement={modal ? "overlay" : placement}
        role="dialog" aria-modal={modal ? "true" : "false"} aria-labelledby={label ? undefined : titleId} aria-label={label}
        tabIndex={-1} onKeyDown={trap}>
        <header className="set-insp-head">
          <div className="set-insp-titles">
            {eyebrow && <div className="set-insp-eyebrow">{eyebrow}</div>}
            <h2 className="set-insp-title" id={titleId}>{title}</h2>
            {subtitle && <div className="set-insp-sub">{subtitle}</div>}
          </div>
          <button type="button" className="set-insp-close" onClick={onClose} aria-label={tx("Close")} title={tx("Close (Esc)")}>
            <Icon name="close" size={16} />
          </button>
        </header>
        {tabs?.length > 0 && (
          <div className="set-insp-tabs" role="tablist" aria-label={tx("Sections")}>
            {tabs.map((t, i) => (
              <button key={t.id} type="button" role="tab" id={`${uid}-tab-${t.id}`} className="set-insp-tab"
                aria-selected={t.id === active} aria-controls={`${uid}-panel`} tabIndex={t.id === active ? 0 : -1}
                onClick={() => setTab(t.id)} onKeyDown={(e) => onTabKey(e, i)}>
                {t.label}{t.count != null && <span className="set-insp-tab-n">{t.count}</span>}
              </button>
            ))}
          </div>
        )}
        <div className="set-insp-body" {...(activeTab ? { role: "tabpanel", id: `${uid}-panel`, "aria-labelledby": `${uid}-tab-${activeTab.id}`, tabIndex: 0 } : {})}>
          {children}
          {activeTab?.content}
        </div>
        {footer && <footer className="set-insp-foot">{footer}</footer>}
      </aside>
    </>
  );
}
