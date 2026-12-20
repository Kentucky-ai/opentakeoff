// The set's list parts (round 2 of the art direction): what makes a list of bids read like a drawing index, not an
// admin table. Styles: set.css (.set-date, .set-strip, .set-thumb, .set-fill). Used by Projects and Bids; any list of
// projects can use them.
//
//   <DateCell date={new Date(2026, 10, 4)} urgency="in 4 days" tone="needs" />      a title-block date cell
//   <StageStrip marks={stageStrip(p).marks} current="Estimate" />                   00–04 sheet-index marks
//   <SheetThumb projectId={p.id} file="A101.pdf" sha={…} />                          the cover sheet, 48 × 36
//   <ListFill>4 open bids · drop a plan set to start another</ListFill>              the rest of the page, quietly
import { useEffect, useRef, useState } from "react";
import { authedFetch } from "../../authToken.js";
import DraftingGrid from "./DraftingGrid.jsx";
import StatusMark from "./StatusMark.jsx";
import { appLocale, tx } from "../../i18n/index.js";

// i18n: translate values
const SPOKEN = { done: "done", progress: "in progress", needs: "needs you", none: "not started" };

/**
 * A due date as a title-block cell: the day large, month and weekday small beside it, the urgency on the line below.
 * @param {{ date: Date|null, urgency?: string, tone?: ""|"needs"|"error"|"muted", empty?: string }} p
 */
export function DateCell({ date, urgency = "", tone = "", empty = "" }) {
  if (!date) return <span className="set-date" data-tone="muted"><span className="set-date-empty">{empty || tx("No bid date")}</span></span>;
  const month = date.toLocaleDateString(appLocale(), { month: "short" });
  const wd = date.toLocaleDateString(appLocale(), { weekday: "short" });
  return (
    <span className="set-date" data-tone={tone || undefined}>
      <time className="set-date-top" dateTime={`${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`}>
        <b className="set-date-day">{date.getDate()}</b>
        <span className="set-date-mw"><span>{month}</span><span>{wd}</span></span>
      </time>
      {urgency && <span className="set-date-when">{(tone === "needs" || tone === "error") && <StatusMark status="needs" decorative size="sm" />}{urgency}</span>}
    </span>
  );
}

/**
 * Where a bid stands, as the project's own sheet index marks it: five marks on a rule (Overview → Proposal), the
 * stage to work on in words underneath. `end` replaces the words (a Sent / Won / Lost stamp).
 * @param {{ marks: {id:string,label:string,status:string}[], current?: string, end?: React.ReactNode }} p
 */
export function StageStrip({ marks, current, end }) {
  const spoken = (st) => (SPOKEN[st] ? tx(SPOKEN[st]) : st);
  const said = marks.map((m) => `${m.label}: ${spoken(m.status)}`).join(", ");
  return (
    <span className="set-strip">
      <span className="set-strip-marks" role="img" aria-label={said} title={marks.map((m, i) => `0${i} ${m.label}: ${spoken(m.status)}`).join("\n")}>
        {marks.map((m) => <span key={m.id} className="set-strip-mark" data-status={m.status}><StatusMark status={m.status} decorative size="sm" /></span>)}
      </span>
      {end || (current && <span className="set-strip-now">{current}</span>)}
    </span>
  );
}

/**
 * The project's cover sheet, 48 × 36 in a hairline frame. Lazy: it asks the server's cached page thumbnail only once
 * the row scrolls into view, and falls back to a drawn blank sheet when there is no PDF or no picture.
 */
export function SheetThumb({ projectId, file, sha, title }) {
  const ref = useRef(null);
  const [src, setSrc] = useState(null);
  useEffect(() => {
    if (!projectId || !file || !/\.pdf$/i.test(file)) return undefined;
    let url = null, live = true;
    const el = ref.current;
    const load = async () => {
      try {
        const r = await authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/thumb/${encodeURIComponent(file)}?page=1&w=144${sha ? `&v=${sha}` : ""}`);
        if (!live || !r.ok || !(r.headers.get("content-type") || "").startsWith("image/")) return;
        url = URL.createObjectURL(await r.blob());
        if (live) setSrc(url);
      } catch { /* the drawn sheet stays */ }
    };
    if (!el || typeof IntersectionObserver === "undefined") { load(); return () => { live = false; if (url) URL.revokeObjectURL(url); }; }
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); load(); } }, { rootMargin: "120px" });
    io.observe(el);
    return () => { live = false; io.disconnect(); if (url) URL.revokeObjectURL(url); };
  }, [projectId, file, sha]);
  return (
    <span ref={ref} className="set-thumb" title={title} aria-hidden="true">
      {src ? <img src={src} alt="" /> : (
        <svg viewBox="0 0 48 36" focusable="false"><rect x="3" y="3" width="42" height="30" /><rect x="31" y="25" width="14" height="8" /><line x1="7" y1="9" x2="21" y2="9" /></svg>
      )}
    </span>
  );
}

/** The rest of a short list's page: the drafting grid, with one quiet line. */
export function ListFill({ children, ...rest }) {
  return <DraftingGrid className="set-fill" {...rest}><span className="set-fill-line">{children}</span></DraftingGrid>;
}
