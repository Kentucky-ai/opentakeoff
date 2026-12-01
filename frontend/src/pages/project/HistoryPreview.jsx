import { useEffect, useState } from "react";
import { api } from "../../api.js";
import { historyAction } from "../../lib/historySync.js";
import Notice from "../../components/Notice.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function HistoryPreview({
  projectId,
  actionBusy,
  seq,
  sync,
  onClose,
  onSaved,
}) {
  const [view, setView] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [confirm, setConfirm] = useState(false),
    [failed, setFailed] = useState(null);
  useEffect(() => {
    let off = false;
    api
      .projectHistory(projectId, seq)
      .then((data) => {
        if (!off) setView(data);
      })
      .catch((err) => {
        if (!off) setError(err.message);
      });
    return () => {
      off = true;
    };
  }, [projectId, seq]);
  async function restore() {
    setBusy(true);
    setError("");
    if (failed) {
      sync.discard(failed);
      setFailed(null);
    }
    try {
      await historyAction(
        sync,
        "restoreProject",
        [projectId, { seq, base_seq: view.current_seq }]
      );
      onSaved();
      onClose();
    } catch (err) {
      setError(err.message);
      setFailed(err.queuedOpId || null);
      setConfirm(false);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section
      className="ot-card"
      aria-label={tx("Version {{seq}}", { seq })}
      style={{ padding: 16, marginBottom: 16 }}
    >
      <div style={{ display: "flex", justifyContent: "space-between" }}>
        <h3>{tx("Version")}{" "}{seq}</h3>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onClose}>
          {tx("Close version")}
        </button>
      </div>
      <Notice tone="danger">{error}</Notice>
      {!view && !error && <p>{tx("Loading version…")}</p>}
      {view && (
        <>
          <p>
            <Tx k={"This version has <0/> scope items, <1/> shapes, and <2/> RFIs."} c={[view.model?.scope_items?.length || 0, view.annotations?.shapes?.length || 0, view.model?.rfis?.length || 0]} />
          </p>
          {view.model?.scope_items?.length > 0 && (
            <table style={{ width: "100%" }}>
              <thead>
                <tr>
                  <th>{tx("Scope item")}</th>
                  <th>{tx("Area (sq ft)")}</th>
                  <th>{tx("Perimeter (ft)")}</th>
                </tr>
              </thead>
              <tbody>
                {view.model.scope_items.map((row) => (
                  <tr key={row.id}>
                    <td>{row.finish_tag || row.name || row.id}</td>
                    <td>{row.measure?.area_sf ?? "—"}</td>
                    <td>{row.measure?.perimeter_lf ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {view.annotations?.shapes?.length > 0 && (
            <details>
              <summary>{tx("Takeoff shapes")}</summary>
              <ul>
                {view.annotations.shapes.map((shape) => (
                  <li key={shape.id}>
                    {shape.label || shape.id} · {shape.sheet_id || tx("No sheet")}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {view.model?.rfis?.length > 0 && (
            <details>
              <summary>{tx("RFIs")}</summary>
              <ul>
                {view.model.rfis.map((row) => (
                  <li key={row.id}>{row.title || row.id}</li>
                ))}
              </ul>
            </details>
          )}
          {view.can_restore && (
            <>
              <p>
                {tx("Restore updates the estimate and takeoff. The current team and discussion stay in place.")}
              </p>
              {!confirm ? (
                <button
                  type="button"
                  className="ot-btn"
                  disabled={actionBusy || busy || !sync}
                  onClick={() => setConfirm(true)}
                >
                  {tx("Restore this version")}
                </button>
              ) : (
                <div>
                  <p>
                    <Tx k={"Restore version <0/>? Changes since you opened this preview will block the restore."} c={[seq]} />
                  </p>
                  <button
                    type="button"
                    className="ot-btn"
                    disabled={busy}
                    onClick={() => setConfirm(false)}
                  >
                    {tx("Cancel restore")}
                  </button>{" "}
                  <button
                    type="button"
                    className="ot-btn"
                    disabled={actionBusy || busy || !sync}
                    onClick={restore}
                  >
                    {busy ? tx("Restoring…") : tx("Confirm restore")}
                  </button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
