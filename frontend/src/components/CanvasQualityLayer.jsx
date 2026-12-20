// Quantity QA on the drawing (mounted once by TakeoffCanvas, beside the presence cursors):
//  · the double-count guard's warning at the moment of drawing — the overlap highlighted on the sheet and one card:
//    "Overlaps 312 SF of Dana's CPT-1 on A-201 — Keep both · Trim mine · It's intentional". The check runs after the
//    shape is already down (backend overlap_api /check, a read), so it never blocks or slows drawing;
//  · review mode: a bounded panel of the project's possible double counts and QA flags, each with Show (the canvas's
//    own focus walk opens the sheet and frames the spot) and its next step; opened from a chip or ?quantity_review=;
//  · QA pins on flagged shapes, and the flag form the selection menu opens.
import { createPortal } from "react-dom";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useMemo, useRef, useState } from "react";
import { api, errorMessage } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { toast } from "../lib/toast.js";
import {
  CHECKED_ROLES, checkShape, focusFor, overlapReason, overlapRow, overlapSentence, overlapSummary, qaPins, qaSort, qtyText, toScreen, warnCardPlacement, warningFor,
} from "../lib/quantityQa.js";
import { FlagForm, QaRow } from "./QualityQueue.jsx";
import "../styles/quantityQa.css";
import { tx, formatCurrency } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const stop = { onPointerDown: (e) => e.stopPropagation(), onDoubleClick: (e) => e.stopPropagation(), onContextMenu: (e) => e.stopPropagation(), onWheel: (e) => e.stopPropagation() };
const COND_FIELDS = ["id", "finish_tag", "trade", "work_package_id", "flooring_type", "assembly_id", "color", "fill", "name"];
const money = (v) => formatCurrency(Math.round(v), "USD", { maximumFractionDigits: 0 });

function Highlight({ pair, panels, tf }) {
  const r = pair?.region;
  const panel = r && panels.find((p) => p.key === r.sheet_id);
  if (!panel?.img?.w) return null;
  const pts = (ring) => ring.map((p) => toScreen(p, panel, tf).map((v) => v.toFixed(1)).join(",")).join(" ");
  return (
    <svg className="qq-hl" aria-hidden="true">
      {(r.polygons || []).map((ring, i) => <polygon key={`p${i}`} className="qq-hl-region" points={pts(ring)} />)}
      {(r.lines || []).map((line, i) => <polyline key={`l${i}`} className="qq-hl-line" points={pts(line)} />)}
      {(r.points || []).map((p, i) => { const [x, y] = toScreen(p, panel, tf); return <circle key={`c${i}`} className="qq-hl-point" cx={x} cy={y} r={12} />; })}
    </svg>
  );
}

/** Where the card goes: beside the highlighted region, inside the drawing area. */
function cardSpot(pair, panels, tf, box) {
  const W = box?.w || 900, H = box?.h || 600, cw = Math.min(372, W - 24), ch = 190;
  const r = pair?.region, panel = r && panels.find((p) => p.key === r.sheet_id);
  if (!panel?.img?.w || !r.box) return { left: Math.max(12, (W - cw) / 2), top: 64 };
  const [x0, y0] = toScreen([r.box[0], r.box[1]], panel, tf), [x1, y1] = toScreen([r.box[2], r.box[3]], panel, tf);
  let left = x1 + 16 + cw < W - 12 ? x1 + 16 : x0 - 16 - cw > 12 ? x0 - 16 - cw : Math.min(Math.max(12, x0), W - cw - 12);
  let top = left === x1 + 16 || left === x0 - 16 - cw ? y0 : y1 + 12;
  if (top + ch > H - 60) top = Math.max(64, Math.min(y0 - ch - 12, H - ch - 60));
  top = Math.max(64, top);
  left = Math.max(12, Math.min(left, W - cw - 12));
  return { left, top };
}

