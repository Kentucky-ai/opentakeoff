// The Library's left index — read like a drawing index (the set's SheetIndex look): 01 Items … 09 Templates, then the
// setup checklist below a rule. Each entry shows what the page already knows: a count (mono, quiet) and an amber △n
// when something there needs you (items with no price or a sample price; a letterhead with no company details).
// Links keep ?project; a plain click switches in place (pushes history, so Back steps back through the sections);
// ⌘/Ctrl-click opens a new tab. ↑/↓ Home/End move focus. Below 760 px the index folds into one select.
import { useRef } from "react";
import { Link, useLocation } from "react-router";
import StatusMark from "./set/StatusMark.jsx";
import { rovingIndex } from "./set/setModel.js";
import { LIBRARY_INDEX, LIBRARY_UTILITIES, indexEntry, sectionSearch, sectionStatus } from "../lib/libraryNav.js";
import { tx, appLocale } from "../i18n/index.js";

function Entry({ item, numbered, current, status, search, onSelect }) {
  const s = status(item.id);
  const here = current === item.id;
  return (
    <li>
      <Link className="set-index-item lib-index-item" data-set-index-item="" to={{ search: sectionSearch(search, item.id) }}
        aria-current={here ? "page" : undefined}
        onClick={(e) => { if (!e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0) { e.preventDefault(); onSelect(item.id); } }}>
        <span className="set-index-num" aria-hidden="true">{numbered ? item.number : ""}</span>
        {/* a laptop-width index says the short name (never "Price lists & i…"); the full name stays for screen readers */}
        <span className="set-index-label" title={item.brief ? item.label : undefined}>{item.brief
          ? <><span className="lib-label-full">{item.label}</span><span className="lib-label-brief" aria-hidden="true">{item.brief}</span></> : item.label}</span>
        {/* the slot keeps its width while loading, so labels never shift */}
        <span className="lib-index-meta">
          {s?.needs ? <StatusMark status="needs" count={s.needs} size="sm" label={tx("{{label}}: {{needs}} need you", { label: item.label, needs: s.needs })} />
            : s && s.count != null && s.count > 0 ? <span className="lib-index-n">{s.count.toLocaleString(appLocale())}</span>
            : s && s.tone === "ready" ? <StatusMark status="done" size="sm" label={tx("{{label}}: ready", { label: item.label })} />
            : s && s.text && item.id === "setup" ? <span className="lib-index-n">{s.text}</span> : null}
        </span>
      </Link>
    </li>
  );
}

export default function LibraryNav({ tab, data, onSelect }) {
  const { search } = useLocation();
  const ref = useRef(null);
  const current = indexEntry(tab);
  const status = (key) => sectionStatus(key, data);
  const onKeyDown = (e) => {
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
    const list = [...(ref.current?.querySelectorAll("[data-set-index-item]") || [])];
    const at = list.indexOf(document.activeElement);
    const next = at < 0 ? null : rovingIndex(at, e.key, list.length, "vertical");
    if (next == null) return;
    e.preventDefault();
    list[next].focus();
  };
  const shared = { current, status, search, onSelect };
  return (
    <nav ref={ref} className="set-index lib-index" aria-label={tx("Library")} onKeyDown={onKeyDown}>
      <ol className="set-index-list lib-index-list">
        {LIBRARY_INDEX.map((item) => <Entry key={item.id} item={item} numbered {...shared} />)}
      </ol>
      <hr className="set-index-rule lib-index-list" />
      <ul className="set-index-list lib-index-list" data-secondary="">
        {LIBRARY_UTILITIES.map((item) => <Entry key={item.id} item={item} numbered={false} {...shared} />)}
      </ul>
      <label className="lib-index-select">
        <span className="set-sr">{tx("Library section")}</span>
        <select className="ot-input" aria-label={tx("Library section")} value={current} onChange={(e) => onSelect(e.target.value)}>
          {[...LIBRARY_INDEX, ...LIBRARY_UTILITIES].map((item) => {
            const s = status(item.id);
            return <option key={item.id} value={item.id}>{item.number ? `${item.number} ` : ""}{item.label}{s?.needs ? ` · △${s.needs}` : s?.count ? ` · ${s.count}` : ""}</option>;
          })}
        </select>
      </label>
    </nav>
  );
}
