import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { toast } from "../lib/toast.js";
import { byline, dismissKey, isDismissed, keyRows, qtyChange, sections, signedMoney, tradeGroups, visitOnce } from "../lib/catchup.js";
import { noticeWhen } from "./NotificationBell.jsx";
import { identityColor } from "./LineProvenance.jsx";
import { useTeamColors } from "../hooks/useTeamColors.js";
import "../styles/catchup.css";
import { scrollBehavior } from "../lib/motion.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// "Since you left" (Slack Catch Up / Linear Pulse grade) on the project Overview: what others changed since this
// person was last here, read deterministically from the change log (backend collab/catchup.py) — quantities with
// their dollar effect by trade, questions answered, what is addressed to you, what waits for review, addenda and who
// worked on what. Closed it shows the headline and the few rows that matter; open, each section (bounded, the rest
// counted with a link to the full activity). "Mark caught up" moves the person's baseline to now (server-side);
// the × hides it until something newer happens. Collaboration storage only; nothing renders without a change.
export function useCatchUp(projectId, enabled) {
  const [data, setData] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!projectId || !enabled) { setData(null); return undefined; }
    let live = true;
    visitOnce(projectId, () => api.projectVisit(projectId))
      .catch(() => null)
      .then(() => api.catchUp(projectId))
      .then((d) => { if (live) setData(d); })
      .catch(() => { if (live) setData(null); });
    return () => { live = false; };
  }, [projectId, enabled, tick]);
  return [data, setData, () => setTick((n) => n + 1)];
}

function readDismissed(pid) {
  try { return localStorage.getItem(dismissKey(pid)); } catch { return null; }
}

export default function CatchUpPanel({ projectId, enabled, currency = "USD" }) {
  const [data, setData] = useCatchUp(projectId, enabled);
  const team = useTeamColors(projectId, enabled);
  const [open, setOpen] = useState(false);
  const [hidden, setHidden] = useState(() => readDismissed(projectId));
  const [busy, setBusy] = useState(false);
  if (!data || data.empty || isDismissed(hidden, data)) return null;
  const cur = data.quantities?.currency || currency;
  const dismiss = () => {
    try { localStorage.setItem(dismissKey(projectId), String(data.seq)); } catch { /* hidden for this view only */ }
    setHidden(String(data.seq));
  };
  const caughtUp = async () => {
    setBusy(true);
    try {
      await api.markCaughtUp(projectId, data.seq);
      setData({ ...data, empty: true });
      toast(tx("You're caught up. New changes will show here next time."), { key: "catchup" });
    } catch (e) {
      toast(e.message || tx("Couldn't mark caught up — try again."), { tone: "error", key: "catchup" });
    } finally { setBusy(false); }
  };
  const all = sections(data, 3);
  const rows = keyRows(data, 4);
  const q = data.quantities || {};
  const totalRows = all.reduce((n, s) => n + s.items.length + s.more, 0);
  return (
    <section className="cu" aria-labelledby="cu-h" data-catchup="">
      <div className="cu-head">
        <span className="cu-mark" aria-hidden="true"><Icon name="revisions" size={15} /></span>
        <h2 className="cu-h" id="cu-h">{tx("Since you left")}</h2>
        <span className="cu-when">{noticeWhen(data.since)}</span>
        {q.lines_total > 0 && <span className="cu-net" title={tx("The dollar effect of the estimate lines others changed, priced the same way before and after")}>
          {signedMoney(q.cost_delta, cur)}<small>{" "}{tx("in changed lines")}</small></span>}
        <span className="cu-spacer" />
        <button type="button" className="ot-btn ot-btn-sm" onClick={caughtUp} disabled={busy}>{busy ? tx("Saving…") : tx("Mark caught up")}</button>
        <button type="button" className="ot-icon-btn cu-x" aria-label={tx("Hide until something new happens")} title={tx("Hide until something new happens")} onClick={dismiss}>
          <Icon name="close" size={14} /></button>
      </div>
      {data.headline && <p className="cu-headline">{data.headline}</p>}
      {!open && <ul className="cu-rows">{rows.map((r, i) => <Row key={`${r.section}-${i}`} section={r.section} item={r.item} cur={cur} team={team} />)}</ul>}
      {open && <div className="cu-sections">{all.map((s) => s.id === "quantities" ? (
        // by trade, as the work packages name them: each trade's dollar effect, then its biggest changes
        <div key={s.id} className="cu-sec">
          <h3 className="cu-sec-h">{tx("Quantities by trade")}</h3>
          {tradeGroups(q, 3).map((g) => <div key={g.trade} className="cu-trade" data-trade={g.trade}>
            <p className="cu-trade-h"><span>{g.trade}</span><span className="cu-amt">{signedMoney(g.cost_delta, cur)}</span>
              <span className="cu-faint">{g.total === 1 ? "1 line" : `${g.total} lines`}</span></p>
            <ul className="cu-rows">{g.lines.map((item, i) => <Row key={i} section="quantities" item={item} cur={cur} team={team} />)}</ul>
            {g.more > 0 && <Link className="cu-more" to={`/projects/${projectId}#estimate`}>{g.more} {" "}<Tx k={"more in <0/> — open the estimate"} c={[g.trade]} /></Link>}
          </div>)}
        </div>) : (
        <div key={s.id} className="cu-sec">
          <h3 className="cu-sec-h">{s.title}{s.note ? <span className="cu-sec-note">{s.note}</span> : null}</h3>
          <ul className="cu-rows">{s.items.map((item, i) => <Row key={i} section={s.id} item={item} cur={cur} team={team} projectId={projectId} />)}</ul>
          {s.more > 0 && <Link className="cu-more" to={`/projects/${projectId}#overview/activity`}>{s.more}{" "}{tx("more — see Activity")}</Link>}
        </div>))}
        {q.includes_yours && <p className="cu-foot">{tx("Lines you changed too are listed with the others who changed them.")}</p>}
        {data.truncated && <p className="cu-foot">{tx("A long absence: this reads the newest 20,000 changes.")}</p>}
      </div>}
      {totalRows > rows.length && <button type="button" className="cu-toggle" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        {open ? tx("Show less") : tx("Show everything ({{totalRows}})", { totalRows })}<span className="cu-chev" data-open={open ? "" : undefined}><Icon name="chevronDown" size={14} /></span></button>}
    </section>
  );
}

