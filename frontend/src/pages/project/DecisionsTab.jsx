// Questions (renamed from Decisions, redesign v2 §4): the calls the documents leave open, each moving Open → Sent (as an
// RFI to the GC) → Answered → Resolved (every line it touches reviewed after the answer). An answer flags the estimate
// lines it touches (△ on the Estimate, "Check the lines" here). The RFIs to the GC live here too.
// One layer (2026-10-31): a segmented control Questions · RFIs (the Documents views' control) with the open view's
// tools at the right; the questions are one line each and open in place.
import { useEffect, useState } from "react";
import DecisionsPanel from "../../components/DecisionsPanel.jsx";
import { QUESTION_STAGES, questionStage } from "../../lib/projectWorkspace.js";
import { personRfis } from "../../lib/projectNav.js";
import RfisTab, { RfiTools } from "./RfisTab.jsx";
import { EmptySheet } from "./Workspace.jsx";
import { Icon } from "../../brand/icons.jsx";
import { tx } from "../../i18n/index.js";

const viewOf = (section) => (String(section || "").split("/")[0] === "rfis" ? "rfis" : "questions");

export default function QuestionsStage({ api, id, model, onSendAsRfi, lines = [], questions = [], onQuestionsChanged, rfis, onGo, project, section, navTick }) {
  const [stage, setStage] = useState("");
  const [view, setView] = useState(() => viewOf(section));
  // Add a question: the empty list's placeholder opens the form, and once there are questions the view's tools do (W12c:
  // the placeholder was the only way in, so a second question could not be added)
  const [adding, setAdding] = useState(false);
  useEffect(() => { if (section) setView(viewOf(section)); }, [section, navTick]);
  const allRfis = model?.rfis || [];
  const counts = Object.fromEntries(QUESTION_STAGES.map(([k]) => [k, 0]));
  for (const q of questions) counts[questionStage(q, { rfis: allRfis, lines })] += 1;
  // RFIs are a bidding tool for every project, a manual takeoff with no parsed documents included: the RFI view works on
  // an empty list, and the first RFI you raise creates the project's estimate model (backend _model_or_blank)
  const rfiModel = model || { rfis: [], scope_items: [] };
  const rfiCount = personRfis(rfiModel).length;
  const views = [["questions", "Questions", questions.length || null], ["rfis", "RFIs", rfiCount || null]];
  return (
    <div className="pw-questions ds">
      <div className="ds-bar">
        <div className="ds-views" role="tablist" aria-label={tx("Questions")}>
          {views.map(([k, label, n]) => <button key={k} type="button" role="tab" aria-selected={view === k} className="ds-view" onClick={() => setView(k)}>{label}{n != null && <span>{n}</span>}</button>)}
        </div>
        <div className="ds-tools">
          {view === "questions" && questions.length > 0 && <>
            <select className="ot-input ot-input-sm qn-stage-pick" aria-label={tx("Show questions")} value={stage} onChange={(e) => setStage(e.target.value)}>
              <option value="">{tx("Every stage ·")}{" "}{questions.length}</option>
              {QUESTION_STAGES.map(([k, label]) => <option key={k} value={k} disabled={!counts[k]}>{label} · {counts[k]}</option>)}
            </select>
            <a className="ot-btn ot-btn-sm" href={api.questionsMarkdownUrl(id)} title={tx("Every question with its options and answer, as a Markdown list")}>{tx("Download list")}</a>
            {model && <button type="button" className="ot-btn ot-btn-sm" aria-expanded={adding} onClick={() => setAdding((v) => !v)}>{adding ? tx("Cancel") : <><Icon name="plus" size={15} />{tx("Add a question")}</>}</button>}
          </>}
          {view === "rfis" && <RfiTools {...rfis} model={rfiModel} />}
        </div>
      </div>
      <div hidden={view !== "questions"} data-section="list" data-tour="questions-list">
        {model ? <DecisionsPanel key={id} projectId={id} client={api} modelRevision={model?.rev} onSendAsRfi={onSendAsRfi} openRfis={() => onGo("questions", "rfis")}
          lines={lines} rfis={allRfis} onGo={onGo} onChanged={() => onQuestionsChanged?.()} stageFilter={stage} adding={adding} onAdding={setAdding} />
          : <EmptySheet title={tx("No questions yet")}>{tx("They come from reading the documents.")}</EmptySheet>}
      </div>
      <div hidden={view !== "rfis"} data-section="rfis">
        <RfisTab {...rfis} model={rfiModel} project={project} openDecision={(qid) => onGo("questions", `q/${qid}`)} />
      </div>
    </div>
  );
}
