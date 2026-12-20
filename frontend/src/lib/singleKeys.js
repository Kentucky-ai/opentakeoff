// WCAG 2.1.4 Character Key Shortcuts: the canvas answers bare letters (V A L C R …) and digits. A person using speech input or
// whose keys are easy to hit by accident needs to switch them off. This is that switch (Keyboard shortcuts panel, canvas),
// kept in this browser. Off: bare character keys do nothing on the canvas; Ctrl/⌘ combinations, Enter, Esc, Tab, Backspace,
// Delete, Page Up/Down and the arrows still work, and the toolbar and Ctrl+K menu reach every tool.
const KEY = "ot_single_key_shortcuts";
const EVT = "ot:singlekeys";

export function getSingleKeys() {
  try { if (typeof localStorage === "undefined") return true; return localStorage.getItem(KEY) !== "0"; } catch { return true; }
}
export function setSingleKeys(on) {
  try { if (typeof localStorage !== "undefined") localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* private mode: this session only */ }
  _session = !!on;
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent(EVT, { detail: !!on }));
}
export const onSingleKeysChange = (fn) => { const h = (e) => fn(!!e.detail); window.addEventListener(EVT, h); return () => window.removeEventListener(EVT, h); };
let _session = null;   // when storage is unavailable the choice still holds until reload
const current = () => (_session == null ? getSingleKeys() : _session);

// Does this key press count as a character-key shortcut that is switched off?
export function blocksKey(e, on) {
  if (on) return false;
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  if (typeof e.key !== "string" || e.key.length !== 1 || e.key === " ") return false;   // Enter, Esc, Tab, arrows, Page keys, Space (pan)
  // "?" opens the shortcuts list, the only place the switch is turned back on (retest G15: with them off, ? was off too)
  if (e.key === "?") return false;
  const t = e.target;
  const tag = t && t.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return false;
  if (t && t.getAttribute && /^(textbox|combobox|searchbox|spinbutton)$/.test(t.getAttribute("role") || "")) return false;
  return true;
}

export function installSingleKeyGuard(doc = document) {
  const onKey = (e) => {
    if (!doc.querySelector('.ot-shell[data-surface="canvas"]')) return;   // the estimate grid and the forms keep their own keys
    if (blocksKey(e, current())) e.stopImmediatePropagation();
  };
  window.addEventListener("keydown", onKey, true);   // first in line: registered before the canvas's own handlers
  return () => window.removeEventListener("keydown", onKey, true);
}
