// The project workspace's shared frame (redesign v2 §4): the stage heading every stage wears, ruled sections, the
// project's ⋯ menu, and the hook that lands a deep link (`#estimate/placeholder`, `#proposal/send`) on the exact block
// it names. The title block and the sheet index themselves are the set foundation's (components/set).
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../../brand/icons.jsx";
import ProjectAssistantActions from "../../components/ProjectAssistantActions.jsx";
import { stageMeta } from "../../lib/projectNav.js";
import { menuPlacement, visibleBounds } from "../../lib/menuPlacement.js";
import { tx } from "../../i18n/index.js";

// the assistant's page names for each stage (components/ProjectAssistantActions.jsx)
const ASSISTANT_PAGE = { documents: "docs", takeoff: "scope", estimate: "estimate", proposal: "bid", questions: "decisions", purchasing: "rfq" };

/**
 * The heading of a stage: its sheet number and name, one line on what it is for, and its ONE next action on the right
 * (the primary button). `status` is a short sentence saying where the stage stands.
 */
export function StageHead({ stage, status, action, children }) {
  const meta = stageMeta(stage) || { label: stage };
  return (
    <header className="pw-stage-head">
      <div className="pw-stage-title">
        {meta.number && <p className="pw-stage-no" aria-hidden="true">{meta.number}</p>}
        <h2 className="pw-stage-h">{meta.label}</h2>
        <p className="pw-stage-purpose">{status || meta.purpose}</p>
      </div>
      <div className="pw-stage-actions">
        {children}
        <ProjectAssistantActions page={ASSISTANT_PAGE[stage]} />
        {action}
      </div>
    </header>
  );
}

