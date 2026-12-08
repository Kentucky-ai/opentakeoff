// 02 Takeoff (redesign v2 §4): the canvas entry (still full screen when entered) and the scope and quantities per trade
// that used to be the Scope tab, with the materials you spec at its foot. What the canvas holds that the estimate does
// not yet — suggestions nobody kept, conditions changed since they were sent — shows here as a reviewable change △,
// never sent on its own.
import { useState } from "react";
import { Link } from "react-router";
import ImportMarkupsDialog from "../../components/ImportMarkupsDialog.jsx";
import { Icon } from "../../brand/icons.jsx";
import { Delta } from "../../components/set/index.js";
import { reviewLink } from "../../lib/estimateReviewQueue.js";
import { plural } from "../../lib/vocabulary.js";
import { isBidLocked } from "../../lib/bidLock.js";
import ScopeTab from "./ScopeTab.jsx";
import MaterialsTab from "./MaterialsTab.jsx";
import { EmptySheet, Section } from "./Workspace.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function TakeoffStage({ id, project, model, capabilities, canvasState, onImportedMarkups, onSendUnsent, sending, running, scope, materials, onGo }) {
  const [importing, setImporting] = useState(false);
  const unsent = canvasState?.unsent || [];
  const pending = canvasState?.pending || 0;
  const scopeItems = (model?.scope_items || []).filter((si) => !si.excluded);
  const measured = scopeItems.filter((si) => ["area_sf", "perimeter_lf", "wall_sf", "count"].some((k) => Number(si.measure?.[k]) > 0)).length;
  const reviewed = scopeItems.filter((si) => si.reviewed).length;
  const trades = (capabilities?.work_packages || project.work_packages || []);
  const locked = isBidLocked(project) !== false;
  return (
    <div className="pw-takeoff">
      <div className="pw-canvas-card set-grid">
        <div className="pw-canvas-copy">
          <p className="set-label">{tx("The canvas")}</p>
          <p className="pw-canvas-lead">{tx("Measure on the drawings. Every condition belongs to its trade; suggestions stay drafts until you keep them.")}</p>
          <dl className="pw-canvas-stats">
            <div><dt>{tx("Conditions")}</dt><dd className="pw-mono">{canvasState?.conditions ?? "—"}</dd></div>
            <div><dt>{tx("Scope items measured")}</dt><dd className="pw-mono">{measured} / {scopeItems.length}</dd></div>
            <div><dt>{tx("Reviewed")}</dt><dd className="pw-mono">{reviewed} / {scopeItems.length}</dd></div>
            <div><dt>{tx("Trades")}</dt><dd>{trades.map((p) => (p.trade === "general" ? tx("General") : p.label)).join(" · ") || "—"}
              <button type="button" className="ot-link pw-small" onClick={() => onGo("settings", "trades")}>{tx("Change")}</button></dd></div>
          </dl>
        </div>
        <div className="pw-canvas-go">
          <Link className="ot-btn pw-canvas-btn" to={`/projects/${id}/canvas`}><Icon name="takeoff" size={18} />{tx("Open the canvas")}</Link>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setImporting(true)}>{tx("Import from Bluebeam / PlanSwift / OST…")}</button>
          {canvasState && !canvasState.conditions && <small className="pw-small" data-testid="markups-empty-hint">{tx("Coming from Bluebeam, PlanSwift or On-Screen Takeoff? Import your Markups List or takeoff report as CSV or Excel.")}</small>}
        </div>
        {importing && <ImportMarkupsDialog projectId={id} onClose={() => setImporting(false)} onImported={() => onImportedMarkups?.()} />}
      </div>

      {unsent.length > 0 && (
        <div className="pw-change-banner" role="status" data-section="unsent">
          <Delta count={unsent.length} changes={unsent.map((c) => c.tag)} since={tx("they were sent to the estimate")} />
          <div><b>{plural(unsent.length, "condition")} {" "}<Tx k={"changed on the canvas since <0/> sent to the estimate"} c={[unsent.length === 1 ? tx("it was") : tx("they were")]} /></b>
            <small>{unsent.slice(0, 10).map((c) => c.tag).join(", ")}{unsent.length > 10 ? "…" : ""}{" "}{tx("— the estimate still prices the quantities sent before.")}</small></div>
          {locked ? <span className="pw-note">{tx("This bid went out; its estimate stays as sent.")}</span>
            : <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={sending} onClick={onSendUnsent}>{sending ? tx("Bringing them in…") : tx("Bring them into the estimate…")}</button>}
        </div>
      )}

      <Section id="scope" title={tx("Scope and quantities")} count={scopeItems.length ? tx("{{measured}} of {{plural}} measured", { measured, plural: plural(scopeItems.length, "item") }) : null}>
        {!model || running
          ? <EmptySheet title={running ? tx("Reading the documents…") : tx("No scope yet")}
              action={<Link className="ot-btn ot-btn-primary" to={`/projects/${id}/canvas`}>{tx("Measure on the canvas")}</Link>}>
              {running ? tx("The scope fills in when the reading finishes. You can measure on the canvas meanwhile.")
                : tx("Scope comes from the documents (read them under Documents) and from what you measure on the canvas.")}
            </EmptySheet>
          : <ScopeTab {...scope} id={id} model={model} packages={capabilities?.work_packages} onBringIn={onSendUnsent} bringing={sending} />}
      </Section>

      {model && (
        <Section id="materials" title={tx("Materials you spec")} count={(project.materials || []).length || null}>
          <MaterialsTab {...materials} project={project} />
        </Section>
      )}
    </div>
  );
}
