import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { formatMoney } from "../lib/displayFormat.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { proposalGroups, reviewProposal } from "../lib/proposalSync.js";
import { REVIEW, plural } from "../lib/vocabulary.js";
import Notice from "./Notice.jsx";
import "../styles/estimateGrid.css";
import { tx, appLocale } from "../i18n/index.js";

const norm = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");
const show = (v) => (v == null || v === "" ? "none" : typeof v === "number" ? v.toLocaleString(appLocale(), { maximumFractionDigits: 4 })
  : typeof v === "object" ? (Array.isArray(v) ? `${v.length} item${v.length === 1 ? "" : "s"}` : "details") : String(v));
const FIELD = { rate: "rate", price: "price", value: "value", qty: "quantity", unit_cost: "unit cost", waste_pct: "waste", reviewed: "reviewed",
  excluded: "excluded", labor_margin_pct: "labor margin %", material_margin_pct: "material margin %", tax_rate_pct: "tax %", profit_pct: "profit %",
  overhead_pct: "overhead %", label: "name", description: "description" };
const fieldName = (k) => FIELD[k.split(".").pop()] || k.split(".").pop().replaceAll("_", " ");

// The dollars a suggested price change moves, when the estimate can say: a labor rate or a finish price applies to
// every priced line with that label, so the change is Σ quantity × (new − current unit price). Anything else says
// the estimate shows it once kept.
export function dollarImpact(row, priced) {
  const command = row.command || {};
  if (!priced || !["labor_override", "finish_price_override"].includes(command.kind)) return null;
  const fields = command.fields || {};
  const next = Number(fields.rate ?? fields.price ?? fields.value);
  if (!Number.isFinite(next)) return null;
  const lines = (priced.lines || []).filter((l) => norm(l.item) === norm(command.id) && l.qty != null && (command.kind === "labor_override") === (l.role === "labor"));
  if (!lines.length) return null;
  return lines.reduce((n, l) => n + l.qty * (next - (Number(l.unit_price) || 0)), 0);
}

