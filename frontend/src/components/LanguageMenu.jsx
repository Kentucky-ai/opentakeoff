// The language button in the top bar, beside the bell, on every page (the canvas included: Shell puts it in the
// canvas's panel row with the bell). A globe and the current language's code; the list shows each language in its own
// name, with its name in the current language under it, so someone who cannot read the current language still finds
// theirs. Same setting as Settings › Language (saved on the Kentucky AI account, shared with the platform).
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api.js";
import { tx, appLanguage, languageName } from "../i18n/index.js";
import { LANGUAGES, chooseLanguage, savedLanguage } from "../i18n/load.js";
import { tabTarget } from "../lib/tabKeys.js";
import "./LanguageMenu.css";

/** "EN", "PT", "ZH" — the short label on the button. */
export function shortCode(code) {
  return String(code || "en").split("-")[0].toUpperCase();
}

export default function LanguageMenu() {
  const here = appLanguage();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef(null), panelRef = useRef(null);
  useEffect(() => {
    if (!open) return;
    const outside = (e) => { if (!ref.current?.contains(e.target) && !panelRef.current?.contains(e.target)) setOpen(false); };
    const key = (e) => { if (e.key === "Escape") { setOpen(false); ref.current?.querySelector("button")?.focus(); } };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", key);
    requestAnimationFrame(() => panelRef.current?.querySelector('[aria-checked="true"]')?.focus());
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", key); };
  }, [open]);
  const pick = async (code) => {
    setBusy(true);
    await chooseLanguage(code, (c) => api.setAccountLanguage(c));   // reloads into the new language
    setBusy(false);
    setOpen(false);
  };
  const saved = savedLanguage();
  const inHere = (code) => { try { return new Intl.DisplayNames([here], { type: "language" }).of(code); } catch { return ""; } };
  const onKey = (e) => {   // arrow keys move through the list, Home / End to its ends; Tab closes it back onto the button
    // (W23: Home / End did nothing, and Tab from the last language left the open menu for the page's body)
    if (e.key === "Tab") { e.preventDefault(); setOpen(false); ref.current?.querySelector("button")?.focus(); return; }
    const items = [...(panelRef.current?.querySelectorAll("button[role=menuitemradio], button[role=menuitem]") || [])].filter((b) => !b.disabled);
    const next = tabTarget(e.key, items.indexOf(document.activeElement), items.length, true);
    if (next == null) return;
    e.preventDefault();
    items[next]?.focus();
  };
  return (
    <div className="ot-lang-menu" ref={ref}>
      <button type="button" className="ot-icon-btn ot-lang-btn" data-testid="language-menu"
        aria-label={tx("Language: {{name}}", { name: languageName(here) })} title={tx("Language")}
        aria-haspopup="menu" aria-expanded={!!open} aria-controls="ot-lang-list"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          const w = Math.min(280, window.innerWidth - 16);
          setOpen(open ? false : { top: r.bottom + 6, right: Math.max(8, Math.min(window.innerWidth - r.right, window.innerWidth - w - 8)) });
        }}>
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
          <circle cx="12" cy="12" r="8.5" /><path d="M3.5 12h17M12 3.5c2.4 2.3 3.6 5.1 3.6 8.5s-1.2 6.2-3.6 8.5c-2.4-2.3-3.6-5.1-3.6-8.5s1.2-6.2 3.6-8.5Z" />
        </svg>
        <span className="ot-lang-code">{shortCode(here)}</span>
      </button>
      {open && createPortal(
        <div ref={panelRef} id="ot-lang-list" className="ot-lang-panel" role="menu" aria-label={tx("Language")} onKeyDown={onKey}
          style={{ position: "fixed", top: open.top, right: open.right }}>
          {LANGUAGES.map((code) => {
            const own = languageName(code), local = inHere(code);
            return (
              <button key={code} type="button" role="menuitemradio" aria-checked={code === here} disabled={busy} lang={code}
                className="ot-lang-item" onClick={() => (code === here ? setOpen(false) : pick(code))}>
                <span className="ot-lang-names">
                  <span className="ot-lang-own">{own}</span>
                  {local && local.toLowerCase() !== own.toLowerCase() && <span className="ot-lang-local" lang={here}>{local}</span>}
                </span>
                {code === here && <span className="ot-lang-check" aria-hidden="true">✓</span>}
              </button>
            );
          })}
          {saved && (
            <button type="button" role="menuitem" className="ot-lang-item ot-lang-auto" disabled={busy} onClick={() => pick("")}>
              {tx("Use my computer's language")}
            </button>
          )}
        </div>,
        document.body)}
    </div>
  );
}
