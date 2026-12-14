// AddendumSchedules — the schedule rows an addendum added, removed or changed, and the quantity that follows (revisions
// plan 3.4). Free: the door schedule (the open-source Doors Suite reader) and the room-finish schedule (the open-source
// sheet graph); "104 FLOOR VCT-1 → LVT-1" names the VCT-1 takeoff in room 104 and re-tags it to LVT-1 in one click, then
// brings both conditions into the estimate so the money view follows. Every other trade's schedule is named here and
// read only with the Plan Indexer (402 → the paid card; never a smaller answer passed off as the whole one).
// Server: backend/schedule_changes.py. Words: lib/scheduleChanges.js.
import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { conditionFingerprint, dirtyConditionIds } from "../lib/dirty.js";
import { changeText, doorFollowText, finishFollowText, otherText } from "../lib/scheduleChanges.js";
import { tx } from "../i18n/index.js";

export default function AddendumSchedules({ projectId, record, labelOf = (k) => k, readOnly = false, onChanged }) {
  const pairs = (record?.pages || []).filter((p) => p.status === "linked" && p.revises).length;
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const [locked, setLocked] = useState(null);
  const sig = (record?.pages || []).map((p) => `${p.sheet_id}>${p.status === "linked" ? p.revises : ""}`).join("|");
  const load = () => {
    if (!pairs) { setData(null); return Promise.resolve(); }
    setErr("");
    return api.addendumScheduleChanges(projectId, record.id).then(setData).catch((e) => setErr(e.message || String(e)));
  };
  useEffect(() => { load(); }, [projectId, record?.id, sig]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!pairs) return null;

  const retag = async (ch) => {
    const f = ch.follow;
    setBusy(`retag:${ch.key}:${ch.column}`); setErr(""); setNote("");
    try {
      const r = await api.retagScheduleChange(projectId, record.id, { shape_ids: f.shape_ids, from_tag: ch.before, to_tag: ch.after, room: ch.key });
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));   // an open canvas folds it in
      let sent = false;
      try {   // both conditions into the estimate, so "Change since" shows the move (the project page's Bring in does the same)
        const ann = await api.getAnnotations(projectId);
        const conds = ann?.conditions || [], shapes = ann?.shapes || [];
        const dirty = dirtyConditionIds(conds, shapes);
        // only the two conditions this move touched: other unsent canvas work is the estimator's to send
        const mine = new Set([r.to_condition, ...conds.filter((c) => String(c.finish_tag || "").trim().toUpperCase() === String(ch.before).trim().toUpperCase()).map((c) => c.id)]);
        const fps = {};
        for (const c of conds) if (dirty.has(c.id) && mine.has(c.id)) fps[c.id] = conditionFingerprint(c, shapes);
        if (Object.keys(fps).length) { await api.commitCanvas(projectId, fps); sent = true; }
      } catch { /* a locked bid or a failed send: the takeoff moved; the estimate takes it on the next send */ }
      setNote(sent
        ? tx("Moved {{qty}} SF in room {{room}} from {{from}} to {{to}} and brought it into the estimate.", { qty: r.area_sf.toLocaleString(), room: ch.key, from: ch.before, to: r.to_tag })
        : tx("Moved {{qty}} SF in room {{room}} from {{from}} to {{to}}. It reaches the estimate with the next send from the canvas.", { qty: r.area_sf.toLocaleString(), room: ch.key, from: ch.before, to: r.to_tag }));
      await load();
      onChanged?.();
    } catch (e) { setErr(e.message || String(e)); }
    finally { setBusy(""); }
  };
  const readOther = async () => {
    setBusy("other"); setErr(""); setLocked(null);
    try { setData(await api.addendumScheduleChangesOther(projectId, record.id)); }
    catch (e) { const pf = paidFeatureOf(e); if (pf) setLocked(pf); else setErr(e.message || String(e)); }
    finally { setBusy(""); }
  };

  const small = { fontSize: 13, color: "var(--ink-muted)" };
  const schedules = data?.schedules || [];
  const other = data?.other || [];
  return (
    <section data-schedule-changes style={{ padding: "8px 14px", borderTop: "1px solid var(--ink-faint)" }} aria-label={tx("Schedule changes")}>
      <h4 style={{ margin: "0 0 6px", fontSize: 13.5, fontWeight: 600, color: "var(--ink)" }}>{tx("Schedule changes")}</h4>
      {err && <p role="alert" style={{ margin: "0 0 6px", color: "var(--c-danger)", fontSize: 13 }}>{err}</p>}
      {note && <p role="status" data-retag-note style={{ margin: "0 0 6px", fontSize: 13, color: "var(--ink)" }}>{note}</p>}
      {data === null && !err && <p style={{ ...small, margin: 0 }}>{tx("Reading the door and room-finish schedules on its sheets…")}</p>}
      {data && !schedules.length && !other.length && <p style={{ ...small, margin: 0 }} data-no-schedule-change>{tx("No door or room-finish schedule row changed on the sheets it paired.")}</p>}
      {schedules.map((sch) => (
        <div key={`${sch.kind}-${sch.incoming}`} data-schedule={sch.kind} style={{ marginBottom: 8 }}>
          <div style={{ fontSize: 13, color: "var(--ink)", fontWeight: 600 }}>
            {sch.kind === "door" ? tx("Door schedule") : tx("Room finish schedule")}
            <span style={{ ...small, fontWeight: 400 }}>{" · "}{labelOf(sch.incoming)}{" "}{tx("against")}{" "}{labelOf(sch.base)}</span>
          </div>
          <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: 13.5 }}>
            {sch.changes.map((ch) => {
              const f = ch.follow || null;
              const id = `retag:${ch.key}:${ch.column}`;
              return (
                <li key={`${ch.type}-${ch.key}-${ch.column || ""}`} data-schedule-row={`${ch.key}${ch.column ? ` ${ch.column}` : ""}`} style={{ marginBottom: 3 }}>
                  <span style={{ fontFamily: "var(--f-mono)", fontSize: 13 }}>{changeText(sch.kind, ch)}</span>
                  {sch.kind === "room_finish" && f && <span style={small}>{" — "}{finishFollowText(ch)}</span>}
                  {f?.retag && !readOnly && <>{" "}<button type="button" className="ot-btn ot-btn-sm" data-retag disabled={!!busy}
                    onClick={() => retag(ch)} title={tx("Move this takeoff to the new finish's condition (one is made from the old one when there is none) and bring both into the estimate")}>
                    {busy === id ? tx("Re-tagging…") : tx("Re-tag to {{to}}", { to: ch.after })}</button></>}
                </li>
              );
            })}
          </ul>
          {sch.kind === "door" && sch.follow && <p style={{ ...small, margin: "4px 0 0" }} data-door-follow>{doorFollowText(sch.follow)}</p>}
        </div>
      ))}
      {other.length > 0 && (
        <div data-schedule-other style={{ marginTop: 6 }}>
          {other.map((o) => (
            <div key={`${o.incoming}-${o.title}`} style={{ fontSize: 13, marginBottom: 4 }}>
              <span style={{ color: "var(--ink)" }}>{otherText(o)}</span><span style={small}>{" · "}{labelOf(o.incoming)}</span>
              {o.changes && <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>{o.changes.map((ch, i) => <li key={i} style={{ fontFamily: "var(--f-mono)", fontSize: 13 }}>{changeText("other", ch)}</li>)}</ul>}
            </div>
          ))}
          {data?.other_locked && <p style={{ ...small, margin: "2px 0 6px" }}>
            {tx("Other trades' schedules are read by the Plan Indexer; the free readers read door and room-finish schedules.")}{" "}
            <button type="button" className="ot-btn ot-btn-sm" data-read-other disabled={!!busy} onClick={readOther}>{busy === "other" ? tx("Reading…") : tx("Show their rows")}</button></p>}
          {locked && <PaidFeatureLocked feature="plan_indexer" detail={locked} compact onClose={() => setLocked(null)} />}
        </div>
      )}
    </section>
  );
}
