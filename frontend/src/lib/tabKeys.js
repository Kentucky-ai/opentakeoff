// The keyboard half of the ARIA tabs pattern, for every [role=tablist] in the app (a11y pass 2): one Tab stop per list (the
// selected tab; the others are tabindex=-1), ArrowLeft/ArrowRight (ArrowUp/ArrowDown in a vertical list) move between
// tabs and wrap, Home/End jump to the ends. Moving focus does not switch tabs: Enter or Space does (manual activation), so
// a heavy stage is not loaded on the way past.

// Which tab index a key moves to (null = not a tab key).
export function tabTarget(key, index, count, vertical = false) {
  if (count < 1) return null;
  const prev = vertical ? "ArrowUp" : "ArrowLeft", next = vertical ? "ArrowDown" : "ArrowRight";
  if (key === prev) return (index - 1 + count) % count;
  if (key === next) return (index + 1) % count;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return null;
}

const tabsOf = (list) => [...list.querySelectorAll('[role="tab"]')].filter((t) => !t.disabled && t.getAttribute("aria-disabled") !== "true" && t.closest('[role="tablist"]') === list);

// Radio groups built from buttons (role=radiogroup > button[role=radio]): the same one-Tab-stop model, but arrows also CHOOSE
// (the standard radio pattern). Native <input type=radio> groups already behave this way and are left alone.
const radiosOf = (group) => [...group.querySelectorAll('button[role="radio"]')].filter((r) => !r.disabled && r.closest('[role="radiogroup"]') === group);

export function installTabKeys(doc = document) {
  const roving = () => {
    for (const group of doc.querySelectorAll('[role="radiogroup"]')) {
      const rs = radiosOf(group);
      if (!rs.length) continue;
      const cur = rs.find((r) => r.getAttribute("aria-checked") === "true") || rs[0];
      for (const r of rs) { const want = r === cur || r === doc.activeElement ? "0" : "-1"; if (r.getAttribute("tabindex") !== want) r.setAttribute("tabindex", want); }
    }
    for (const list of doc.querySelectorAll('[role="tablist"]')) {
      const tabs = tabsOf(list);
      if (!tabs.length) continue;
      const cur = tabs.find((t) => t.getAttribute("aria-selected") === "true") || tabs[0];
      // while focus is on a tab of this list it keeps its own stop, so Shift+Tab out of it still works
      for (const t of tabs) { const want = t === cur || t === doc.activeElement ? "0" : "-1"; if (t.getAttribute("tabindex") !== want) t.setAttribute("tabindex", want); }
    }
  };
  const onKey = (e) => {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    const radio = e.target.closest?.('button[role="radio"]');
    const group = radio?.closest('[role="radiogroup"]');
    if (group) {
      const rs = radiosOf(group);
      const k = { ArrowUp: "ArrowLeft", ArrowDown: "ArrowRight" }[e.key] || e.key;   // both axes, as native radios do
      const to = tabTarget(k, rs.indexOf(radio), rs.length);
      if (to == null) return;
      e.preventDefault(); rs[to].setAttribute("tabindex", "0"); rs[to].focus(); rs[to].click();
      return;
    }
    const tab = e.target.closest?.('[role="tab"]');
    const list = tab?.closest('[role="tablist"]');
    if (!list) return;
    const tabs = tabsOf(list);
    const to = tabTarget(e.key, tabs.indexOf(tab), tabs.length, list.getAttribute("aria-orientation") === "vertical");
    if (to == null) return;
    e.preventDefault();
    tabs[to].setAttribute("tabindex", "0");
    tabs[to].focus();
  };
  let raf = 0;
  const schedule = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(roving); };
  doc.addEventListener("keydown", onKey);
  doc.addEventListener("focusout", schedule, true);
  const mo = new MutationObserver(schedule);
  mo.observe(doc.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["aria-selected", "aria-checked"] });
  roving();
  return () => { doc.removeEventListener("keydown", onKey); doc.removeEventListener("focusout", schedule, true); mo.disconnect(); cancelAnimationFrame(raf); };
}
