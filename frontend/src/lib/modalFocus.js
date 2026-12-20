// Keyboard focus for every aria-modal dialog, in one place (a11y pass 2). A modal that is open must (1) take focus when it
// opens, (2) keep Tab / Shift+Tab inside it, and (3) hand focus back to what opened it when it closes. Dialogs that already do
// this themselves keep working: this only acts when focus is outside the dialog, or at its first/last stop, and not after a
// handler that already called preventDefault().
export const FOCUSABLE = 'a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"]),[contenteditable="true"],summary,iframe,audio[controls],video[controls]';

// Where Tab should go: null = let the browser do it (a middle stop), otherwise the item to focus.
export function nextFocus(items, activeIndex, shift) {
  if (!items.length) return "none";
  if (activeIndex < 0) return shift ? items[items.length - 1] : items[0];
  if (shift && activeIndex === 0) return items[items.length - 1];
  if (!shift && activeIndex === items.length - 1) return items[0];
  return null;
}

// A modal that went away takes focus with it when focus was on the page's body or still on something inside it (a drawer
// that is hidden rather than unmounted keeps document.activeElement on its button until the browser's focus fixup runs):
// then focus goes back to what opened it (live test 2026-12-15: Esc on the Proposal drawer left focus on a background
// money button).
export function focusLeftWith(active, body, gone) {
  return !active || active === body || !!(gone && gone.contains && gone.contains(active));
}

export function installModalFocus(doc = document) {
  const stack = [];   // open modals, oldest first: { el, opener }
  let lastOutside = null;   // the last element focused outside every modal: what opened the next one
  const visible = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
  const items = (el) => [...el.querySelectorAll(FOCUSABLE)].filter((e) => e.tabIndex >= 0 && visible(e) && !e.closest("[inert]"));
  const insideModal = (n) => !!(n && n.closest && n.closest('[aria-modal="true"]'));
  // A page's own autofocus can land a moment after the dialog mounts (the setup page's name field): within a short window of
  // a dialog opening, focus that goes to the page behind it is brought back in.
  const onFocusIn = (e) => {
    if (insideModal(e.target)) return;
    const top = stack[stack.length - 1];
    if (top && top.el.isConnected && Date.now() - top.at < 800 && !e.target.closest?.("[data-tour-card]")) { const first = items(top.el)[0]; if (first) { first.focus({ preventScroll: true }); return; } }
    lastOutside = e.target;
  };
  const sync = () => {
    const live = [...doc.querySelectorAll('[aria-modal="true"]')].filter((el) => visible(el));
    for (let i = stack.length - 1; i >= 0; i--) {
      if (live.includes(stack[i].el)) continue;
      const [gone] = stack.splice(i, 1);
      const a = doc.activeElement;
      if (!stack.length && focusLeftWith(a, doc.body, gone.el) && gone.opener && gone.opener.isConnected) gone.opener.focus({ preventScroll: true });
    }
    for (const el of live) {
      if (stack.some((s) => s.el === el)) continue;
      stack.push({ at: Date.now(), el, opener: lastOutside && lastOutside.isConnected ? lastOutside : doc.activeElement });
      if (!el.contains(doc.activeElement)) {
        const first = items(el)[0];
        if (first) first.focus({ preventScroll: true });
        else { if (el.tabIndex < 0 && !el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1"); el.focus({ preventScroll: true }); }
      }
    }
  };
  const onKey = (e) => {
    if (e.key !== "Tab" || e.defaultPrevented || !stack.length) return;
    const top = stack[stack.length - 1].el;
    if (!top.isConnected) return;
    const list = items(top);
    const at = list.indexOf(doc.activeElement);
    // focus is on something inside the dialog that the list does not know (a custom widget): the browser's own order is right
    if (at < 0 && top.contains(doc.activeElement)) return;
    const next = nextFocus(list, at, e.shiftKey);
    if (next === "none") { e.preventDefault(); top.focus?.(); return; }
    if (next) { e.preventDefault(); next.focus(); }
  };
  doc.addEventListener("focusin", onFocusIn, true);
  doc.addEventListener("keydown", onKey);
  const mo = new MutationObserver(() => sync());
  mo.observe(doc.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-modal", "hidden"] });
  sync();
  return () => { doc.removeEventListener("focusin", onFocusIn, true); doc.removeEventListener("keydown", onKey); mo.disconnect(); };
}
