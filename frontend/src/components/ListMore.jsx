// Bounded lists (owner, 2026-10-31: "This UI just makes pages longer and longer"). A list, feed or log that can grow
// without bound shows its first page and a "Show N more" row under it, so a busy job never turns a page into a scroll
// marathon. `useListLimit` keeps how many rows are open; it resets when `resetKey` changes (a new filter or search),
// so a filter never lands the reader two hundred rows down. Everything stays reachable: "Show all" opens the rest.
import { useEffect, useState } from "react";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export function useListLimit(page = 25, resetKey = "") {
  const [limit, setLimit] = useState(page);
  useEffect(() => { setLimit(page); }, [page, resetKey]);
  return [limit, setLimit];
}

/** The row under a bounded list: "Showing 25 of 89 projects · Show 25 more · Show all". Renders nothing when all fit. */
export default function ListMore({ shown, total, page = 25, onLimit, noun = "", className = "" }) {
  if (!(total > shown)) return null;
  const next = Math.min(page, total - shown);
  return (
    <div className={`ot-listmore ${className}`.trim()} data-list-more="">
      <span className="ot-listmore-n"><Tx k={"Showing <0/> of"} c={[shown.toLocaleString(appLocale())]} />{" "} {total.toLocaleString(appLocale())}{noun ? ` ${noun}` : ""}</span>
      <button type="button" className="ot-btn ot-btn-sm" onClick={() => onLimit(shown + next)}><Tx k={"Show <0/> more"} c={[next.toLocaleString(appLocale())]} /></button>
      {total - shown > next && <button type="button" className="ot-link" onClick={() => onLimit(total)}>{tx("Show all")}</button>}
    </div>
  );
}
