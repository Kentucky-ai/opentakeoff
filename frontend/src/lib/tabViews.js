// Hash-tab views (friction fix 2026-12: the route analytics clean the #hash away, so nobody could count who opened the Estimate).
// Pure (scripts/test_friction_analytics.mjs). Each time a hash tab is SHOWN (opened, or switched to): tab_viewed {page, tab}, and
// for the project's Estimate also estimate_viewed {} (the funnel step). Re-renders of the same tab send nothing; a tab name that
// is not on the page's list is "other" (never free text from the address bar).
export const TAB_PAGES = Object.freeze({
  project: ["overview", "documents", "takeoff", "estimate", "proposal", "questions", "purchasing", "settings"],
  settings: ["account-ai", "account", "company", "contacts", "ai", "members"],
});

export function createTabViews(track = () => {}) {
  const last = new Map();   // page|scope -> the tab shown last
  return {
    /** `tab` is shown on `page` (for `scope`: a project id, kept here only, never sent). True when it was sent. */
    shown(page, tab, scope = "") {
      const known = TAB_PAGES[page];
      if (!known || !tab) return false;
      const t = known.includes(tab) ? tab : "other";
      const key = `${page}|${scope}`;
      if (last.get(key) === t) return false;
      last.set(key, t);
      try {
        track("tab_viewed", { page, tab: t });
        if (page === "project" && t === "estimate") track("estimate_viewed", {});
      } catch { /* analytics never break the page */ }
      return true;
    },
    /** The page was left: the next visit's first tab counts again. */
    left(page, scope = "") { last.delete(`${page}|${scope}`); },
  };
}
