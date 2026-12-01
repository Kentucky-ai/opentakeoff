import { useRef, useState } from "react";
import { assistantApi } from "./assistantApi.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

// Only the server's saved turn supplies evidence. Chat text is never a confirmation.
export default function SpecInstructionCard({ projectId, conversationId, turn, busy, onContinue }) {
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState(null);
  const [saved, setSaved] = useState(null);
  const [text, setText] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const operation = useRef(null);
  const revocation = useRef(null);
  const packet = turn.specificationEvidence;
  if (!projectId || !conversationId || (packet && packet.project_id !== projectId)) return null;
  const load = async () => {
    setOpen(true); setPending(true); setError("");
    try {
      if (turn.confirmedSpecInstructionId) {
        setSaved(await assistantApi.specInstruction(projectId, turn.confirmedSpecInstructionId));
      } else {
        setPreview(await assistantApi.specInstructionPreview(projectId, conversationId, turn.id));
      }
    } catch (e) { setError(e.message); }
    finally { setPending(false); }
  };
  const confirm = async () => {
    if (!text.trim() || !preview) return;
    setPending(true); setError("");
    if (operation.current?.text !== text) operation.current = { text, id: crypto.randomUUID() };
    try {
      setSaved(await assistantApi.confirmSpecInstruction(projectId, {
        conversation_id: conversationId, turn_id: turn.id, evidence_id: preview.evidence_id,
        instruction: text, operation_id: operation.current.id,
      }));
    } catch (e) { setError(e.message); }
    finally { setPending(false); }
  };
  const revoke = async () => {
    setPending(true); setError("");
    revocation.current ||= crypto.randomUUID();
    try {
      setSaved(await assistantApi.revokeSpecInstruction(projectId, saved.id, {
        base_revision: saved.revision, operation_id: revocation.current,
      }));
    } catch (e) { setError(e.message); }
    finally { setPending(false); }
  };
  const canContinue = saved?.state === "confirmed" && saved.can_use !== false;
  return <section className="as-job as-spec-instruction" aria-label={tx("Specification instruction")}>
    <div className="as-job-body">
      <strong>{saved ? tx("Project instruction") : tx("Use these specification passages")}</strong>
      {!open && <p><button type="button" className="as-btn as-btn-quiet" disabled={busy} onClick={load}>
        {turn.confirmedSpecInstructionId ? tx("View saved instruction") : tx("Review and give an instruction")}
      </button></p>}
      {open && <>
        {pending && !preview && !saved && <p>{tx("Loading the current source evidence…")}</p>}
        {(saved?.spans || preview?.spans || []).map((span, i) => <blockquote key={i}>
          <p style={{ whiteSpace: "pre-wrap" }}>{span.quote}</p>
          <a href={span.source_url} target="_blank" rel="noopener noreferrer">{span.source_name}{" "}{tx("· PDF page")}{" "}{span.page_ordinals.join(", ")}</a>
        </blockquote>)}
        {(saved?.warnings || preview?.warnings || []).length > 0 && <details>
          <summary>{tx("Source limitations")}</summary>
          <ul>{(saved?.warnings || preview.warnings).map(w => <li key={w}>{w}</li>)}</ul>
        </details>}
        {!saved && preview && <>
          <p><Tx k={"Record what you want the agent to do for <0/>. This instruction and its cited passages will be saved to the project."} c={[preview.work_package_label]} /></p>
          <label>{tx("Your instruction")}<textarea value={text} maxLength={2000} rows={3} disabled={pending || busy}
            onChange={e => setText(e.target.value)} placeholder={tx("Describe how you want to proceed with these requirements.")} /></label>
          <p>{tx("Saving an instruction does not change the estimate. Subsequent actions keep their normal review requirements.")}</p>
          <button type="button" className="as-btn" disabled={pending || busy || !text.trim()} onClick={confirm}>{tx("Confirm project instruction")}</button>
        </>}
        {saved && <>
          <p style={{ whiteSpace: "pre-wrap" }}>{saved.instruction}</p>
          <p>{canContinue ? tx("Saved with its source citations.") : saved.state === "revoked" ? tx("Revoked. The agent cannot use this instruction.") : saved.state === "confirmed" ? tx("Select this instruction’s work package before continuing.") : tx("Source or scope changed. Review the current evidence and save a new instruction.")}</p>
          {canContinue && <button type="button" className="as-btn" disabled={busy || pending}
            onClick={() => onContinue({ text: saved.instruction, confirmedSpecInstructionId: saved.id })}>{tx("Continue with this instruction")}</button>}
          {saved.state !== "revoked" && <button type="button" className="as-btn as-btn-quiet" disabled={busy || pending} onClick={revoke}>{tx("Revoke instruction")}</button>}
        </>}
        {error && <><p role="alert">{error}</p><button type="button" className="as-btn as-btn-quiet" disabled={busy || pending} onClick={load}>{tx("Reload current evidence")}</button></>}
      </>}
    </div>
  </section>;
}
