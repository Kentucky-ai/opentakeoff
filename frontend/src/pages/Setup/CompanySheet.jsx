// G-001 Company: the name and the region (which sets currency, units and how tax reads). Contact details and the logo
// wait for the Proposal sheet ("logo later"). The preview is the title block filling in as it is typed, and the
// honest state of the services an admin cannot set from here (AI, email).
import { useRef, useState } from "react";
import { TitleBlock } from "../../components/set/index.js";
import { regionById, regionPatch, REGIONS } from "../../lib/setupModel.js";
import { companyNameChanged } from "../../lib/companyName.js";
import { toast } from "../../lib/toast.js";
import { Field, SetupSheet, SheetFoot, SheetSkeleton, useSheetDraft } from "./parts.jsx";
import { saveSettings } from "./setupStore.js";
import ServicesStatus from "./ServicesStatus.jsx";
import { tx } from "../../i18n/index.js";

const fromSaved = (s) => ({ company_name: s.company_name || "", company_region: s.company_region || "", currency: s.currency || "" });

export default function CompanySheet({ flow }) {
  const s = flow.settings;
  const [d, update, draft] = useSheetDraft("company", () => fromSaved(s || {}), !!s);
  const [busy, setBusy] = useState(false);
  const [errs, setErrs] = useState({});
  const nameRef = useRef(null);
  const region = regionById(d?.company_region);

  async function save() {
    const e = {};
    if (!String(d.company_name || "").trim()) e.name = tx("Enter your company name.");
    if (!d.company_region) e.region = tx("Choose where you work: it sets your currency and units.");
    if (d.company_region === "other" && !/^[A-Za-z]{3}$/.test(String(d.currency || "").trim())) e.currency = tx("Enter a three-letter currency code, for example CHF.");
    setErrs(e);
    if (Object.keys(e).length) { (e.name ? nameRef.current : document.getElementById(e.region ? "g1-region-us" : "g1-currency"))?.focus(); return; }
    setBusy(true);
    const sent = d;   // what this save sends: text typed while it is in flight is kept, never replaced (parts.jsx)
    try {
      const out = await saveSettings({ company_name: d.company_name.trim(), ...regionPatch(d.company_region, d.currency) });
      companyNameChanged(out.company_name);
      draft.saved(sent);
      await flow.done("company");
    } catch (err) { toast(err.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }

  const preview = (
    <div className="setup-preview-stack">
      <TitleBlock label={tx("Your title block")} density="compact" cells={[
        { label: tx("Company"), value: d?.company_name?.trim() || tx("Your company's name"), tone: d?.company_name?.trim() ? undefined : "muted", lead: true },
        { label: tx("Region"), value: region?.label || tx("Choose where you work"), tone: region ? undefined : "muted" },
        { label: tx("Currency"), value: region ? (region.currency || String(d?.currency || "").toUpperCase() || tx("Type it below")) : tx("From your region"), tone: region ? undefined : "muted" },
        { label: tx("Units"), value: region ? (region.units === "metric" ? tx("Metric (m, m²)") : tx("Imperial (ft, SF)")) : tx("From your region"), tone: region ? undefined : "muted" },
        { label: tx("Tax"), value: region?.tax || tx("From your region"), tone: region ? undefined : "muted" },
      ]} />
      {/* a picture of the title block, not a form: people clicked it to type in it */}
      <p className="setup-note">{tx("This is a preview. Type your name and pick your region on the left; it fills in as you go.")}</p>
      {region && <p className="setup-note">{region.taxNote}</p>}
      <ServicesStatus />
    </div>
  );
  return (
    <SetupSheet flow={flow} id="company" preview={preview} previewLabel={tx("Live preview")}
      foot={<SheetFoot flow={flow} id="company" onSave={save} busy={busy} canSkip={false} dirty={draft.dirty} onDiscard={draft.reset}
        label={flow.mode === "setup" ? tx("Save and continue") : tx("Save")} />}>
      {!d ? <SheetSkeleton /> : <>
        <Field id="g1-name" label={tx("Company name")} error={errs.name}>
          <input id="g1-name" data-guide="setup-company-name" data-filled={String(d.company_name || "").trim() ? "" : undefined} ref={nameRef} className="ot-input setup-input-lg" value={d.company_name} autoComplete="organization" maxLength={120}
            autoFocus={flow.mode === "setup"} onChange={(e) => { update({ company_name: e.target.value }); setErrs((x) => ({ ...x, name: "" })); }}
            aria-invalid={!!errs.name || undefined} aria-describedby={errs.name ? "g1-name-err" : undefined} />
        </Field>
        <fieldset className="setup-fieldset">
          <legend className="setup-label">{tx("Where you work")}</legend>
          <div className="setup-regions" data-guide="setup-region" role="radiogroup" aria-describedby={errs.region ? "g1-region-err" : undefined}>
            {REGIONS.map((r) => (
              <label key={r.id} className="setup-region" data-on={d.company_region === r.id ? "" : undefined}>
                <input type="radio" id={`g1-region-${r.id}`} name="g1-region" value={r.id} checked={d.company_region === r.id}
                  onChange={() => { update({ company_region: r.id }); setErrs((x) => ({ ...x, region: "" })); }} />
                <span className="setup-region-name">{r.label}</span>
                <span className="setup-region-meta">{r.currency || tx("Your currency")} · {r.units === "metric" ? "metric" : "imperial"}</span>
              </label>
            ))}
          </div>
          {errs.region && <p className="setup-error" id="g1-region-err" role="alert">{errs.region}</p>}
        </fieldset>
        {d.company_region === "other" && (
          <Field id="g1-currency" label={tx("Currency code")} error={errs.currency} help={tx("Three letters, for example CHF or SGD. New projects price in it; amounts are never converted.")}>
            <input id="g1-currency" className="ot-input setup-input-code" maxLength={3} value={d.currency}
              onChange={(e) => { update({ currency: e.target.value.toUpperCase() }); setErrs((x) => ({ ...x, currency: "" })); }} aria-invalid={!!errs.currency || undefined} />
          </Field>
        )}
      </>}
    </SetupSheet>
  );
}
