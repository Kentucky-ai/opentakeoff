// A popup opened from its button takes focus (W23: the Notifications panel and the More tools tray opened with focus left
// on their buttons; the panel, portalled to the end of the page, was the last thing Tab reached).
export const POPUP_FIRST = 'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Focus the popup's first control (or the popup itself) once it is in the page, a frame after it was asked to open. */
export function focusPopup(getEl, raf = (fn) => requestAnimationFrame(fn)) {
  raf(() => {
    const el = getEl();
    if (!el) return;
    (el.querySelector(POPUP_FIRST) || el).focus?.({ preventScroll: true });
  });
}
