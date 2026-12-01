// /approvals/:projectId/:approvalId — the review link an MCP-connected agent hands the person (backend mcp_api.py,
// state "awaiting_approval"). The same server-owned approval card the in-app Assistant shows: only this person's own
// signed-in decision authorizes the change; the agent then calls its tool again with the approval id.
import { useState } from "react";
import { Link, useParams } from "react-router";
import ApprovalCard from "../components/assistant/ApprovalCard.jsx";
import { tx } from "../i18n/index.js";

// what the heading says follows the approval's real state: after a decision "nothing has changed yet" is untrue
const LEDE = {
  pending: "Nothing has changed yet. Check the exact change below, then approve or decline it.",
  approved: "You approved this change. Check the result below.",
  committed: "You approved this change and it is saved. The details are below.",
  declined: "You declined this change. Nothing was changed.",
};

export default function AgentApproval() {
  const { projectId, approvalId } = useParams();
  const [note, setNote] = useState("");
  const [state, setState] = useState("");
  const link = { kind: "approval", project_id: projectId, approval_id: approvalId };
  return (
    <div className="pf-narrow" style={{ padding: 24, display: "flex", flexDirection: "column", gap: 16 }} data-testid="agent-approval">
      <div>
        <h1 style={{ margin: 0 }}>{tx("Your AI agent asks for your approval")}</h1>
        <p className="ot-help" style={{ margin: "6px 0 0" }} data-testid="agent-approval-lede">{LEDE[state] || LEDE.pending}
          {" "}{tx("Your own agent (connected under Settings → Account & AI) asked for it.")}</p>
      </div>
      <ApprovalCard link={link} busy={false} onSettled={() => {}} onRecord={(r) => setState(r?.state || "")}
        onContinue={({ approvalId: id }) => setNote(tx("Approved. Tell your agent to go ahead: it calls the same tool again with approval_id {{v1}}.", { v1: id || approvalId }))} />
      {note && <p data-testid="agent-approval-next" style={{ margin: 0 }}>{note}</p>}
      <p className="ot-help" style={{ margin: 0 }}><Link to={`/projects/${encodeURIComponent(projectId)}`}>{tx("Open the project")}</Link></p>
    </div>
  );
}
