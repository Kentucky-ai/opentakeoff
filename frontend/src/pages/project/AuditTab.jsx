import { Icon } from "../../brand/icons.jsx";
import EstimateExports from "../../components/EstimateExports.jsx";
import EstimateVersions from "../../components/EstimateVersions.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function AuditTab({ actionBusy, confirmReadiness, crBusy, downloadConditionReport, exportVersion, exporting, id, isManager, markWon, marking, onOpenBid, project, shareCopied, shareReport, shareUrl, versions, currency }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
      {/* Titled for what it holds: the team's files and the read-only share link. Sending happens on Bid & proposal
          (audit #70: this card was titled "Send the bid" and sent nothing). */}
      <section className="ot-card" aria-labelledby="audit-files">
        <div className="ot-card-head">
          <div style={{ minWidth: 0 }}>
            <h2 id="audit-files">{tx("Files & sharing")}</h2>
            <p>{tx("The files your team reads, built from the bid as it stands now. The proposal is built and sent on Bid & proposal.")}</p>
          </div>
        </div>
        <div className="ot-card-body">
          <div data-tour="audit-export" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <a href="#bid" className="ot-btn" onClick={(e) => { e.preventDefault(); onOpenBid(); }}><Icon name="document" size={16} />{tx("Go to Bid & proposal")}<Icon name="arrowRight" size={15} /></a>
            <button type="button" className="ot-btn" onClick={downloadConditionReport} disabled={crBusy} title={tx("Every condition's material, supporting materials and labor in one Excel workbook — quantities only, no pricing")}><Icon name="list" size={16} />{crBusy ? tx("Building…") : tx("Condition report")}</button>
            <button type="button" className="ot-btn" onClick={shareReport} title={tx("A read-only scope report for the general contractor — scope gaps, open RFIs and exclusions; nothing internal")}><Icon name="external" size={16} />{shareCopied ? tx("Link copied") : tx("Share scope report")}</button>
            <span style={{ flex: 1 }} />
            <button type="button" className="ot-btn" onClick={markWon} disabled={actionBusy || marking || project.status === "won"}>{project.status === "won" ? tx("Marked won") : marking ? tx("Saving…") : tx("Mark as won")}</button>
          </div>
          <EstimateExports projectId={id} isManager={isManager} confirmReadiness={confirmReadiness} />
          {shareUrl && (
            <div className="ot-notice" role="status">
              <span className="ot-notice-ico"><Icon name="external" size={16} /></span>
              <div className="ot-notice-body">
                <Tx k={"<0>Read-only link</0> — anyone with it can view, no sign-in."} c={[<b />]} />{" "}
                <a className="ot-link" href={shareUrl} target="_blank" rel="noreferrer" style={{ wordBreak: "break-all" }}>{shareUrl}</a>
              </div>
            </div>
          )}
        </div>
      </section>
      {/* One Versions list (audit #70): saved versions, submitted bids and estimate snapshots, each with its total and a
          dollar diff against now. Saving a version still freezes scope, RFIs and decisions as a printable guide. */}
      <EstimateVersions projectId={id} currency={currency} revision={`${versions.length}|${project.status}`} onSaveVersion={exportVersion} saving={exporting} />
    </div>
  );
}