export function Row({ section, item, cur, team, projectId = "" }) {
  // the assistant's estimate changes are reviewed on this Overview, in the Keep / Dismiss card under the catch-up (the
  // same card as the chat reply); the old link went to the Estimate tab, which has no review panel any more (owner,
  // 2026-10-31). A hash link would switch tabs, so this scrolls to the card.
  if (section === "review" && item.kind === "estimate") return <li><button type="button" className="cu-row ot-link" onClick={() =>
    document.getElementById("estimate-changes")?.scrollIntoView({ behavior: scrollBehavior(), block: "center" })}><span className="cu-what">{item.title}</span></button></li>;
  if (section === "quantities") {
    return <li><Link className="cu-row" to={item.href}>
      <span className="cu-what">{item.finish_tag && String(item.finish_tag).split(/\s+/)[0] !== item.item && <span className="cu-tag">{String(item.finish_tag).split(/\s+/)[0]}</span>}<span className="cu-name">{item.item}{item.detail ? <span className="cu-detail"> · {item.detail}</span> : null}</span></span>
      <span className="cu-qty">{qtyChange(item)}</span>
      <span className="cu-amt">{item.cost_delta == null ? <span className="cu-faint">{tx("not priced")}</span> : signedMoney(item.cost_delta, cur)}</span>
      <span className="cu-by">{byline(item.by)}</span>
    </Link></li>;
  }
  if (section === "questions") {
    return <li><Link className="cu-row" to={item.href}>
      <span className="cu-what"><span className="cu-pill" data-tone={item.state}>{item.state === "answered" ? tx("Answered") : tx("New")}</span><span className="cu-name">{item.title}</span></span>
      <span className="cu-qty cu-wide">{item.answer ? `→ ${item.answer}` : ""}</span>
      <span className="cu-by">{item.by}</span>
    </Link></li>;
  }
  if (section === "people") {
    return <li><Link className="cu-row" to={item.href}>
      <span className="cu-what"><span className="cu-dot" style={{ background: item.actor_kind === "agent" ? "var(--ink-muted)" : identityColor(item.user_id, team) }} aria-hidden="true" /><span className="cu-name">{item.name}</span></span>
      <span className="cu-qty cu-wide cu-wrap">{item.summary}</span>
      <span className="cu-by"><span className="cu-go">{tx("Open")}<Icon name="chevronRight" size={13} /></span></span>
    </Link></li>;
  }
  if (section === "addenda") {
    return <li><Link className="cu-row" to={item.href}>
      <span className="cu-what"><span className="cu-pill">{tx("Addendum")}</span><span className="cu-name">{item.label}</span></span>
      <span className="cu-qty cu-wide">{item.sheets_total ? `revised ${item.sheets.join(", ")}${item.sheets_total > item.sheets.length ? ` +${item.sheets_total - item.sheets.length}` : ""}` : tx("no sheet revised")}</span>
      <span className="cu-by">{item.by}</span>
    </Link></li>;
  }
  // for_you, review
  return <li><Link className="cu-row cu-row-2" to={item.href || "#"}>
    <span className="cu-what"><span className="cu-pill" data-tone={section}>{section === "review" ? tx("Review") : item.kind === "mention" ? tx("Mention") : item.kind === "conflict" ? tx("Your number") : item.kind === "assignment" ? tx("Assigned") : tx("For you")}</span>
      <span className="cu-name">{item.title}{item.count > 1 ? ` (${item.count})` : ""}</span></span>
    <span className="cu-by"><span className="cu-go">{tx("Open")}<Icon name="chevronRight" size={13} /></span></span>
  </Link></li>;
}
