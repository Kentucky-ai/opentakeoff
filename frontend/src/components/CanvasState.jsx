// The canvas's loading, empty and error states (UI rewrite 2026-10-30, audit #54): a real loader that says what is
// happening, an Upload link when the project has no plans, and Retry when a sheet will not open — announced, never a
// bare line of grey text ("Error: …") with nowhere to go.
import { Link } from "react-router";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

const plain = (err) => {
  const t = String(err || "").replace(/^Error:\s*/i, "").trim();
  if (!t) return tx("The sheet could not be opened.");
  if (/network|fetch|failed to fetch|timeout|timed out/i.test(t)) return tx("The connection dropped while the sheet was loading.");
  if (/password|encrypt/i.test(t)) return tx("This PDF is password-protected, so it can't be drawn.");
  if (/invalid pdf|corrupt|unexpected/i.test(t)) return tx("This PDF couldn't be read — it may be damaged.");
  return t.length > 160 ? `${t.slice(0, 157)}…` : t;
};

export default function CanvasState({ status, err, projectId, onRetry, onGallery }) {
  if (status === "ready") return null;
  if (status === "loading" || status === "rendering") {
    return (
      <div className="cv-state" role="status" aria-live="polite">
        <span className="cv-state-spin" aria-hidden="true" />
        <b>{status === "loading" ? tx("Opening the plan set…") : tx("Drawing the sheet…")}</b>
        <span>{status === "loading" ? tx("Reading the list of sheets.") : tx("Large sheets take a few seconds the first time; they open faster after that.")}</span>
      </div>
    );
  }
  if (status === "empty") {
    return (
      <div className="cv-state" role="status">
        <Icon name="upload" size={28} />
        <b>{tx("No plans on this project yet")}</b>
        <span>{tx("Upload the plan PDFs, then come back here to take off.")}</span>
        <Link className="ot-btn ot-btn-primary" to={`/projects/${projectId}#docs`}>{tx("Upload plans")}</Link>
      </div>
    );
  }
  return (
    <div className="cv-state" role="alert">
      <Icon name="warning" size={28} />
      <b>{tx("This sheet didn't open")}</b>
      <span>{plain(err)}</span>
      <span className="cv-state-actions">
        <button type="button" className="ot-btn ot-btn-primary" onClick={onRetry}><Icon name="refresh" size={14} />{tx("Try again")}</button>
        {onGallery && <button type="button" className="ot-btn" onClick={onGallery}>{tx("All sheets")}</button>}
      </span>
    </div>
  );
}
