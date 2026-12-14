// G-004 Import: the staged price-list import (components/PriceListImport.jsx, the Library's own import and review
// dialog). Nothing is saved until Commit. After a commit the one next action is "Make conditions from these items".
//
// The wizard gets the sheet's full width (no help card beside it: its own step tabs say what happens, e2e P1-1), and the
// page has ONE footer (e2e P1-2): Back steps back through the wizard and, on its first step, to the sheet before; the
// one teal primary follows the wizard (Choose a file → Check the rows → See the dry run → Commit import) and, once
// committed, is "Make conditions from these items". "Nothing is saved until you commit" is said once, in the lead.
import { useRef, useState } from "react";
import PriceListImport from "../../components/PriceListImport.jsx";
import { Icon } from "../../brand/icons.jsx";
import { SetupSheet } from "./parts.jsx";
import { lastImport, refreshSetup, rememberImport } from "./setupStore.js";
import { tx } from "../../i18n/index.js";

export default function ImportSheet({ flow }) {
  const open = useRef(null);
  const [st, setSt] = useState({ busy: false, done: null });
  const [wiz, setWiz] = useState(null);   // the wizard's footer: { step, back, note, primary }
  const counts = flow.view?.counts || {};
  const committed = !!st.done || wiz?.step === "done";
  const onFirstStep = !wiz || wiz.step === "source";
  // a list imported earlier (this session) still offers its next step until another file is opened
  const imported = committed || (onFirstStep && !!(lastImport() && counts.priced_items));
  const setup = flow.mode === "setup";
  const back = wiz?.back || (setup && flow.prev("import") ? () => flow.go(flow.prev("import")) : null);
  const primary = imported
    ? { label: tx("Make conditions from these items"), onClick: () => (setup ? flow.done("import", { to: "conditions" }) : flow.go("conditions")) }
    : wiz?.primary || { label: tx("Choose a file"), onClick: () => open.current?.() };
  const hint = imported && !committed ? tx("{{priced_items}} priced items already in your library", { priced_items: counts.priced_items }) : wiz?.note || "";
  const foot = (
    <>
      {back ? <button type="button" className="ot-btn ot-btn-ghost setup-back" onClick={back} disabled={wiz?.busy}>
        <Icon name="chevronLeft" size={15} />{tx("Back")}</button> : <span />}
      <span className="setup-foot-hint" role="status">{hint}</span>
      <div className="setup-foot-go">
        {setup && onFirstStep && !imported && <button type="button" className="ot-btn ot-btn-ghost" onClick={() => flow.skip("import")}>{tx("Skip for now")}</button>}
        <button type="button" className="ot-btn ot-btn-primary setup-next" data-guide="setup-next" onClick={primary.onClick} disabled={!!primary.disabled}>
          {primary.label}{imported && <Icon name="arrowRight" size={15} />}</button>
      </div>
    </>
  );
  return (
    <SetupSheet flow={flow} id="import" foot={foot} wide>
      <PriceListImport openRef={open} onState={setSt} onFooter={setWiz}
        onCommitted={(previewId) => { rememberImport(previewId); refreshSetup(); }} />
    </SetupSheet>
  );
}
