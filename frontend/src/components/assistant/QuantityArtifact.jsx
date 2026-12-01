import { useState } from "react";
import { api } from "../../api.js";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const labels = { area_sf: "Area (SF)", perimeter_lf: "Length (LF)", count: "Count", volume_cy: "Volume (CY)",
  drywall_gross_sf: "Gross wall (SF)", drywall_deduction_sf: "Deducted openings (SF)",
  drywall_board_sf: "Installed board, including sides/layers (SF)", drywall_insulation_sf: "Insulation (SF)",
  drywall_framing_lf: "Measured framing run (LF)", drywall_fractional_sheets: "Fractional sheets before waste/rounding" };
export default function QuantityArtifact({ link }) {
  const [receipt, setReceipt] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function inspect() {
    if (open) { setOpen(false); return; }
    setBusy(true); setError("");
    try { setReceipt(await api.verificationArtifact(link.project_id, link.artifact_id)); setOpen(true); }
    catch (failure) { setError(failure.message); }
    finally { setBusy(false); }
  }
  const stale = receipt?.freshness === "stale";
  const status = stale ? "failed" : receipt?.status || link.status;
  return <div className="as-link-card as-link-card-block">
    <div role="status"><strong>{status === "failed" ? tx("Quantity check needs review") : status === "passed" ? tx("Quantity arithmetic checked") : tx("Quantity coverage incomplete")}</strong>
      <small>{link.checked} {" "}<Tx k={"shape<0/> checked. <1/>This checks the arithmetic only, not whether each shape matches the drawing."} c={[link.checked === 1 ? "" : "s", link.pending_review ? tx("Some are still suggestions waiting for your review.") + " " : ""]} /></small></div>
    <button className="as-btn as-btn-quiet" type="button" disabled={busy} onClick={inspect}>{busy ? tx("Loading…") : open ? tx("Hide the check") : tx("See the check")}</button>
    {error && <p role="alert">{error}</p>}
    {open && receipt && <div aria-label={tx("Saved quantity evidence")}>
      {stale && <p role="alert">{tx("Inputs changed after this check. Recheck the current takeoff before relying on these quantities.")}</p>}
      <small>{tx("Checked")}{" "}{new Date(receipt.recorded_at).toLocaleString(appLocale())}. {receipt.result.coverage?.has_more ? tx("This check covers one page of shapes.") : tx("This check covers the shapes selected for it.")}</small>
      {(receipt.result.shape_checks || []).map((row, index) => <div key={row.shape_id} className="as-qa-row">
        <strong>{tx("Shape")}{" "}{index + 1} · {stale ? "stale" : row.status}</strong>
        <small><Tx k={"Source: <0/>. Calibration:"} c={[row.source_binding || tx("not checked")]} />{" "} {row.calibration_binding?.confirmation || tx("not checked")}.</small>
        {row.reason && <p>{row.reason}</p>}
        {Object.entries(row.quantities || {}).map(([field, value]) => <div key={field}>{labels[field] || field}: {value.toLocaleString(appLocale())}</div>)}
      </div>)}
    </div>}
  </div>;
}
