// RevisionsPanel — save the takeoff as a named revision, then compare any two
// (or a revision against the live takeoff) as quantity deltas: per condition,
// per sheet, and on the supporting-materials buy list. Addendum lands → save
// "Addendum 2", retrace what moved, and the compare reads out exactly which
// finishes and sheets changed and by how much. Restore is guarded: restoring
// auto-banks the live takeoff first, so it is never destructive.
//
// Revisions live server-side (workspace/projects/{id}/takeoff_canvas/revisions/)
// so the whole team sees the same history; the diff itself runs client-side
// with the same totals math as the Takeoffs panel (lib/revisions.js).
import React, { useEffect, useMemo, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { api } from "../api.js";
import { diffTakeoffs, diffToCsv, revSheetLabel, logicalSheetResolver } from "../lib/revisions.js";
import { downloadText } from "../lib/totals.js";
import { areaVal, areaUnit, lenVal, lenUnit } from "../lib/units.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { bankedName } from "../lib/builtinNames.js";

const num = (v, d = 1) => (Number(v) || 0).toLocaleString(appLocale(), { maximumFractionDigits: d });
const STATUS_COLOR = { added: "var(--c-positive)", removed: "var(--c-danger)", changed: "var(--c-warning)", unchanged: "var(--ink-muted)" };

export default function RevisionsPanel({ actionBusy, projectId, projectName = "", current, units = "imperial", onRestore, onClose, pageRevisions = {} }) {
  const [revs, setRevs] = useState(null);          // null = loading
  const [saveName, setSaveName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [baseId, setBaseId] = useState("");        // revision id
  const [compareId, setCompareId] = useState("current");
  const [payloads, setPayloads] = useState({});    // id -> revision payload
  const [confirmId, setConfirmId] = useState("");  // two-step delete/restore: "del:<id>" | "restore:<id>"
  const [showUnchanged, setShowUnchanged] = useState(false);

  const refresh = () => api.listRevisions(projectId).then((r) => setRevs(r.revisions || [])).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { refresh(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  // default the baseline to the newest revision once the list is in
  useEffect(() => { if (revs?.length && !baseId) setBaseId(revs[0].id); }, [revs]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the two-step confirm decays back to the safe state on its own
  useEffect(() => {
    if (!confirmId) return;
    const t = setTimeout(() => setConfirmId(""), 4000);
    return () => clearTimeout(t);
  }, [confirmId]);

  // load the selected revisions' payloads (cached by id for the panel's life)
  useEffect(() => {
    for (const id of [baseId, compareId]) {
      if (!id || id === "current" || payloads[id]) continue;
      api.loadRevision(projectId, id).then((rec) => setPayloads((p) => ({ ...p, [id]: rec.payload || {} }))).catch((e) => setErr(String(e.message || e)));
    }
  }, [baseId, compareId]);   // eslint-disable-line react-hooks/exhaustive-deps

  const sideA = baseId && baseId !== "current" ? payloads[baseId] : baseId === "current" ? current : null;
  const sideB = compareId === "current" ? current : payloads[compareId];
  // revisions P0: per-sheet rows key on the LOGICAL sheet (addendum page → the
  // chain root it re-issues), so a redrawn A601 reads as A601 changed
  const logicalOf = useMemo(() => logicalSheetResolver(pageRevisions), [pageRevisions]);
  const diff = useMemo(() => (sideA && sideB ? diffTakeoffs(sideA, sideB, { logicalOf }) : null), [sideA, sideB, logicalOf]);
  const sheetName = (sid) => {
    const n = pageRevisions[sid];
    const tip = n?.superseded_by ? ` → ${revSheetLabel(n.superseded_by)}` : "";
    return n?.sheet_no ? `${n.sheet_no} · ${revSheetLabel(sid)}${tip}` : revSheetLabel(sid);
  };
  const AUTO_TAG = { before_addendum: tx("auto · before addendum"), as_submitted: tx("auto · as submitted") };

  const nameOf = (id) => (id === "current" ? tx("Current takeoff") : bankedName(revs?.find((r) => r.id === id)?.name) || tx("Revision"));
  const defaultName = () => tx("Rev {{v1}} — {{localeDateString}}", { v1: (revs?.length || 0) + 1, localeDateString: new Date().toLocaleDateString(appLocale()) });

  const save = async (name) => {
    setBusy(true); setErr("");
    try { await api.saveRevision(projectId, (name || "").trim() || defaultName(), current); setSaveName(""); await refresh(); }
    catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };
  const del = async (id) => {
    setBusy(true); setErr("");
    try {
      await api.deleteRevision(projectId, id);
      if (baseId === id) setBaseId("");
      if (compareId === id) setCompareId("current");
      await refresh();
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false); setConfirmId("");
  };
  const restore = async (id) => {
    setBusy(true); setErr("");
    try {
      // bank the live takeoff first — restore must never be a one-way door
      await api.saveRevision(projectId, `Auto-backup before restore — ${new Date().toLocaleString(appLocale())}`, current);
      const rec = await api.loadRevision(projectId, id);
      await onRestore(rec.payload || {});
      await refresh();
    } catch (e) { setErr(String(e.message || e)); }
    setBusy(false); setConfirmId("");
  };

  const exportCsv = () => {
    if (!diff) return;
    const base = (projectName || projectId || "takeoff").replace(/[^\w.-]+/g, "_");
    downloadText(`${base}_compare.csv`, diffToCsv(diff, { aName: nameOf(baseId), bName: nameOf(compareId), units, projectName }), "text/csv");
  };

  const AU = areaUnit(units), LU = lenUnit(units);
  const av = (sf) => areaVal(sf, units), lv = (lf) => lenVal(lf, units);
  const th = { textAlign: "right", padding: "7px 10px", fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--ink-muted)", borderBottom: "1px solid var(--ink)", whiteSpace: "nowrap" };
  const td = { textAlign: "right", padding: "8px 10px", fontVariantNumeric: "tabular-nums", borderBottom: "1px solid var(--ink-faint)", whiteSpace: "nowrap" };
  // deltas render signed and zero-gate at display precision — the same 0.05/0.5
  // thresholds the diff's own "changed" judgment uses, so a "changed" row always
  // shows at least one visible number
  const delta = (v, isEa = false, convert = (x) => x) => {
    if (Math.abs(v) < (isEa ? 0.5 : 0.05)) return <span style={{ color: "var(--ink-muted)" }}>—</span>;
    const shown = convert(v);
    return <span style={{ fontWeight: 700, color: v > 0 ? "var(--cobalt)" : "var(--c-danger)" }}>{v > 0 ? "+" : "−"}{num(Math.abs(shown), isEa ? 0 : 1)}</span>;
  };
  const chip = (status) => (
    <span style={{ fontFamily: "var(--f-body)", fontSize: 11.5, color: STATUS_COLOR[status] || "var(--ink)", fontWeight: 600, textTransform: "capitalize" }}>{status}</span>
  );

  const condRows = diff ? diff.conditions.filter((c) => showUnchanged || c.status !== "unchanged") : [];
  // slabs and footings: the CY they moved (volume conditions only)
  const vol = !!diff && diff.conditions.some((c) => c.a?.cy || c.b?.cy);
  const sheetRows = diff ? diff.sheets.filter((s) => showUnchanged || s.status !== "unchanged") : [];
  const matRows = diff ? diff.materials.filter((m) => showUnchanged || m.status !== "unchanged") : [];
  const identical = diff && diff.changed === 0 && diff.sheets.every((s) => s.status === "unchanged");

  const sel = { padding: "5px 8px", fontSize: 12.5, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)", maxWidth: 240 };

  return (
    <div style={{ position: "absolute", inset: 0, zIndex: 50, display: "flex", flexDirection: "column", background: "var(--paper-cream)" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 18px", borderBottom: "1px solid var(--ink)", background: "var(--paper-bright)" }}>
        <Icon name="revisions" size={18} />
        <strong style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)" }}>{tx("Revisions")}</strong>
        <span style={{ fontSize: "var(--fs-s)", color: "var(--ink-muted)" }}><Tx k={"save the takeoff at each bid revision, then compare what moved · the dollar difference of every saved estimate is in <0>Estimate › Versions</0>"} c={[<a className="ot-link" href={`/projects/${encodeURIComponent(projectId)}#estimate`} />]} /></span>
        <div style={{ flex: 1 }} />
        <input value={saveName} onChange={(e) => setSaveName(e.target.value)} placeholder={defaultName()}
          className="field-input" style={{ width: 220, padding: "5px 9px", fontSize: 13 }}
          onKeyDown={(e) => { if (e.key === "Enter") save(saveName); }} name="revision-name" />
        <button className="btn-primary" onClick={() => save(saveName)} disabled={busy}
          title={tx("Snapshot the current takeoff (conditions, shapes, markups) as a named revision — shared with the whole team")}>
          <Icon name="revisions" size={13} />{tx("Save revision")}
        </button>
        <button onClick={onClose} title={tx("Back to the canvas")}
          style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 12.5 }}>
          {tx("✕ Close")}
        </button>
      </div>

      <div style={{ flex: 1, overflow: "auto", padding: "20px 24px" }}>
        {err && <p style={{ maxWidth: 980, margin: "0 auto 12px", color: "var(--c-danger)", fontSize: 12.5 }}>{err}</p>}

        {/* saved revisions */}
        <div style={{ maxWidth: 980, margin: "0 auto" }}>
          {revs === null ? (
            <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)" }}>{tx("Loading revisions…")}</div>
          ) : revs.length === 0 ? (
            <div style={{ padding: "28px 24px", textAlign: "center", color: "var(--ink-muted)", border: "1px dashed var(--ink-faint)", background: "var(--paper-bright)" }}>
              {tx("No revisions yet. Save one now, and after the next addendum lands you can compare exactly which quantities moved.")}
            </div>
          ) : (
            <table style={{ width: "100%", borderCollapse: "collapse", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
              <thead><tr>
                <th style={{ ...th, textAlign: "left" }}>{tx("Revision")}</th>
                <th style={th}>{tx("Saved")}</th>
                <th style={{ ...th, textAlign: "left", paddingLeft: 18 }}>{tx("By")}</th>
                <th style={th}>{tx("Conditions")}</th>
                <th style={th}>{tx("Shapes")}</th>
                <th style={{ ...th, textAlign: "left", paddingLeft: 18 }}>{tx("Actions")}</th>
              </tr></thead>
              <tbody>
                {revs.map((r) => (
                  <tr key={r.id}>
                    <td style={{ ...td, textAlign: "left", fontWeight: 600 }}>{bankedName(r.name)}{r.auto && <span style={{ marginLeft: 8, fontFamily: "var(--f-body)", fontSize: 11.5, color: "var(--cobalt)", fontWeight: 700 }}>{AUTO_TAG[r.auto] || tx("auto")}</span>}</td>
                    <td style={{ ...td, color: "var(--ink-muted)" }}>{r.created_at ? new Date(r.created_at).toLocaleString(appLocale()) : "—"}</td>
                    <td style={{ ...td, textAlign: "left", paddingLeft: 18, color: "var(--ink-muted)" }}>{r.saved_by || "—"}</td>
                    <td style={td}>{r.conditions}</td>
                    <td style={td}>{r.shapes}</td>
                    <td style={{ ...td, textAlign: "left", paddingLeft: 18 }}>
                      <button className="btn-ghost" style={{ fontSize: 11.5, padding: "3px 8px" }}
                        onClick={() => { setBaseId(r.id); setCompareId("current"); }}
                        title={tx("Diff this revision against the live takeoff")}>{tx("Compare with current")}</button>{" "}
                      <button className="btn-ghost" style={{ fontSize: 11.5, padding: "3px 8px", color: confirmId === `restore:${r.id}` ? "var(--c-warning)" : undefined }}
                        onClick={() => (confirmId === `restore:${r.id}` ? restore(r.id) : setConfirmId(`restore:${r.id}`))} disabled={actionBusy || busy}
                        title={tx("Restore this revision against current sheet scales — the live takeoff is auto-backed-up first")}>
                        {confirmId === `restore:${r.id}` ? tx("Really restore? (auto-backup saved)") : tx("Restore")}</button>{" "}
                      <button className="btn-ghost" style={{ fontSize: 11.5, padding: "3px 8px", color: confirmId === `del:${r.id}` ? "var(--c-danger)" : undefined }}
                        onClick={() => (confirmId === `del:${r.id}` ? del(r.id) : setConfirmId(`del:${r.id}`))} disabled={busy}>
                        {confirmId === `del:${r.id}` ? tx("Really delete?") : tx("Delete")}</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>

        {/* compare picker + results */}
        {revs?.length > 0 && (
          <div style={{ maxWidth: 980, margin: "26px auto 0" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <h3 style={{ fontFamily: "var(--f-display)", fontSize: 14, color: "var(--ink)", margin: 0 }}>{tx("Compare")}</h3>
              <select value={baseId} onChange={(e) => setBaseId(e.target.value)} style={sel} name="compare-baseline">
                <option value="" disabled>{tx("baseline…")}</option>
                {revs.map((r) => <option key={r.id} value={r.id}>{bankedName(r.name)}</option>)}
              </select>
              <span style={{ color: "var(--ink-muted)" }}>→</span>
              <select value={compareId} onChange={(e) => setCompareId(e.target.value)} style={sel} name="compare-to">
                <option value="current">{tx("Current takeoff")}</option>
                {revs.filter((r) => r.id !== baseId).map((r) => <option key={r.id} value={r.id}>{bankedName(r.name)}</option>)}
              </select>
              <div style={{ flex: 1 }} />
              <label style={{ fontSize: 12, color: "var(--ink-muted)", display: "inline-flex", gap: 6, alignItems: "center", cursor: "pointer" }}>
                <input type="checkbox" checked={showUnchanged} onChange={(e) => setShowUnchanged(e.target.checked)} name="show-unchanged" />{tx("show unchanged")}
              </label>
              <button className="btn-ghost" onClick={exportCsv} disabled={!diff}>{tx("Export compare CSV")}</button>
            </div>

            {!diff ? (
              <p style={{ marginTop: 14, color: "var(--ink-muted)", fontSize: 12.5 }}>{tx("Pick a baseline revision to diff.")}</p>
            ) : identical ? (
              <p style={{ marginTop: 14, color: "var(--c-positive)", fontSize: 13, fontWeight: 600 }}>
                <Tx k={"Identical takeoffs — no visible quantity change between “<0/>” and “"} c={[nameOf(baseId)]} />{nameOf(compareId)}”.
              </p>
            ) : (
              <>
                {/* headline: the ordered-quantity move */}
                <p style={{ margin: "14px 0 10px", fontSize: 13, color: "var(--ink)" }}>
                  <strong>{nameOf(baseId)}</strong> → <strong>{nameOf(compareId)}</strong>:{" "}
                  <Tx k={"ordered <0/> <1/> → <2/> (<3/>) · <4/> condition<5/> moved"} c={[AU, num(av(diff.totals.a.total_sf_net)), <strong>{num(av(diff.totals.b.total_sf_net))}</strong>, delta(diff.totals.deltas.total_sf_net, false, av), diff.changed, diff.changed === 1 ? "" : "s"]} />
                </p>
                <table style={{ width: "100%", borderCollapse: "collapse", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
                  <thead><tr>
                    <th style={{ ...th, textAlign: "left" }}>{tx("Finish")}</th>
                    <th style={{ ...th, textAlign: "left" }}>{tx("Status")}</th>
                    <th style={th}>{tx("Δ Floor")}{" "}{AU}</th>
                    <th style={th}>{tx("Δ Wall")}{" "}{AU}</th>
                    <th style={th}>{tx("Δ Border")}{" "}{AU}</th>
                    <th style={th}>{tx("Δ")}{" "}{LU}</th>
                    <th style={th}>{tx("Δ EA")}</th>
                    {vol && <th style={th}>{tx("Δ CY")}</th>}
                    {vol && <th style={th} title={tx("The pour with its waste: what is ordered")}>{tx("Δ CY ordered")}</th>}
                    <th style={{ ...th, color: "var(--cobalt)" }}>{AU}{" "}{tx("ordered")}</th>
                  </tr></thead>
                  <tbody>
                    {condRows.map((c) => (
                      <tr key={c.key}>
                        <td style={{ ...td, textAlign: "left" }}>
                          <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                            <span style={{ width: 12, height: 12, background: c.color, display: "inline-block", border: "1px solid var(--ink-faint)" }} />
                            <strong style={{ fontFamily: "var(--f-mono)", fontWeight: 600 }}>{c.finish_tag}</strong>
                          </span>
                        </td>
                        <td style={{ ...td, textAlign: "left" }}>{chip(c.status)}</td>
                        <td style={td}>{delta(c.deltas.floor_sf, false, av)}</td>
                        <td style={td}>{delta(c.deltas.wall_sf, false, av)}</td>
                        <td style={td}>{delta(c.deltas.border_sf, false, av)}</td>
                        <td style={td}>{delta(c.deltas.lf, false, lv)}</td>
                        <td style={td}>{delta(c.deltas.ea, true)}</td>
                        {vol && <td style={td}>{c.a?.cy || c.b?.cy ? delta(c.deltas.cy) : "·"}</td>}
                        {vol && <td style={td}>{c.a?.cy || c.b?.cy ? delta(c.deltas.cy_net) : "·"}</td>}
                        <td style={{ ...td, color: "var(--cobalt)" }}>
                          {c.a ? num(av(c.a.total_sf_net)) : "·"} → <strong>{c.b ? num(av(c.b.total_sf_net)) : "·"}</strong>
                        </td>
                      </tr>
                    ))}
                    {!condRows.length && <tr><td colSpan={vol ? 9 : 8} style={{ ...td, textAlign: "center", color: "var(--ink-muted)" }}>{tx("Only unchanged conditions — tick “show unchanged” to list them.")}</td></tr>}
                  </tbody>
                </table>

                {sheetRows.length > 0 && (
                  <>
                    <h3 style={{ fontFamily: "var(--f-display)", fontSize: 14, color: "var(--ink)", margin: "22px 0 8px" }}>{tx("By sheet")}</h3>
                    <table style={{ width: "100%", borderCollapse: "collapse", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
                      <thead><tr>
                        <th style={{ ...th, textAlign: "left" }}>{tx("Sheet")}</th>
                        <th style={{ ...th, textAlign: "left" }}>{tx("Status")}</th>
                        <th style={th}>{tx("Δ Floor")}{" "}{AU}</th>
                        <th style={th}>{tx("Δ Wall")}{" "}{AU}</th>
                        <th style={th}>{tx("Δ Border")}{" "}{AU}</th>
                        <th style={th}>{tx("Δ")}{" "}{LU}</th>
                        <th style={th}>{tx("Δ EA")}</th>
                      </tr></thead>
                      <tbody>
                        {sheetRows.map((s) => (
                          <tr key={s.sheet_id}>
                            <td style={{ ...td, textAlign: "left", fontFamily: "var(--f-mono)" }}>{sheetName(s.sheet_id)}</td>
                            <td style={{ ...td, textAlign: "left" }}>{chip(s.status)}</td>
                            <td style={td}>{delta(s.deltas.floor_sf, false, av)}</td>
                            <td style={td}>{delta(s.deltas.wall_sf, false, av)}</td>
                            <td style={td}>{delta(s.deltas.border_sf, false, av)}</td>
                            <td style={td}>{delta(s.deltas.lf, false, lv)}</td>
                            <td style={td}>{delta(s.deltas.ea, true)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p style={{ margin: "8px 0 0", fontSize: 11.5, color: "var(--ink-muted)" }}>{tx("Base measured quantities per sheet — multiplier and waste apply at condition level.")}</p>
                  </>
                )}

                {matRows.length > 0 && (
                  <>
                    <h3 style={{ fontFamily: "var(--f-display)", fontSize: 14, color: "var(--ink)", margin: "22px 0 8px" }}>{tx("Buy list")}</h3>
                    <table style={{ width: "100%", borderCollapse: "collapse", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
                      <thead><tr>
                        <th style={{ ...th, textAlign: "left" }}>{tx("Material")}</th>
                        <th style={{ ...th, textAlign: "left" }}>{tx("Status")}</th>
                        <th style={th}>{tx("Qty (")}{nameOf(baseId)})</th>
                        <th style={th}>{tx("Qty (")}{nameOf(compareId)})</th>
                        <th style={th}>{tx("Δ")}</th>
                        <th style={{ ...th, textAlign: "left", paddingLeft: 16 }}>{tx("Unit")}</th>
                      </tr></thead>
                      <tbody>
                        {matRows.map((m, i) => (
                          <tr key={i}>
                            <td style={{ ...td, textAlign: "left" }}>{m.name}</td>
                            <td style={{ ...td, textAlign: "left" }}>{chip(m.status)}</td>
                            <td style={td}>{num(m.a_qty, 2)}</td>
                            <td style={{ ...td, fontWeight: 700 }}>{num(m.b_qty, 2)}</td>
                            <td style={td}>{delta(m.delta)}</td>
                            <td style={{ ...td, textAlign: "left", paddingLeft: 16, color: "var(--ink-muted)" }}>{m.unit || "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
