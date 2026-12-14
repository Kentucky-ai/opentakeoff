// The sheet switcher (UI rewrite 2026-10-30, audit #79, #52): the header names the sheet the way the set does
// ("A101 FLOOR PLAN", not "Sheet 13 / 65"), a search field filters every page by number, title or level, ‹ › and
// PageUp / PageDown step through the set, and an unnamed page can be named in place.
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../brand/icons.jsx";
import { browseByPictures, filterSheets } from "../lib/sheetNames.js";
import { AvatarStack } from "./presence/Avatar.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function SheetSwitcher({ entries = [], current = "", presence = null, onPick, onStep, onRename, onBrowse, onCompare = null, onMenuOpenChange, canPrev = true, canNext = true, badgeFor = null }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hi, setHi] = useState(0);
  const [renaming, setRenaming] = useState(false);
  const [draft, setDraft] = useState("");
  const btnRef = useRef(null), panelRef = useRef(null), inputRef = useRef(null), listRef = useRef(null);
  const [at, setAt] = useState(null);
  const listId = useId();
  const cur = entries.find((e) => e.key === current) || null;
  const shown = filterSheets(entries, q);
  const pos = cur ? entries.indexOf(cur) + 1 : 0;

  useEffect(() => { if (!open) return; onMenuOpenChange?.(true); return () => onMenuOpenChange?.(false); }, [open, onMenuOpenChange]);
  useLayoutEffect(() => {
    if (!open) return;
    const r = btnRef.current.getBoundingClientRect();
    const w = Math.min(420, window.innerWidth - 16);
    setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - w - 8)), top: r.bottom + 4, width: w });
    setHi(Math.max(0, shown.findIndex((e) => e.key === current)));
    setTimeout(() => inputRef.current?.focus(), 0);
  }, [open]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (!panelRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  useEffect(() => { listRef.current?.querySelector(`[data-i="${hi}"]`)?.scrollIntoView({ block: "nearest" }); }, [hi]);

  const pick = (key) => { setOpen(false); setQ(""); btnRef.current?.focus(); if (key && key !== current) onPick(key); };
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); setOpen(false); btnRef.current?.focus(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); setHi((i) => Math.min(shown.length - 1, i + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setHi((i) => Math.max(0, i - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); pick(shown[hi]?.key); }
  };
  const saveName = () => { const v = draft.trim(); setRenaming(false); if (v && cur && onRename) onRename(cur.key, v); };

  return (
    <span className="cv-sheet-switch" data-guide="sheet-switcher">
      <button type="button" className="ot-icon-btn" onClick={() => onStep(-1)} disabled={!canPrev} aria-label={tx("Previous sheet")} title={tx("Previous sheet (Page Up)")}><Icon name="chevronLeft" size={14} /></button>
      {renaming ? (
        <input autoFocus className="ot-input cv-sheet-rename" value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={tx("Sheet name")}
          placeholder={tx("e.g. A101 Floor plan")} onBlur={saveName} onKeyDown={(e) => { if (e.key === "Enter") saveName(); if (e.key === "Escape") setRenaming(false); }} />
      ) : (
        <button ref={btnRef} type="button" className="cv-sheet-switch-face" onClick={() => { if (onBrowse && browseByPictures(entries)) onBrowse(); else setOpen((v) => !v); }} aria-haspopup="listbox" aria-expanded={open}
          aria-label={tx("Sheet: {{v1}}{{v2}}. Switch sheet", { v1: cur?.full || "none", v2: pos ? `, ${pos} of ${entries.length}` : "" })} title={tx("{{v1}}switch sheet: search by number or title", { v1: cur?.full ? `${cur.full} — ` : "" })}>
          {cur?.number && cur.named && <b>{cur.number}</b>}
          <span>{cur ? (cur.named ? cur.title || "" : cur.full) : tx("No sheet")}</span>
          {cur && presence?.get(cur.key) && <AvatarStack people={presence.get(cur.key)} max={3} size={18} label={tx("{{map2}} on this sheet with you", { map2: presence.get(cur.key).map((p) => p.name).join(", ") })} />}
          <Icon name="chevronDown" size={11} />
        </button>
      )}
      <button type="button" className="ot-icon-btn" onClick={() => onStep(1)} disabled={!canNext} aria-label={tx("Next sheet")} title={tx("Next sheet (Page Down)")}><Icon name="chevronRight" size={14} /></button>
      {cur && !cur.named && onRename && !renaming && (
        <button type="button" className="ot-btn ot-btn-sm cv-sheet-nameit" onClick={() => { setDraft(""); setRenaming(true); }} title={tx("This page has no title-block name the reader could find — name it")}>{tx("Name it")}</button>
      )}
      {open && at && createPortal(
        <div ref={panelRef} className="cv-popover cv-sheet-switch-pop" style={{ position: "fixed", left: at.left, top: at.top, width: at.width, zIndex: 100 }} onKeyDown={onKey}>
          {onBrowse && <button type="button" className="ot-btn ot-btn-sm cv-sheet-switch-browse" onClick={() => { setOpen(false); onBrowse(); }}>
            <Icon name="sheets" size={14} /><Tx k={"Browse as pictures <0>G</0>"} c={[<kbd />]} /></button>}
          <input ref={inputRef} className="ot-input" value={q} onChange={(e) => { setQ(e.target.value); setHi(0); }}
            placeholder={tx("Search sheets — A101, floor plan, level 2…")} aria-label={tx("Search sheets")} role="combobox" aria-expanded="true" aria-controls={listId}
            aria-activedescendant={shown[hi] ? `${listId}-${hi}` : undefined} />
          <div ref={listRef} id={listId} role="listbox" aria-label={tx("Sheets")} className="cv-sheet-switch-list">
            {shown.length === 0 && <div className="cv-sheet-switch-empty" role="status">{tx("No sheets match “")}{q}”.</div>}
            {shown.map((e, i) => (
              <div key={e.key} id={`${listId}-${i}`} data-i={i} role="option" aria-selected={e.key === current}
                className="cv-sheet-switch-row" data-hi={i === hi || undefined} data-superseded={e.superseded || undefined} onMouseEnter={() => setHi(i)} onClick={() => pick(e.key)}>
                <b>{e.named ? e.number : ""}</b>
                <span>{e.named ? e.title : (e.pageCount > 1 && e.fileBase ? e.fileBase : e.full)}</span>
                {!e.named && e.pageCount > 1 && <span className="cv-sheet-switch-tag">{tx("p. {{n}}", { n: e.page || 1 })}</span>}
                {presence?.get(e.key) && <AvatarStack people={presence.get(e.key)} max={3} size={18} label={tx("{{map2}} on this sheet", { map2: presence.get(e.key).map((p) => p.name).join(", ") })} />}
                {e.level && <span className="cv-sheet-switch-tag">{e.level}</span>}
                {e.superseded && <span className="cv-sheet-switch-tag" data-superseded-tag title={tx("An addendum replaced this issue: the current sheet is listed above")}>{tx("superseded")}</span>}
                {e.compare && onCompare && <button type="button" className="cv-sheet-switch-tag cv-sheet-switch-compare" data-compare-entry
                  onClick={(ev) => { ev.stopPropagation(); setOpen(false); setQ(""); onCompare(e.key); }}
                  title={tx("Compare this page with the sheet it replaces: what changed, and the takeoffs it touches")}>{tx("Compare")}</button>}
                {e.unscaled && <span className="cv-sheet-switch-tag" title={tx("No scale set yet — open the sheet and set it from the Scale chip")}>{tx("set scale")}</span>}
                {badgeFor?.(e.key)}
              </div>
            ))}
          </div>
        </div>, document.body)}
    </span>
  );
}
