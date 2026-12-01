import { useState } from "react";
import { api } from "../../api.js";
import Notice from "../../components/Notice.jsx";
import { tx } from "../../i18n/index.js";

export default function RecordExport({ projectId }) {
  const today = new Date().toISOString().slice(0, 10);
  const [from, setFrom] = useState(() =>
    new Date(Date.now() - 6 * 86400000).toISOString().slice(0, 10),
  );
  const [through, setThrough] = useState(today),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function download(event) {
    event.preventDefault();
    setError("");
    if (from && through && from > through) {
      setError(tx("Choose an end date on or after the start date."));
      return;
    }
    setBusy(true);
    try {
      const start = from ? new Date(from + "T00:00:00Z").toISOString() : null;
      const end = through
        ? new Date(
            new Date(through + "T00:00:00Z").getTime() + 86400000,
          ).toISOString()
        : null;
      await api.exportSessionRecord(projectId, start, end);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form
      onSubmit={download}
      aria-label={tx("Session record export")}
      style={{ marginBottom: 16 }}
    >
      <Notice tone="danger">{error}</Notice>
      <div
        style={{
          display: "flex",
          gap: 12,
          alignItems: "end",
          flexWrap: "wrap",
        }}
      >
        <label>
          {tx("From (UTC)")}
          <input
            type="date"
            className="ot-input"
            aria-label={tx("Record start date")}
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />
        </label>
        <label>
          {tx("Through (UTC)")}
          <input
            type="date"
            className="ot-input"
            aria-label={tx("Record end date")}
            value={through}
            onChange={(e) => setThrough(e.target.value)}
          />
        </label>
        <button type="submit" className="ot-btn" disabled={busy}>
          {busy ? tx("Preparing record…") : tx("Export session record (PDF)")}
        </button>
      </div>
    </form>
  );
}
