// G-004 Import: the Library drop (components/library/LibraryDrop.jsx), the same one the Library's first visit offers.
// Price lists, quotes, invoices, old estimates and QuickBooks exports, any number and mix, a folder at a time; each is
// read, sorted into the company's trades and shown before anything is saved. After Accept, "Build your assemblies"
// opens the assembly builder right here (components/library/AssemblySetup.jsx); saving it makes the conditions, so the
// Conditions sheet is done too. The staged one-spreadsheet import (components/PriceListImport.jsx) stays one click
// away ("Map columns yourself") for a person who wants to map columns by hand.
//
// The page has ONE footer (e2e P1-2): Back, Skip for now while nothing is in, and the one next action.
import { useCallback, useRef, useState } from "react";
import PriceListImport from "../../components/PriceListImport.jsx";
import LibraryDrop, { useDropFlow } from "../../components/library/LibraryDrop.jsx";
import AssemblySetup from "../../components/library/AssemblySetup.jsx";
import { api } from "../../api.js";
import { Icon } from "../../brand/icons.jsx";
import { SetupSheet } from "./parts.jsx";
import { lastImport, refreshSetup, rememberImport, useSetup } from "./setupStore.js";
import { tx } from "../../i18n/index.js";

export default function ImportSheet({ flow }) {
  const open = useRef(null);
  const { settings } = useSetup(true);
  const currency = settings?.currency || "USD";
  const [mode, setMode] = useState("drop");          // drop | build | columns
  const [book, setBook] = useState(null);
  const [st, setSt] = useState({ busy: false, done: null });
  const [wiz, setWiz] = useState(null);              // the column wizard's footer: { step, back, note, primary }
  const reloadBook = useCallback(async () => { const next = await api.costbook(); setBook(next); refreshSetup(); return next; }, []);
  const drop = useDropFlow({ canEdit: true, reloadBook, reloadBatches: () => {} });
  const counts = flow.view?.counts || {};
  const setup = flow.mode === "setup";
  const build = () => reloadBook().catch(() => null).then(() => setMode("build"));

  const columns = mode === "columns";
  const committed = columns && (!!st.done || wiz?.step === "done");
  const onFirstStep = !columns || !wiz || wiz.step === "source";
  const priced = (counts.priced_items || 0) > 0 || committed || (columns && onFirstStep && !!(lastImport() && counts.priced_items));
  const back = columns
    ? (wiz?.back && wiz.step !== "source" ? wiz.back : () => { setMode("drop"); setWiz(null); })
    : setup && flow.prev("import") ? () => flow.go(flow.prev("import")) : null;
  const next = counts.conditions
    ? { label: tx("Next: labor rates"), onClick: () => (setup ? flow.done("import", { to: "labor" }) : flow.go("labor")) }
    : { label: tx("Next: conditions"), onClick: () => (setup ? flow.done("import", { to: "conditions" }) : flow.go("conditions")) };
  const primary = columns && !committed && wiz?.primary ? wiz.primary
    : priced ? next
    : columns ? { label: tx("Choose a file"), onClick: () => open.current?.() }
    : drop.phase === "idle" ? { label: tx("Choose a folder"), onClick: () => document.querySelector('[data-testid="lm-drop"] input[webkitdirectory]')?.click() }
    : null;     // reading or checking: the drop's own Accept is the next action
  const hint = columns ? wiz?.note || ""
    : counts.priced_items ? tx("{{priced_items}} priced items in your library", { priced_items: counts.priced_items }) : "";
  const foot = mode === "build" ? null : (
    <>
      {back ? <button type="button" className="ot-btn ot-btn-ghost setup-back" onClick={back} disabled={wiz?.busy}>
        <Icon name="chevronLeft" size={15} />{tx("Back")}</button> : <span />}
      <span className="setup-foot-hint" role="status">{hint}</span>
      <div className="setup-foot-go">
        {setup && onFirstStep && !priced && (columns || drop.phase === "idle") && <button type="button" className="ot-btn ot-btn-ghost" onClick={() => flow.skip("import")}>{tx("Skip for now")}</button>}
        {primary && <button type="button" className="ot-btn ot-btn-primary setup-next" data-guide="setup-next" onClick={primary.onClick} disabled={!!primary.disabled}>
          {primary.label}{priced && <Icon name="arrowRight" size={15} />}</button>}
      </div>
    </>
  );
  return (
    <SetupSheet flow={flow} id="import" foot={foot} wide
      lead={columns ? tx("One spreadsheet, column by column. You check every row before anything is saved.") : undefined}>
      {mode === "build" ? (
        <AssemblySetup book={book} currency={currency} onClose={() => setMode("drop")}
          onSaved={() => { refreshSetup(); return reloadBook().catch(() => null); }}
          onGo={(to) => { setMode("drop"); if (to === "conditions" || to === "assembly") flow.go(counts.conditions ? "labor" : "conditions"); }} />
      ) : columns ? (
        <PriceListImport openRef={open} onState={setSt} onFooter={setWiz}
          onCommitted={(previewId) => { rememberImport(previewId); refreshSetup(); }} />
      ) : (
        <>
          {drop.phase === "idle" && counts.priced_items > 0 && (
            <div className="lm-next setup-have" role="group" aria-label={tx("Next")}>
              <button type="button" data-primary={counts.conditions ? undefined : ""} data-testid="setup-build" onClick={build}>
                <b>{counts.conditions ? tx("Change your assemblies") : tx("Build your assemblies")}</b>
                {tx("{{priced_items}} priced items in your library", { priced_items: counts.priced_items })}</button>
            </div>
          )}
          <LibraryDrop flow={drop} layout="flow" currency={currency} onBuild={build}
            onWizard={() => setMode("columns")} onShowItems={() => drop.reset()} />
        </>
      )}
    </SetupSheet>
  );
}
