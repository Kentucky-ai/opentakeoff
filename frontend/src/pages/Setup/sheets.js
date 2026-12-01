// The setup sheet components by sheet id (lib/setupModel.js SHEETS). The same components render in the first-run
// flow (SetupFlow, flow.mode "setup") and in Settings › Company (CompanyArea, flow.mode "company").
import CompanySheet from "./CompanySheet.jsx";
import TradesSheet from "./TradesSheet.jsx";
import CostDataSheet from "./CostDataSheet.jsx";
import ImportSheet from "./ImportSheet.jsx";
import ConditionsSheet from "./ConditionsSheet.jsx";
import LaborSheet from "./LaborSheet.jsx";
import MarkupsSheet from "./MarkupsSheet.jsx";
import ProposalSheet from "./ProposalSheet.jsx";
import TeamSheet from "./TeamSheet.jsx";
import FirstBidSheet from "./FirstBidSheet.jsx";

export const SHEET_COMPONENTS = {
  company: CompanySheet, trades: TradesSheet, cost_data: CostDataSheet, import: ImportSheet, conditions: ConditionsSheet,
  labor: LaborSheet, markups: MarkupsSheet, proposal: ProposalSheet, team: TeamSheet, first_bid: FirstBidSheet,
};