// The assistant's suggested estimate changes (audit #67): each row as a diff — what it changes, from and to — with
// its dollar impact where the estimate can tell, kept or dismissed one row at a time or as the whole turn.
export default function EstimateProposals({ projectId, sync, priced }) {
  const [state, setState] = useState({ proposals: [], can_review: false }),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const seq = useRef(0),
    alive = useRef(false),
    location = useLocation();
  const projectRef = useRef(projectId);
  projectRef.current = projectId;
  const load = useCallback(async () => {
    const result = await api.estimateProposals(projectId);
    if (alive.current && projectRef.current === projectId && result.seq >= seq.current) {
      seq.current = result.seq;
      setState(result);
    }
  }, [projectId]);
  useEffect(() => {
    alive.current = true;
    seq.current = 0;
    const refresh = () => load().catch((err) => { if (alive.current) setError(err.message); });
    refresh();
    const off = sync?.subscribe("model_proposal", refresh), members = sync?.subscribe("member", refresh);
    let online = sync?.online;
    const status = sync?.subscribe("status", (value) => { if (value.online && !online) refresh(); online = value.online; });
    const stop = pollWhileVisible(() => { if (!sync?.online || sync.mode === "poll") refresh(); }, 5000);
    return () => { alive.current = false; off?.(); members?.(); status?.(); stop(); };
  }, [projectId, sync, load]);
  const target = new URLSearchParams(location.search).get("proposal_id");
  useEffect(() => {
    if (target) document.querySelector(`[data-estimate-proposal="${CSS.escape(target)}"]`)?.scrollIntoView({ block: "center" });
  }, [target, state]);
  async function review(group, accept, rows = group.rows) {
    setBusy(true);
    setError("");
    try {
      const whole = rows.length === group.rows.length;
      await reviewProposal(sync, projectId, rows[0].id, accept, rows.map((row) => row.id), !whole);
      await load();
    } catch (err) {
      if (alive.current) setError(err.message);
    } finally {
      if (alive.current) setBusy(false);
    }
  }
  const groups = proposalGroups(state.proposals);
  const [openList, setOpenList] = useState(false);
  const [shownN, setShownN] = useState(10);
  if (!groups.length && !error) return null;
  const currency = priced?.currency || "USD";
  // One line, not a wall (owner, 2026-10-31: "this is crazy how long this page is because of it"): the count, the
  // whole-set Keep / Dismiss, and "Review" to open the list, ten changes at a time.
  const total = groups.reduce((n, g) => n + g.rows.length, 0);
  return (
    <section className="ep-bar" aria-label={tx("Suggested estimate changes")} data-open={openList ? "" : undefined}>
      <div className="ep-bar-head">
        <span className="ep-bar-sum"><b>{plural(total, "suggested change")}</b>{" "}{tx("from the assistant — nothing changes in the estimate until you keep it")}</span>
        <span className="ep-bar-acts">
          <button type="button" className="ot-btn ot-btn-sm" aria-expanded={openList} onClick={() => setOpenList((v) => !v)}>{openList ? tx("Hide") : tx("Review")}</button>
          {state.can_review && groups.length === 1 && total > 1 && <>
            <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !sync} onClick={() => review(groups[0], true)}>{REVIEW.keepAll} {total}</button>
            <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={busy || !sync} onClick={() => review(groups[0], false)}>{REVIEW.dismissAll}</button>
          </>}
        </span>
      </div>
      {openList && <div className="ep-bar-body">
        <Notice tone="danger">{error}</Notice>
        {groups.map((group) => {
          const impacts = group.rows.map((row) => dollarImpact(row, priced));
          const known = impacts.filter((v) => v != null);
          return <article key={group.id} style={{ padding: "var(--sp-3) 0", borderTop: "1px solid var(--ink-faint)" }}>
            <strong>{tx("Assistant")}{group.rows[0].on_behalf_of ? ` for ${group.rows[0].on_behalf_of}` : ""}</strong>
            {known.length > 0 && <span className="ewg-muted"> · {known.reduce((a, b) => a + b, 0) >= 0 ? "+" : "−"}{formatMoney(Math.abs(known.reduce((a, b) => a + b, 0)), currency)}{" "}{tx("direct cost")}{known.length < impacts.length ? " " + tx("(priced changes only)") : ""}</span>}
            {group.rows.slice(0, shownN).map((row, i) => {
              const fields = row.command?.fields || {};
              const before = row.before_data || {};
              return <div key={row.id} className="ep-row" data-estimate-proposal={row.id}>
                <div>
                  <Link className="ot-link" to={row.href}>{row.summary || tx("Estimate change")}</Link>
                  {Object.keys(fields).length > 0 && <div style={{ fontSize: "var(--fs-s)", marginTop: 2 }}>{Object.entries(fields).slice(0, 4).map(([k, v]) =>
                    <span key={k} style={{ marginRight: "var(--sp-3)" }}>{fieldName(k)}: <del>{show(before[k])}</del> → <ins>{show(v)}</ins></span>)}</div>}
                </div>
                <span className="num" style={{ fontFamily: "var(--f-mono)" }}>{impacts[i] == null ? <span className="ewg-muted" title={tx("The estimate shows this change's effect once it is kept")}>—</span>
                  : <span className={impacts[i] > 0 ? "ev-up" : impacts[i] < 0 ? "ev-down" : ""}>{impacts[i] >= 0 ? "+" : "−"}{formatMoney(Math.abs(impacts[i]), currency)}</span>}</span>
                {state.can_review && <span style={{ display: "flex", gap: "var(--sp-1)" }}>
                  <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !sync} onClick={() => review(group, true, [row])}>{REVIEW.keep}</button>
                  <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={busy || !sync} onClick={() => review(group, false, [row])}>{REVIEW.dismiss}</button>
                </span>}
              </div>;
            })}
            {state.can_review && group.rows.length > 1 && <div style={{ display: "flex", gap: "var(--sp-2)", marginTop: "var(--sp-2)" }}>
              <button type="button" className="ot-btn ot-btn-primary" disabled={busy || !sync} onClick={() => review(group, true)}>{REVIEW.keepAll} {group.rows.length}</button>
              <button type="button" className="ot-btn" disabled={busy || !sync} onClick={() => review(group, false)}>{REVIEW.dismissAll}</button>
            </div>}
            {group.rows.length > shownN && <button type="button" className="ot-btn ot-btn-sm" style={{ marginTop: 8 }} onClick={() => setShownN((n) => n + 10)}>{tx("Show 10 more of")}{" "}{group.rows.length - shownN}</button>}
          </article>;
        })}
      </div>}
    </section>
  );
}
