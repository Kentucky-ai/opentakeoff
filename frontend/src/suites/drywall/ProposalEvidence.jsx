import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
export default function ProposalEvidence({ shape }) {
  const proposal = shape?.origin?.drywall_proposal;
  if (!proposal || shape.origin.reviewed !== false) return null;
  return <section aria-label={tx("Proposed wall review")} style={{ border: "1px solid var(--ink-faint)", padding: 8, marginTop: 8 }}>
    <strong>{tx("Proposed wall run")}</strong>
    <p>{proposal.wall_type} · {proposal.height_ft} {" "}<Tx k={"ft high · <0/> sides · <1/> board layers"} c={[proposal.sides, proposal.layers]} /></p>
    <p>{tx("Check the wall type, run extent, openings, height changes, excluded scope and assembly completeness before accepting. The quantity check does not verify these decisions.")}</p>
    {Object.entries(proposal.input_citations || {}).map(([name, refs]) => <div key={name}>
      {name.replaceAll("_", " ")}: {refs.map(ref => `${ref.sheet_id || ref.file}${ref.page ? " " + tx("· page {{page}}", { page: ref.page }) : ""}`).join("; ")}
    </div>)}
  </section>;
}
