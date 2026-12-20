// A safety net for keyboard focus (a11y pass 2). When the element that had focus is removed from the page (a form that closes
// after its last button, a stage that swaps for the next, a row that is deleted), the browser drops focus on <body> and a
// keyboard person is back at the top of the sidebar, 20 Tab stops from where they were. This puts focus on the page's heading
// (tabindex -1, so it is announced and the next Tab goes into the content). It acts only when the old element is really gone
// and nothing else took focus; code that moves focus itself, and open dialogs, are left alone.
export function installFocusRescue(doc = document) {
  const onOut = (e) => {
    const gone = e.target;
    if (e.relatedTarget || !gone || gone === doc.body || gone === doc.documentElement) return;
    // wait for React to finish the swap; a handler that refocuses (or a dialog that restores focus) wins
    setTimeout(() => requestAnimationFrame(() => {
      const a = doc.activeElement;
      if (gone.isConnected || (a && a !== doc.body)) return;
      if (doc.querySelector('[aria-modal="true"]') || !doc.hasFocus()) return;
      const main = doc.getElementById("ot-main");
      if (!main) return;
      const h = main.querySelector("h1") || main;
      if (!h.hasAttribute("tabindex")) h.setAttribute("tabindex", "-1");
      h.focus({ preventScroll: true });
    }), 0);
  };
  doc.addEventListener("focusout", onOut, true);
  return () => doc.removeEventListener("focusout", onOut, true);
}

// A step that replaces the control that had focus (Library's Accept: the button goes disabled while it saves, the browser
// drops focus on <body>, then the review gives way to the done banner) hands focus to what replaced it, when focus is
// still lost. Focus someone put elsewhere in the meantime stays where it is. Returns whether it moved focus.
export function takeLostFocus(el, doc = typeof document !== "undefined" ? document : null) {
  if (!el || !doc) return false;
  const a = doc.activeElement;
  if (a && a !== doc.body && a !== doc.documentElement && a.isConnected !== false) return false;
  el.focus?.({ preventScroll: true });
  return true;
}
