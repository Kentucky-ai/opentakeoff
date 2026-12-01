import { Icon } from '../brand/icons.jsx';
import { askEstimatingAssistant } from '../lib/estimatingWorkspace.js';
import { tx } from '../i18n/index.js';

const tasks = {
  estimate: [tx('Explain this estimate'), 'Explain the current estimate, its rate sources, labor assumptions and unresolved inputs. Read current saved records.'],
  scope: [tx('Check scope against sources'), 'Check saved scope against its drawing and specification references. Identify unsupported or missing items within the sources you actually inspect. Cite exact sources and state unchecked coverage.'],
  docs: [tx('Ask about these documents'), 'Help me find the requirements for my active work package in the current project documents. Show exact citations, conditions, exceptions and reading gaps.'],
  rfis: [tx('Review open RFIs'), 'Review the open RFIs and their current cited evidence. Explain what each answer could change in this estimate. Suggest a precise question or next step; do not mark RFIs resolved without my answer.'],
  bid: [tx('Check proposal language'), 'Compare proposal inclusions, exclusions, addenda and open decisions against the current priced scope. Identify contradictions with exact record or source citations. Do not change the proposal.'],
  decisions: [tx('Explain open questions'), 'Explain the open questions, their cited sources, carried assumptions and potential estimate impact. Do not choose answers for me.'],
  rfq: [tx('Help prepare pricing requests'), 'Review the saved vendor requests against the measured scope and missing prices. Identify missing products, units or qualifications. Do not send any message.'],
};

export default function ProjectAssistantActions({ page }) {
  const task = tasks[page];
  if (!task || page === 'estimate') return null;
  return <div className="ew-context-action"><button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => askEstimatingAssistant(task[1], { page })}><Icon name="assistant" size={16} />{task[0]}</button></div>;
}
