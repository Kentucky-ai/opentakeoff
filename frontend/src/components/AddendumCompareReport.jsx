// The whole-addendum compare report and its saved tiles (revisions plan 2.8, backend/addenda_report.py). Free: every
// sheet the addendum re-issues compared with the sheet it replaces on this computer. "Compare all sheets" runs the
// compares and keeps one tile per sheet on the record (changes in words, unclouded changes first, takeoffs touched,
// quantity changes), so reopening the record shows them without comparing again; PDF and CSV export the same report.
import React, { useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";
import { reportSummary, tileHeadline, tileQuantities } from "../lib/addendumReport.js";

export default function AddendumCompareReport({ projectId, record, labelOf = (k) => k, onChanged }) {
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [fresh, setFresh] = useState(null);     // the report just run (tiles come back on the record too)
  const linked = (record?.pages || []).filter((p) => p.status === "linked" && p.revises).length;
  const tiles = fresh ? fresh.tiles : (record?.saved_compares || []);
  if (!linked && !tiles.length) return null;
  const label = record?.label || tx("Addendum");

  async function run() {
    setBusy("run"); setErr("");
    try {
      const rep = await api.addendumCompareReport(projectId, record.id);
      setFresh({ tiles: rep.sheets.map((s) => ({ base: s.base, incoming: s.incoming, sheet_no: s.sheet_no, changes: s.regions.length,
        outside_cloud: s.regions.filter((r) => r.outside_cloud).length, words: s.regions.map((r) => r.summary).filter(Boolean).slice(0, 3),
        takeoffs: s.takeoffs.length, possible_new: s.possible_new.reduce((a, x) => a + (x.n || 0), 0), warning: s.warning,
        quantities: s.quantities.filter((q) => q.delta)})), summary: rep.summary, newSheets: rep.new_sheets });
      onChanged?.();
    } catch (e) { setErr(e.message || String(e)); }
    finally { setBusy(""); }
  }
  async function exportAs(fmt) {
    setBusy(fmt); setErr("");
    try { await api.exportAddendumCompare(projectId, record.id, fmt, label); }
    catch (e) { setErr(e.message || String(e)); }
    finally { setBusy(""); }
  }

  return (
    <section className="adr-report" data-testid="addendum-compare-report" aria-label={tx("What changed, sheet by sheet")}>
      <header className="adr-head">
        <strong>{tx("What changed, sheet by sheet")}</strong>
        {record?.saved_compares_ts && !fresh && <span className="adr-muted">{tx("compared {{when}}", { when: new Date(record.saved_compares_ts).toLocaleString() })}</span>}
        <span style={{ flex: 1 }} />
        <button type="button" className="ot-btn ot-btn-sm" onClick={run} disabled={!!busy || !linked} data-testid="addendum-compare-run">
          {busy === "run" ? tx("Comparing…") : tiles.length ? tx("Compare again") : tx("Compare all sheets")}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => exportAs("pdf")} disabled={!!busy || !linked} data-testid="addendum-compare-pdf">{busy === "pdf" ? tx("Exporting…") : tx("Export PDF")}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => exportAs("csv")} disabled={!!busy || !linked}>{busy === "csv" ? tx("Exporting…") : tx("Export CSV")}</button>
      </header>
      {err && <p className="rvo-err" role="alert">{err}</p>}
      {fresh?.summary && <p className="adr-muted" role="status" data-testid="addendum-compare-summary">{reportSummary(fresh.summary)}</p>}
      {!tiles.length && <p className="adr-muted">{tx("Compare every sheet this record re-issues with the sheet it replaces: the changes in words, the takeoffs each touches and the quantity change, kept here.")}</p>}
      {tiles.length > 0 && (
        <ul className="adr-tiles">
          {tiles.map((t) => (
            <li key={t.incoming} className="adr-tile" data-tile={t.incoming} data-changes={t.changes}>
              <div className="adr-tile-top"><strong>{t.sheet_no || labelOf(t.incoming)}</strong>
                <span className="adr-muted">{labelOf(t.base)} → {labelOf(t.incoming)}</span></div>
              <div className="adr-tile-head">{tileHeadline(t)}</div>
              {t.words?.length > 0 && <ul className="adr-words">{t.words.map((w, i) => <li key={i}>{w}</li>)}</ul>}
              {tileQuantities(t) && <div className="adr-muted">{tileQuantities(t)}</div>}
              {t.warning && <div className="rvo-flag">{tx("may be misaligned — open Compare to align by two points")}</div>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
