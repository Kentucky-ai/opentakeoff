// The Library's left index — read like a drawing index (the set's SheetIndex look). The Library holds everything the
// company sets up and keeps, in three groups picked by the tabs above the page (LibraryGroups): Prices & items (01 Items
// … 09 Templates, with counts and an amber △n when something there needs you, then the setup checklist below a rule),
// Company (the company's sheets with their ○ ◐ ● △ marks, Contacts) and Account (Account & AI, My account, AI & data).
// The index lists the open group only, so it stays short. The search above it looks through every group — a section or
// a named setting inside one (Password, Time zone, Letterhead) — and opens it.
// Links keep ?project; a plain click switches in place (pushes history, so Back steps back through the sections);
// ⌘/Ctrl-click opens a new tab. ↑/↓ Home/End move focus. Below 760 px the index folds into one select.
import { useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import StatusMark from "./set/StatusMark.jsx";
import { rovingIndex } from "./set/setModel.js";
import { LIBRARY_UTILITIES, entryGroup, entryLocation, findInLibrary, libraryGroups, sectionStatus } from "../lib/libraryNav.js";
import { tx, appLocale } from "../i18n/index.js";

const plainClick = (e) => !e.metaKey && !e.ctrlKey && !e.shiftKey && e.button === 0;

function Entry({ item, numbered, current, status, search, onSelect }) {
  const s = status(item.id);
  const here = current === item.id;
  return (
    <li>
      <Link className="set-index-item lib-index-item" data-set-index-item="" to={entryLocation(search, item.id)}
        aria-current={here ? "page" : undefined}
        onClick={(e) => { if (plainClick(e)) { e.preventDefault(); onSelect(item.id); } }}>
        <span className="set-index-num" aria-hidden="true">{numbered ? item.number : ""}</span>
        {/* a laptop-width index says the short name (never "Price lists & i…"); the full name stays for screen readers */}
        <span className="set-index-label" title={item.brief ? item.label : undefined}>{item.brief
          ? <><span className="lib-label-full">{item.label}</span><span className="lib-label-brief" aria-hidden="true">{item.brief}</span></> : item.label}</span>
        {/* the slot keeps its width while loading, so labels never shift */}
        <span className="lib-index-meta">
          {/* a company sheet carries its own setup mark (lib/setupModel.js sheetIndexItems) */}
          {item.status ? (item.status !== "none" ? <StatusMark status={item.status} count={item.count} size="sm" label={item.label} /> : null)
            : s?.needs ? <StatusMark status="needs" count={s.needs} size="sm" label={tx("{{label}}: {{needs}} need you", { label: item.label, needs: s.needs })} />
            : s && s.count != null && s.count > 0 ? <span className="lib-index-n">{s.count.toLocaleString(appLocale())}</span>
            : s && s.tone === "ready" ? <StatusMark status="done" size="sm" label={tx("{{label}}: ready", { label: item.label })} />
            : s && s.text && item.id === "setup" ? <span className="lib-index-n">{s.text}</span> : null}
        </span>
      </Link>
    </li>
  );
}

export default function LibraryNav({ current, data, companyItems, onSelect, onOpen }) {
  const { search } = useLocation();
  const ref = useRef(null);
  const [query, setQuery] = useState("");
  const groups = useMemo(() => libraryGroups({ companyItems }), [companyItems]);
  const group = groups.find((g) => g.id === entryGroup(current)) || groups.find((g) => g.id === "prices");
  const found = useMemo(() => findInLibrary(query, groups, search), [query, groups, search]);
  const status = (key) => sectionStatus(key, data);
  const rows = () => [...(ref.current?.querySelectorAll("[data-set-index-item]") || [])];
  const onKeyDown = (e) => {
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(e.key)) return;
    const list = rows();
    const at = list.indexOf(document.activeElement);
    if (at < 0) {   // from the search box, ↓ steps into the list
      if (e.key === "ArrowDown" && e.target.matches?.("input") && list.length) { e.preventDefault(); list[0].focus(); }
      return;
    }
    const next = rovingIndex(at, e.key, list.length, "vertical");
    if (next == null) return;
    e.preventDefault();
    list[next].focus();
  };
  const open = (hit) => { setQuery(""); onOpen(hit.location); };
  const shared = { current, status, search, onSelect };
  return (
    <nav ref={ref} className="set-index lib-index" aria-label={group.label} onKeyDown={onKeyDown}>
      <div className="lib-find" role="search">
        <input className="ot-input" type="search" value={query} placeholder={tx("Search the Library")} aria-label={tx("Search the Library")}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && found.length) { e.preventDefault(); open(found[0]); } else if (e.key === "Escape" && query) { e.preventDefault(); setQuery(""); } }} />
      </div>
      {query.trim() ? (
        <ul className="set-index-list lib-index-list lib-find-list" data-plain="" aria-live="polite">
          {found.map((hit) => (
            <li key={hit.key}>
              <Link className="set-index-item lib-index-item" data-set-index-item="" to={hit.location}
                onClick={(e) => { if (plainClick(e)) { e.preventDefault(); open(hit); } }}>
                <span className="set-index-num" aria-hidden="true" />
                <span className="set-index-label">{hit.label}{hit.within && <span className="lib-find-in">{hit.within}</span>}</span>
              </Link>
            </li>
          ))}
          {!found.length && <li className="lib-find-none">{tx("Nothing matches.")}</li>}
        </ul>
      ) : (<>
        {group.id === "prices"
          ? <ol className="set-index-list lib-index-list">{group.items.map((item) => <Entry key={item.id} item={item} numbered {...shared} />)}</ol>
          : <ul className="set-index-list lib-index-list" data-plain="">{group.items.map((item) => <Entry key={item.id} item={item} numbered={false} {...shared} />)}</ul>}
        {group.id === "prices" && <>
          <hr className="set-index-rule lib-index-list" />
          <ul className="set-index-list lib-index-list" data-secondary="">
            {LIBRARY_UTILITIES.map((item) => <Entry key={item.id} item={item} numbered={false} {...shared} />)}
          </ul>
        </>}
      </>)}
      <label className="lib-index-select">
        <span className="set-sr">{tx("Library section")}</span>
        <select className="ot-input" aria-label={tx("Library section")} value={current} onChange={(e) => onSelect(e.target.value)}>
          {groups.map((g) => (
            <optgroup key={g.id} label={g.label}>
              {g.items.map((item) => {
                const s = item.status ? null : status(item.id);
                return <option key={item.id} value={item.id}>{item.number ? `${item.number} ` : ""}{item.label}{s?.needs ? ` · △${s.needs}` : s?.count ? ` · ${s.count}` : ""}</option>;
              })}
            </optgroup>
          ))}
          {LIBRARY_UTILITIES.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
        </select>
      </label>
    </nav>
  );
}

/** The Library's three groups as tabs across the page; a tab opens its group's first section. */
export function LibraryGroups({ current, companyItems, onSelect }) {
  const groups = useMemo(() => libraryGroups({ companyItems }), [companyItems]);
  const here = entryGroup(current);
  return (
    <div className="lib-views lib-groups" role="tablist" aria-label={tx("Library")}>
      {groups.map((g) => <button key={g.id} type="button" role="tab" className="lib-view" aria-selected={here === g.id}
        onClick={() => { if (here !== g.id) onSelect(g.items[0].id); }}>{g.label}</button>)}
    </div>
  );
}
