// A Settings card (pages/Settings.jsx, components/AccountAiTab.jsx) whose head folds its body away: the title is a button
// (aria-expanded, a chevron), the whole head takes the click, and each card remembers its state in this browser
// (localStorage, per card id). Cards start open; a card reached by a link (#id or ?focus=id) opens.
import { useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

export const CARD_STATE_KEY = "ot.settings.cards";

function readClosed() {
  try {
    const v = JSON.parse(localStorage.getItem(CARD_STATE_KEY) || "{}");
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch { return {}; }
}

/** Whether the card `id` starts open: open unless this browser folded it, and always when a link points at it. */
export function cardStartsOpen(id, { closed = readClosed(), hash = "", focus = "" } = {}) {
  if (!id) return true;
  if (hash === id || focus === id) return true;
  return !closed[id];
}

/** Remember the card's state (folded cards only are stored). Never throws. */
export function rememberCard(id, open) {
  if (!id) return;
  try {
    const all = readClosed();
    if (open) delete all[id]; else all[id] = true;
    localStorage.setItem(CARD_STATE_KEY, JSON.stringify(all));
  } catch { /* storage blocked: the state lasts until the page closes */ }
}

function linkTarget() {
  try { return { hash: window.location.hash.slice(1), focus: new URLSearchParams(window.location.search).get("focus") || "" }; }
  catch { return { hash: "", focus: "" }; }
}

export default function SettingsCard({ id, icon, title, sub, children, foot }) {
  const [open, setOpen] = useState(() => cardStartsOpen(id, linkTarget()));
  const toggle = () => setOpen((o) => { rememberCard(id, !o); return !o; });
  const bodyId = id ? `${id}-body` : undefined;
  const hasBody = children != null && children !== false;
  return (
    <section className="ot-card st-card" aria-labelledby={id} data-open={open ? "" : undefined}>
      <div className="ot-card-head st-card-head"
        onClick={(e) => { if (!hasBody || e.target.closest("button, a, input, select, textarea")) return; toggle(); }}>
        {icon && <span className="ot-card-ico"><Icon name={icon} size={18} /></span>}
        <div style={{ minWidth: 0, flex: 1 }}>
          <h2 id={id}>{hasBody
            ? <button type="button" className="st-card-toggle" aria-expanded={open} aria-controls={bodyId} onClick={toggle}
                title={open ? tx("Fold this section") : tx("Show this section")}>{title}</button>
            : title}</h2>
          {sub && <p>{sub}</p>}
        </div>
        {hasBody && <span className="st-card-chev" aria-hidden="true"><Icon name="chevronDown" size={16} /></span>}
      </div>
      {hasBody && <div className="ot-card-body" id={bodyId} hidden={!open}>{children}</div>}
      {foot && open && <div className="ot-card-foot">{foot}</div>}
    </section>
  );
}