/** A ruled section inside a stage. `id` is its deep-link name (`#stage/id` scrolls here and marks it). */
export function Section({ id, title, count, aside, children, className = "", level = 2 }) {
  const H = `h${level}`;
  return (
    <section className={`pw-section ${className}`.trim()} data-section={id} aria-labelledby={id ? `pw-sec-${id}` : undefined}>
      {title && (
        <div className="pw-section-head">
          <H className="set-h pw-section-h" id={id ? `pw-sec-${id}` : undefined}>
            <span>{title}</span>{count != null && <span className="set-h-n">{count}</span>}
          </H>
          {aside && <div className="pw-section-aside">{aside}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

/**
 * Land a deep link: once the stage is showing, scroll `[data-section="<section>"]` (or its first path part) into view
 * and draw a brief teal rule round it, so a person following "Fix" sees exactly where they arrived.
 * `tick` changes on every navigation, so following the same link twice lands twice.
 */
export function useSectionReveal(rootRef, active, section, tick) {
  useLayoutEffect(() => {
    if (!active || !section) return undefined;
    let frame = 0, timer = 0, tries = 0;
    const find = () => {
      const root = rootRef.current;
      if (!root) return null;
      const parts = section.split("/");
      // the exact block, then its own name inside a step (#proposal/track/exports → the Files section), then the step
      const names = [section, ...(parts.length > 1 ? [parts.at(-1)] : []), ...parts.slice(0, -1).map((_, i) => parts.slice(0, parts.length - 1 - i).join("/"))];
      for (const name of names) {
        const el = root.querySelector(`[data-section="${CSS.escape(name)}"]`);
        if (el && !el.closest("[hidden]")) return el;
      }
      return null;
    };
    const go = () => {
      const el = find();
      // a block that loads its own data (an opened question, #questions/q/<id>) can land well after the stage shows:
      // every frame for the first ~0.7 s, then every 100 ms for up to 8 s more (fix round H1: the link often missed it)
      if (!el) { tries += 1; if (tries < 40) frame = requestAnimationFrame(go); else if (tries < 120) timer = setTimeout(go, 100); return; }
      for (let p = el; p && p !== rootRef.current; p = p.parentElement) if (p.tagName === "DETAILS") p.open = true;
      // scroll only when the block is not already in view (a whole step such as #proposal/compose sits at the top)
      const r = el.getBoundingClientRect();
      if (r.top < 0 || r.top > window.innerHeight * 0.55) el.scrollIntoView({ block: "start", behavior: matchMedia(tx("(prefers-reduced-motion: reduce)")).matches ? "auto" : "smooth" });
      el.classList.remove("pw-arrived");
      void el.offsetWidth;
      el.classList.add("pw-arrived");
      const focusable = el.querySelector("[data-focus-first], input:not([type=hidden]):not([disabled]), select, textarea");
      if (focusable && el.dataset.focus === "field") focusable.focus({ preventScroll: true });
    };
    frame = requestAnimationFrame(go);
    return () => { cancelAnimationFrame(frame); clearTimeout(timer); };
  }, [active, section, tick]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** The project's secondary actions behind one ⋯ button: keyboard operable (focus moves in, arrows, Esc returns). */
export function ProjectMenu({ items, trigger = null }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null), btn = useRef(null), list = useRef(null);
  // all of the menu stays on screen: above the button when it does not fit below (the Estimate's Export sits low in the
  // Bid total card), lined up on the left when the card would cut it, scrolling inside itself when taller than the room
  const [place, setPlace] = useState(null);
  useLayoutEffect(() => {
    if (!open) { setPlace(null); return; }
    const m = list.current, b = btn.current;
    if (!m || !b) return;
    setPlace(menuPlacement({ button: b.getBoundingClientRect(), menu: m.getBoundingClientRect(), bounds: visibleBounds(ref.current) }));
  }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    (ref.current?.querySelector("[role^=menuitem][aria-checked=true]") || ref.current?.querySelector("[role^=menuitem]:not(:disabled)"))?.focus();
    const onDown = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const onKey = (e) => {
      if (e.key === "Escape") { setOpen(false); btn.current?.focus(); return; }
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const all = [...(ref.current?.querySelectorAll("[role^=menuitem]:not(:disabled)") || [])];
      const at = all.indexOf(document.activeElement);
      all[(at + (e.key === "ArrowDown" ? 1 : all.length - 1)) % all.length]?.focus();
      e.preventDefault();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return (
    <div ref={ref} className="ot-more">
      {/* trigger ({ label, icon }): a labelled button (Export) instead of the ⋯ */}
      {/* trigger.iconOnly: a square icon button (the Estimate's grouping and filter) instead of a labelled one */}
      <button ref={btn} type="button" className={trigger && !trigger.iconOnly ? "ot-btn ot-btn-sm" : "ot-btn ot-btn-square"} aria-haspopup="menu" aria-expanded={open}
        aria-label={trigger ? trigger.label : tx("More project actions")} title={trigger ? trigger.title || trigger.label : tx("More")}
        aria-pressed={trigger?.active ? true : undefined} data-testid={trigger?.testid} onClick={() => setOpen((o) => !o)}>
        {trigger?.iconOnly ? <Icon name={trigger.icon} size={16} />
          : trigger ? <><Icon name={trigger.icon || "download"} size={14} />{trigger.label}<Icon name="chevronDown" size={12} /></> : <Icon name="more" size={18} />}
      </button>
      {open && (
        <div ref={list} className="ot-menu ot-more-menu" role="menu" aria-label={trigger ? trigger.label : tx("Project actions")}
          data-up={place?.up ? "" : undefined} data-align={place?.alignLeft ? "left" : undefined}
          style={place?.maxHeight ? { maxHeight: place.maxHeight, overflowY: "auto" } : undefined}>
          {/* { heading } names the choices under it; { checked } makes an item one of a set of choices (a tick on the chosen) */}
          {items.filter(Boolean).map((it, i) => it === "sep"
            ? <div key={i} className="ot-menu-sep" role="separator" />
            : it.heading ? <div key={`h${i}`} className="ot-menu-label" role="presentation">{it.heading}</div>
            : (
              <button key={`${i}-${it.label}`} type="button" role={it.checked != null ? "menuitemradio" : "menuitem"} aria-checked={it.checked != null ? !!it.checked : undefined}
                className={`ot-menu-item${it.danger ? " is-danger" : ""}`} disabled={it.disabled}
                onClick={() => { setOpen(false); it.run(); }}>
                {it.checked != null ? <span className="ot-menu-tick" aria-hidden="true">{it.checked && <Icon name="check" size={14} />}</span> : <Icon name={it.icon} size={16} />}
                {it.label}{it.hint && <span className="ot-menu-hint">{it.hint}</span>}
              </button>
            ))}
        </div>
      )}
    </div>
  );
}

/** A quiet empty block on the drafting grid: what fills it, and the one way there. */
export function EmptySheet({ title, children, action }) {
  return (
    <div className="pw-empty set-grid" role="status">
      <p className="pw-empty-title">{title}</p>
      {children && <p className="pw-empty-body">{children}</p>}
      {action && <div className="pw-empty-action">{action}</div>}
    </div>
  );
}