const CanvasQualityLayer = forwardRef(function CanvasQualityLayer({ projectId, panels, transform: tf, shapes, conditions, me, collab, canEdit, onTrim, onReviewChange }, ref) {
  const rootRef = useRef(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [warn, setWarn] = useState(null);           // { pair, mine }
  const [noting, setNoting] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState(() => { try { return new URLSearchParams(window.location.search).get("quantity_review") || null; } catch { return null; } });
  const landedRef = useRef(!review);
  useEffect(() => { onReviewChange?.(!!review); }, [review, onReviewChange]);   // the canvas keeps its cards off the open panel
  const [dc, setDc] = useState(null);
  const [qa, setQa] = useState(null);
  const [selected, setSelected] = useState(null);    // the pair shown from the panel
  const [noteFor, setNoteFor] = useState(null);      // pair key being marked intentional from the panel
  const [flag, setFlag] = useState(null);            // the shape being flagged
  const [focusQa, setFocusQa] = useState(null);
  const shapesRef = useRef(shapes); shapesRef.current = shapes;
  const condRef = useRef(conditions); condRef.current = conditions;
  const pending = useRef(new Set()), timer = useRef(0), ticket = useRef(0);

  useEffect(() => {
    const el = rootRef.current;
    if (!el) return undefined;
    const measure = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  const loadList = useCallback(() => api.overlaps(projectId).then(setDc).catch(() => {}), [projectId]);
  const loadQa = useCallback(() => (collab ? api.qaList(projectId).then(setQa).catch(() => {}) : Promise.resolve()), [projectId, collab]);
  useEffect(() => { loadList(); loadQa(); }, [loadList, loadQa]);
  useEffect(() => {
    if (!collab) return undefined;
    const t = setInterval(() => { if (document.visibilityState === "visible") loadQa(); }, 15000);
    return () => clearInterval(t);
  }, [collab, loadQa]);
  // the list follows the takeoff (a teammate's shape, an undo, a trim), a few seconds behind, never per keystroke
  const sig = useMemo(() => `${shapes.length}|${shapes.at(-1)?.id || ""}`, [shapes]);
  useEffect(() => { const t = setTimeout(loadList, 4000); return () => clearTimeout(t); }, [sig, loadList]);
  // a warned shape that was undone or deleted takes its warning with it
  useEffect(() => { if (warn && !shapes.some((s) => s.id === warn.mine)) setWarn(null); }, [shapes, warn]);

  const run = useCallback(async () => {
    const ids = [...pending.current];
    pending.current.clear();
    const byId = new Map(shapesRef.current.map((s) => [s.id, s]));
    const send = ids.map((id) => checkShape(byId.get(id))).filter((s) => s && CHECKED_ROLES.has(s.measure_role)).slice(0, 50);
    if (!send.length) return;
    const used = new Set(send.map((s) => s.condition_id));
    const conds = (condRef.current || []).filter((c) => used.has(c.id)).slice(0, 20)
      .map((c) => Object.fromEntries(COND_FIELDS.filter((k) => c[k] != null).map((k) => [k, c[k]])));
    const t = ++ticket.current;
    try {
      const r = await api.checkOverlaps(projectId, { shapes: send, conditions: conds });
      if (t !== ticket.current) return;
      const pair = warningFor(r.overlaps, ids);
      setNoting(false); setNote("");
      setWarn(pair ? { pair, mine: pair.newer.shape_id, more: r.overlaps.filter((p) => p.status === "open").length - 1 } : null);
      if (pair) loadList();
    } catch { /* the guard never gets in the way of drawing */ }
  }, [projectId, loadList]);

  useImperativeHandle(ref, () => ({
    drawn(ids) {
      for (const id of ids || []) pending.current.add(id);
      clearTimeout(timer.current);
      timer.current = setTimeout(run, 250);
    },
    flag(shape) { if (collab && shape) { setFlag(shape); if (!qa) loadQa(); } },
    canFlag: () => !!collab && (qa ? !!qa.can_flag : true),
  }), [run, collab, qa, loadQa]);
  useEffect(() => () => clearTimeout(timer.current), []);

  const markIntentional = async (pair, text, tries = 0) => {
    setBusy(true);
    try {
      await api.reviewOverlap(projectId, pair.key, { status: "intentional", note: text.trim() });
      toast(tx("Marked intentional: {{tag}} on {{sheet_label}}. It no longer holds the bid.", { tag: pair.newer.tag, sheet_label: pair.newer.sheet_label }), { tone: "positive", key: `ovl-${pair.key}` });
      if (warn?.pair.key === pair.key) setWarn(null);
      setNoteFor(null); setNote(""); setNoting(false);
      loadList();
    } catch (e) {
      // the shape just drawn may still be on its way to the server: give the autosave a moment
      if (e?.status === 409 && tries < 3) { setTimeout(() => markIntentional(pair, text, tries + 1), 1500); return; }
      toast.error(errorMessage(e?.detail ?? e?.message, tx("That wasn't saved.")));
    } finally { setBusy(false); }
  };
  const reopen = async (pair) => {
    try { await api.reviewOverlap(projectId, pair.key, { status: "open", note: "" }); loadList(); }
    catch (e) { toast.error(errorMessage(e?.detail ?? e?.message, tx("That wasn't saved."))); }
  };
  const trim = (pair, mineId) => {
    const r = onTrim?.(pair, mineId);
    if (!r) return;
    if (r.ok) {
      toast(r.message, { tone: "positive", key: `trim-${pair.key}` });
      if (warn?.pair.key === pair.key) setWarn(null);
      setTimeout(() => { pending.current.add(mineId); run(); loadList(); }, 400);
    } else toast.warn(r.message, { key: `trim-${pair.key}` });
  };
  const show = (pair, list) => {
    setSelected(pair);
    const i = Math.max(0, list.findIndex((p) => p.key === pair.key));
    const focus = focusFor(list, i, tx("Possible double counts"));
    if (focus) window.dispatchEvent(new CustomEvent("otp:open-evidence", { detail: { projectId, focus } }));
  };
  const showQa = (item) => {
    const t = item.target || {};
    if (!t.box || !t.sheet_id) return;
    setFocusQa(item.id);
    const focus = { q: `qa:${item.id}`, n: 1, title: tx("QA flag · {{label}}", { label: t.label }), i: 0, kind: "Review",
      spots: [{ sheet_id: t.sheet_id, label: t.sheet_label || "", title: `${t.label} · ${item.note}`, box: t.box, hl: [t.box] }] };
    window.dispatchEvent(new CustomEvent("otp:open-evidence", { detail: { projectId, focus } }));
  };

  const pairs = dc?.overlaps || [];
  // the sheets on screen first: review mode reads the drawing in front of you before the rest of the set
  const here = new Set(panels.map((p) => p.key));
  const open = pairs.filter((p) => p.status === "open")
    .sort((a, b) => (here.has(b.region?.sheet_id) ? 1 : 0) - (here.has(a.region?.sheet_id) ? 1 : 0));
  const kept = pairs.filter((p) => p.status === "intentional");
  const items = useMemo(() => qaSort(qa?.items || [], qa?.me), [qa]);
  const liveQa = items.filter((i) => i.status === "open" || i.status === "resolved");
  const pins = qaPins(liveQa, panels);
  const nOpen = dc?.summary?.open || 0;
  // landing from the readiness check or the Overview: open the list and show the first pair
  useEffect(() => {
    if (landedRef.current || !dc || review !== "overlaps") return;
    landedRef.current = true;
    if (open.length) show(open[0], open);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dc, review]);
  const closeReview = () => {
    setReview(null); setSelected(null);
    try { const u = new URL(window.location.href); u.searchParams.delete("quantity_review"); window.history.replaceState(window.history.state, "", u); } catch { /* a convenience */ }
  };
  const mineShape = warn && shapes.find((s) => s.id === warn.mine);
  // docked bottom-right with the scale cards (the canvas's float zone), never over the sheet by the overlap
  const dockEl = warn ? rootRef.current?.parentElement?.querySelector(".cv-float-zone") || document.querySelector(".cv-float-zone") : null;
  const place = warnCardPlacement(!!dockEl);

  return (
    <div ref={rootRef} className="qq-layer" data-quantity-qa="" data-scale={tf?.scale?.toFixed?.(4)}>
      {(warn || selected) && <Highlight pair={warn?.pair || selected} panels={panels} tf={tf} />}
      {pins.map((item) => {
        const panel = panels.find((p) => p.key === item.target.sheet_id);
        if (!panel?.img?.w) return null;
        const [x, y] = toScreen(item.target.at, panel, tf);
        if (x < 0 || y < 0 || x > size.w || y > size.h) return null;
        const first = String(item.assignee_name || "").split(/\s+/)[0];
        return (
          <button key={item.id} type="button" className="qq-pin" style={{ left: x, top: y }} data-sev={item.severity} data-state={item.status} {...stop}
            aria-label={tx("QA flag on {{label}}: {{note}}", { label: item.target.label, note: item.note })} title={`${item.target.label}: “${item.note}”`}
            onClick={() => { setReview("qa"); setFocusQa(item.id); }}>
            <Icon name={item.status === "resolved" ? "check" : "flag"} size={14} />{item.status === "resolved" ? tx("To approve") : first || "QA"}
          </button>
        );
      })}

      {warn && ((card) => (place.dock ? createPortal(card, dockEl) : card))(
        <div className={`qq-card${place.dock ? " is-docked" : ""}`} data-qq-warn="" role="alertdialog" aria-live="polite" aria-labelledby="qq-warn-t" style={place.style || undefined} {...stop}
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setWarn(null); } }}>
          <div className="qq-card-head">
            <Icon name="warning" size={18} />
            <div className="qq-card-title" id="qq-warn-t">{overlapSentence(warn.pair, me)}</div>
            <button type="button" className="qq-x" aria-label={tx("Close — keep both for now")} onClick={() => setWarn(null)}><Icon name="close" size={14} /></button>
          </div>
          <p className="qq-card-sub">
            {overlapReason(warn.pair)}{warn.pair.usd ? <> · <Tx k={"<0>about <1/></0> at cost counted twice"} c={[<b />, money(warn.pair.usd)]} /></> : null}
            {warn.pair.scale_mismatch ? <> {" "}<Tx k={"· The two sheets are calibrated differently: <0/> here, <1/> on theirs."} c={[<b>{qtyText(warn.pair.quantities?.[warn.mine], warn.pair.unit)}</b>, <b>{qtyText(warn.pair.quantities?.[warn.pair.older.shape_id], warn.pair.unit)}</b>]} /></> : null}
            {warn.more > 0 ? " " + tx("· {{more}} more overlap{{v1}}", { more: warn.more, v1: warn.more === 1 ? "" : "s" }) : ""}
          </p>
          {noting ? (
            <div className="qq-card-note">
              <label htmlFor="qq-why">{tx("Why both stay")}</label>
              <input id="qq-why" className="qq-input" autoFocus value={note} maxLength={500} placeholder={tx("A second layer, an alternate, a deliberate repeat…")}
                onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && note.trim().length >= 3) markIntentional(warn.pair, note); }} />
              <div className="qq-card-actions" style={{ margin: 0 }}>
                <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || note.trim().length < 3} onClick={() => markIntentional(warn.pair, note)}>{tx("Mark intentional")}</button>
                <button type="button" className="ot-btn ot-btn-sm" onClick={() => setNoting(false)}>{tx("Back")}</button>
              </div>
            </div>
          ) : (
            <div className="qq-card-actions">
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setWarn(null); toast(tx("Both kept. It stays on Possible double counts until it's trimmed or marked intentional."), { key: "ovl-keep" }); }}>{tx("Keep both")}</button>
              {canEdit && mineShape && <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => trim(warn.pair, warn.mine)}>
                {warn.pair.kind === "count" ? tx("Remove mine") : tx("Trim mine")}</button>}
              {canEdit && <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setNoting(true); setNote(""); }}>{tx("It's intentional")}</button>}
            </div>
          )}
        </div>
      )}

      {flag && (
        <div className="qq-card" style={{ left: Math.max(12, (size.w - 372) / 2), top: 64, borderLeftColor: "var(--cobalt)" }} role="dialog" aria-labelledby="qq-flag-t" {...stop}
          onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setFlag(null); } }}>
          <div className="qq-card-head">
            <Icon name="flag" size={18} />
            <div className="qq-card-title" id="qq-flag-t"><Tx k={"Flag <0/> for review"} c={[(conditions.find((c) => c.id === flag.condition_id)?.finish_tag) || tx("this measurement")]} /></div>
            <button type="button" className="qq-x" aria-label={tx("Cancel")} onClick={() => setFlag(null)}><Icon name="close" size={14} /></button>
          </div>
          {qa ? <FlagForm projectId={projectId} target={{ kind: "shape", id: flag.id }} team={qa.team || []} me={qa.me}
            onDone={() => { setFlag(null); loadQa(); }} onCancel={() => setFlag(null)} />
            : <p className="qq-card-sub" style={{ marginLeft: 0 }}>{tx("Loading the team…")}</p>}
        </div>
      )}

      {(nOpen > 0 || liveQa.length > 0 || review) && (
        <div className="qq-chips" {...stop}>
          {(nOpen > 0 || review === "overlaps") && <button type="button" className="qq-chip" aria-pressed={review === "overlaps"} onClick={() => (review === "overlaps" ? closeReview() : setReview("overlaps"))}
            title={tx("Two takeoffs of the same work cover the same ground (overlapping areas, runs along one line, counts at one spot), so it may be in the estimate twice. Show each one, then remove or trim the newer, or mark it intentional.")}>
            <Icon name="warning" size={15} /><span className="qq-chip-n">{nOpen}</span>{" "}{tx("possible double count")}{nOpen === 1 ? "" : "s"}</button>}
          {collab && (liveQa.length > 0 || review === "qa") && <button type="button" className="qq-chip" data-tone="qa" aria-pressed={review === "qa"} onClick={() => (review === "qa" ? closeReview() : setReview("qa"))}>
            <Icon name="flag" size={15} /><span className="qq-chip-n">{liveQa.length}</span>{" "}{tx("QA flag")}{liveQa.length === 1 ? "" : "s"}</button>}
        </div>
      )}

      {review && (
        <section className="qq-panel" aria-label={tx("Quantity review")} {...stop}>
          <div className="qq-panel-head" role="tablist">
            <button type="button" role="tab" className="qq-tab" aria-selected={review === "overlaps"} onClick={() => setReview("overlaps")}>{tx("Double counts")}<span className="qq-tab-n">{nOpen}</span></button>
            {collab && <button type="button" role="tab" className="qq-tab" aria-selected={review === "qa"} onClick={() => setReview("qa")}>{tx("QA flags")}<span className="qq-tab-n">{liveQa.length}</span></button>}
            <button type="button" className="qq-x" aria-label={tx("Close the review")} onClick={closeReview}><Icon name="close" size={14} /></button>
          </div>
          {review === "overlaps" && <>
            <div className="qq-panel-sum">{nOpen ? overlapSummary(dc.summary, money) : dc ? tx("No possible double counts. Every measurement covers its own ground.") : tx("Checking the takeoff…")}</div>
            {nOpen > 0 && <p className="qq-panel-why" data-testid="double-count-why">{tx("Two takeoffs of the same work cover the same ground (overlapping areas, runs along one line, counts at one spot), so it may be in the estimate twice. Show each one, then remove or trim the newer, or mark it intentional.")}</p>}
            <ul className="qq-list">
              {open.map((p) => {
                const row = overlapRow(p, me);
                const newerHere = shapes.some((s) => s.id === p.newer.shape_id) && panels.some((pp) => pp.key === p.newer.sheet_id && pp.img?.w);
                return (
                  <li key={p.key} className="qq-row" data-focus={selected?.key === p.key || undefined}>
                    <div className="qq-row-top"><span className="qq-swatch" style={{ background: p.newer.color || "var(--ink-faint)" }} />
                      <span className="qq-row-title">{row.title}</span><span className="qq-qty">{row.qty}</span></div>
                    <div className="qq-row-meta">{[row.sheet, row.people, overlapReason(p)].filter(Boolean).join(" · ")}{p.usd ? " " + tx("· about {{money}}", { money: money(p.usd) }) : ""}{p.reopened ? " " + tx("· grew since it was marked intentional") : ""}</div>
                    {noteFor === p.key ? (
                      <div className="qq-card-note" style={{ margin: "8px 0 0" }}>
                        <label htmlFor={`qq-why-${p.key}`}>{tx("Why both stay")}</label>
                        <input id={`qq-why-${p.key}`} className="qq-input" autoFocus value={note} maxLength={500} onChange={(e) => setNote(e.target.value)}
                          onKeyDown={(e) => { if (e.key === "Enter" && note.trim().length >= 3) markIntentional(p, note); if (e.key === "Escape") setNoteFor(null); }} />
                        <div className="qq-row-actions" style={{ marginTop: 0 }}>
                          <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || note.trim().length < 3} onClick={() => markIntentional(p, note)}>{tx("Mark intentional")}</button>
                          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setNoteFor(null)}>{tx("Cancel")}</button>
                        </div>
                      </div>
                    ) : (
                      <div className="qq-row-actions">
                        <button type="button" className="ot-btn ot-btn-sm" onClick={() => show(p, open)}>{tx("Show")}</button>
                        {canEdit && newerHere && !p.newer.revision_check && !p.older.revision_check && <button type="button" className="ot-btn ot-btn-sm" onClick={() => trim(p, p.newer.shape_id)}>{p.kind === "count" ? tx("Remove the newer") : tx("Trim the newer")}</button>}
                        {canEdit && dc?.can_review && <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setNoteFor(p.key); setNote(""); }}>{tx("Intentional…")}</button>}
                      </div>
                    )}
                  </li>
                );
              })}
              {kept.length > 0 && <li className="qq-row"><div className="qq-row-meta">{kept.length}{" "}{tx("marked intentional")}</div>
                {kept.slice(0, 5).map((p) => <div key={p.key} className="qq-row-note">{overlapRow(p, me).title}{" "}{tx("on")}{" "}{overlapRow(p, me).sheet} — “{p.review?.note}” {p.review?.by_name ? `(${p.review.by_name})` : ""}
                  {canEdit && <> <button type="button" className="ot-link" onClick={() => reopen(p)}>{tx("Reopen")}</button></>}</div>)}
              </li>}
            </ul>
          </>}
          {review === "qa" && collab && <>
            <div className="qq-panel-sum">{liveQa.length ? tx("{{length}} open · right-click a measurement to flag another", { length: liveQa.length }) : tx("No open flags. Right-click a measurement to flag it for a teammate.")}</div>
            <ul className="qq-list">
              {liveQa.map((i) => <QaRow key={i.id} item={i} projectId={projectId} focused={i.id === focusQa} onShow={showQa} onChanged={() => loadQa()} />)}
            </ul>
          </>}
        </section>
      )}
    </div>
  );
});

export default CanvasQualityLayer;
