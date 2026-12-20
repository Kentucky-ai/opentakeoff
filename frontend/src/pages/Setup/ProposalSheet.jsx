// G-008 Proposal: the letterhead (logo, contact, address, phone, license), how long a proposal is valid, the warranty,
// terms, and the standard inclusions / exclusions — with exclusions a sub in each picked trade commonly states offered
// as suggestions (added only on a click). The preview is the proposal's head on the drafting grid, with a mark on what
// would print blank. The letterhead counts as done only with a logo AND an address (audit: "Ready" with neither).
import { useEffect, useRef, useState } from "react";
import { api } from "../../api.js";
import { StatusMark } from "../../components/set/index.js";
import { companyLogoChanged, companyNameChanged } from "../../lib/companyName.js";
import { logoDataUrl } from "../../lib/logo.js";
import { templateBlurb, templateName } from "../../lib/builtinNames.js";
import { exclusionSuggestions, previewDays, toLines, validDays } from "../../lib/setupModel.js";
import { useTradeCatalog } from "../../lib/tradeCatalog.js";
import { toast } from "../../lib/toast.js";
import { Field, SetupSheet, SheetFoot, SheetSkeleton, UnitInput, useSheetDraft } from "./parts.jsx";
import { saveSettings } from "./setupStore.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
// what the letterhead would print without, in the app's language ("a logo, an address, a phone" in English)
const GAP_WORDS = { logo: () => tx("a logo"), address: () => tx("an address"), phone: () => tx("a phone") };

const KEYS = ["company_logo", "company_contact", "company_email", "company_phone", "company_address", "company_license", "warranty_text", "terms_text"];
const fromSaved = (s) => ({
  ...Object.fromEntries(KEYS.map((k) => [k, s[k] || ""])),
  proposal_valid_days: s.proposal_valid_days == null ? "" : String(Math.round(s.proposal_valid_days)),
  standard_inclusions: (s.standard_inclusions || []).join("\n"), standard_exclusions: (s.standard_exclusions || []).join("\n"),
});

const DROPPED_FIELD = { standard_inclusions: "Inclusions", standard_exclusions: "Exclusions", warranty_text: "Warranty", terms_text: "Terms" };

export default function ProposalSheet({ flow }) {
  const s = flow.settings;
  const catalog = useTradeCatalog(api.trades);
  const [d, update, draft] = useSheetDraft("proposal", () => fromSaved(s || {}), !!s);
  const [fieldErrs, setFieldErrs] = useState({});   // the server's refusal, per field (settings.field_errors)
  const [busy, setBusy] = useState(false);
  const [reading, setReading] = useState(false);
  // what the old proposal's read left out as one job's (its tags, products, rooms, prices, alternates): shown for review,
  // added back only on a click (2026-11-05: one job's scope and bid breakdown were filled in as company language)
  const [dropped, setDropped] = useState(null);
  // the proposal FORMAT every bid starts from: the bid submittal form, the letterhead proposal, or the company's own
  // template (Library). One choice among several, never one company's layout forced on everyone.
  const [formats, setFormats] = useState(null);
  useEffect(() => {
    let live = true;
    api.libraryTemplates("proposal").then((r) => { if (live) setFormats(r.templates || []); }).catch(() => { if (live) setFormats([]); });
    return () => { live = false; };
  }, []);
  async function pickFormat(id) {
    try {
      await api.librarySetDefault("proposal", id);
      setFormats((rows) => (rows || []).map((t) => ({ ...t, default: t.id === id })));
      toast(tx("New proposals use this format. A project can still pick another on its Proposal tab."), { tone: "positive", key: "proposal-format" });
    } catch (e) { toast(e.message, { tone: "danger", key: "proposal-format" }); }
  }
  const logoRef = useRef(null);
  const fileRef = useRef(null);
  const trades = (s?.trades_in_scope || []).filter(Boolean);
  const suggestions = d ? exclusionSuggestions(trades, toLines(d.standard_exclusions)).slice(0, 10) : [];
  const set = (k) => (e) => update({ [k]: e.target.value });

  async function pickLogo(file) {
    if (!file) return;
    try { update({ company_logo: await logoDataUrl(file) }); } catch (e) { toast(e.message, { tone: "danger" }); }
  }
  async function readOld(file) {
    if (!file) return;
    setReading(true);
    try {
      const r = await api.setupImport(file);
      const p = r.proposal || {};
      const patch = {};
      if (p.standard_inclusions) patch.standard_inclusions = p.standard_inclusions.join("\n");
      if (p.standard_exclusions) patch.standard_exclusions = p.standard_exclusions.join("\n");
      for (const k of ["warranty_text", "terms_text"]) if (p[k]) patch[k] = p[k];
      if (p.proposal_valid_days != null) patch.proposal_valid_days = String(p.proposal_valid_days);
      update(patch);
      const left = Array.isArray(r.dropped) ? r.dropped : [];
      setDropped(left.length ? { file: r.file, items: left } : null);
      const n = Object.keys(patch).length;
      const why = left.length ? " " + tx("Left out {{length}} job-specific line{{v1}} (tags, products, rooms, prices): review them below.", { length: left.length, v1: left.length === 1 ? "" : "s" }) : "";
      toast(n ? tx("Filled {{n}} part{{v1}} from {{file}}. Check them, then save.{{why}}", { n, v1: n === 1 ? "" : "s", file: r.file, why }) : tx("{{file}} prints no company-wide Inclusions, Exclusions, Warranty or Terms.{{v1}}", { file: r.file, v1: why || " " + tx("Type your own.") }), { tone: n ? "positive" : "info" });
    } catch (e) { toast(e.message, { tone: "danger" }); }
    setReading(false);
  }
  async function save() {
    // a whole number of days from 1 to 365, named on the field (W10 g); the server holds the same rule
    const { days, error: daysError } = validDays(d.proposal_valid_days);
    if (daysError) { setFieldErrs((f) => ({ ...f, proposal_valid_days: daysError })); document.getElementById("g8-valid")?.focus(); return; }
    setBusy(true);
    try {
      const out = await saveSettings({ ...Object.fromEntries(KEYS.map((k) => [k, d[k] || ""])), ...(days != null ? { proposal_valid_days: days } : {}),
        standard_inclusions: toLines(d.standard_inclusions), standard_exclusions: toLines(d.standard_exclusions) });
      companyLogoChanged(out.company_logo); companyNameChanged(out.company_name);
      if (d.company_logo && out.company_logo !== d.company_logo) toast(tx("Saved, but the server did not accept that logo. Try a smaller PNG or SVG."), { tone: "warn" });
      draft.saved(d);   // settle only what this save sent: text typed while it ran stays unsaved (parts.jsx, lib/sheetDraft.js)
      await flow.done("proposal");
    } catch (e) {
      const fields = e?.detail?.fields;
      if (fields && typeof fields === "object") {
        setFieldErrs(fields);
        document.getElementById(fields.company_email ? "g8-email" : fields.proposal_valid_days ? "g8-valid" : "")?.focus();
      } else toast(e.message, { tone: "danger", key: "setup-save" });
    }
    setBusy(false);
  }

  const gaps = d ? [!d.company_logo && "logo", !d.company_address.trim() && "address", !d.company_phone.trim() && "phone"].filter(Boolean) : [];
  const preview = !d ? null : (
    <div className="proposal-preview set-grid">
      <div className="proposal-head">
        <div className="proposal-logo" data-missing={d.company_logo ? undefined : ""}>
          {d.company_logo ? <img src={d.company_logo} alt={tx("Your logo")} /> : <><StatusMark status="needs" decorative size="sm" /><span>{tx("Logo")}</span></>}
        </div>
        <div className="proposal-co">
          <b>{s?.company_name || tx("Your company")}</b>
          <span data-missing={d.company_address.trim() ? undefined : ""}>{d.company_address.trim() || tx("Address prints here")}</span>
          <span>{[d.company_phone, d.company_email].filter((x) => x.trim()).join(" · ") || <span data-missing="">{tx("Phone · email")}</span>}</span>
          {d.company_license.trim() && <span>{tx("License")}{" "}{d.company_license}</span>}
        </div>
      </div>
      <div className="proposal-rule" />
      <p className="proposal-cap"><Tx k={"Proposal · valid <0/> days"} c={[previewDays(d.proposal_valid_days, s?.proposal_valid_days) ?? "—"]} /></p>
      {/* every section that prints, in the proposal's order (e2e: only Exclusions showed) */}
      {[["Inclusions", toLines(d.standard_inclusions)], ["Exclusions", toLines(d.standard_exclusions)]].map(([cap, lines]) => lines.length > 0 && (
        <div key={cap} className="proposal-sec"><p className="proposal-cap">{cap}</p>
          <ul className="proposal-list">{lines.slice(0, 6).map((x) => <li key={x}>{x}</li>)}</ul>
          {lines.length > 6 && <p className="proposal-more"><Tx k={"and <0/> more"} c={[lines.length - 6]} /></p>}</div>))}
      {[["Warranty", d.warranty_text], ["Terms and conditions", d.terms_text]].map(([cap, text]) => String(text || "").trim() && (
        <div key={cap} className="proposal-sec"><p className="proposal-cap">{cap}</p><p className="proposal-text">{String(text).trim()}</p></div>))}
      {gaps.length > 0 && <p className="setup-note" role="status"><StatusMark status="needs" decorative size="sm" />{" "}{tx("Would print without")}{" "}{gaps.map((g) => GAP_WORDS[g]()).join(", ")}.</p>}
    </div>
  );
  return (
    <SetupSheet flow={flow} id="proposal" preview={preview} previewLabel={tx("What every proposal prints")}
      foot={<SheetFoot flow={flow} id="proposal" onSave={save} busy={busy} dirty={draft.dirty} onDiscard={draft.reset} />}>
      {!d ? <SheetSkeleton rows={6} /> : <>
        <h2 className="set-h">{tx("Letterhead")}</h2>
        <div className="setup-logo-row">
          <div className="setup-logo">{d.company_logo ? <img src={d.company_logo} alt={tx("Company logo")} /> : <span aria-hidden="true">{tx("Logo")}</span>}</div>
          <div className="setup-logo-actions">
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => logoRef.current?.click()}>{d.company_logo ? tx("Replace logo") : tx("Upload logo")}</button>
            {d.company_logo && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => update({ company_logo: "" })}>{tx("Remove")}</button>}
            <span className="setup-help">{tx("PNG, JPG, WebP or SVG. A wide or square mark both work.")}</span>
          </div>
          <input ref={logoRef} type="file" accept="image/png,image/jpeg,image/webp,image/svg+xml" hidden onChange={(e) => { pickLogo(e.target.files?.[0]); e.target.value = ""; }} />
        </div>
        <Field id="g8-address" label={tx("Address")}><input id="g8-address" className="ot-input" maxLength={300} value={d.company_address} onChange={set("company_address")} autoComplete="street-address" /></Field>
        <div className="setup-row-2">
          <Field id="g8-phone" label={tx("Phone")} optional><input id="g8-phone" className="ot-input" type="tel" value={d.company_phone} onChange={set("company_phone")} autoComplete="tel" /></Field>
          <Field id="g8-email" label={tx("Email")} optional error={fieldErrs.company_email ? tx(fieldErrs.company_email) : ""}><input id="g8-email" className="ot-input" type="email" value={d.company_email}
            onChange={(e) => { setFieldErrs((f) => ({ ...f, company_email: "" })); set("company_email")(e); }} autoComplete="email"
            aria-invalid={fieldErrs.company_email ? true : undefined} aria-describedby={fieldErrs.company_email ? "g8-email-err" : undefined} /></Field>
          <Field id="g8-contact" label={tx("Proposal contact")} optional help={tx("Who the GC should call.")}><input id="g8-contact" className="ot-input" value={d.company_contact} onChange={set("company_contact")} /></Field>
          <Field id="g8-license" label={tx("Contractor license")} optional><input id="g8-license" className="ot-input" value={d.company_license} onChange={set("company_license")} /></Field>
        </div>
        {formats && formats.length > 1 && <>
          <h2 className="set-h">{tx("Proposal format")}</h2>
          <div role="radiogroup" aria-label={tx("Proposal format")} className="setup-format-list">
            {formats.map((t) => (
              <label key={t.id} className="setup-format">
                <input type="radio" name="proposal-format" checked={!!t.default} onChange={() => pickFormat(t.id)} />
                <span><b>{templateName(t)}</b>{t.builtin && templateBlurb(t) ? <span className="setup-help"> {templateBlurb(t)}</span> : null}</span>
              </label>))}
          </div>
          <span className="setup-help">{tx("Your own layout: duplicate one in Library › Proposals and edit it; it appears here.")}</span>
        </>}
        <h2 className="set-h">{tx("Standard language")}</h2>
        <Field id="g8-valid" label={tx("Proposals are valid for")} help={tx("Used when a project has no expiration date of its own.")} error={fieldErrs.proposal_valid_days ? tx(fieldErrs.proposal_valid_days) : ""}>
          <UnitInput id="g8-valid" value={d.proposal_valid_days} onChange={(v) => { setFieldErrs((f) => ({ ...f, proposal_valid_days: "" })); update({ proposal_valid_days: v }); }}
            unit="days" step="1" min={1} max={365} width={160} error={fieldErrs.proposal_valid_days || undefined} />
        </Field>
        <div className="setup-row-2">
          <Field id="g8-incl" label={tx("Inclusions")} optional help={tx("One per line.")}><textarea id="g8-incl" className="ot-input" rows={4} value={d.standard_inclusions} onChange={set("standard_inclusions")} /></Field>
          <Field id="g8-excl" label={tx("Exclusions")} optional help={tx("One per line. The assistant reads these too.")}><textarea id="g8-excl" className="ot-input" rows={4} value={d.standard_exclusions} onChange={set("standard_exclusions")} /></Field>
        </div>
        {suggestions.length > 0 && <div className="setup-suggest">
          <span className="setup-label">{tx("Common exclusions for your trades")}</span>
          <div className="setup-suggest-chips">{suggestions.map((x) => (
            <button key={x.text} type="button" className="setup-suggest-chip" title={x.trade ? catalog.trades.find((t) => t.id === x.trade)?.label : tx("Any trade")}
              onClick={() => update({ standard_exclusions: [...toLines(d.standard_exclusions), x.text].join("\n") })}>+ {x.text}</button>))}</div>
        </div>}
        <Field id="g8-warranty" label={tx("Warranty")} optional><textarea id="g8-warranty" className="ot-input" rows={2} value={d.warranty_text} onChange={set("warranty_text")} /></Field>
        <Field id="g8-terms" label={tx("Terms and conditions")} optional help={tx("Printed at the end of every proposal, above the signature.")}><textarea id="g8-terms" className="ot-input" rows={3} value={d.terms_text} onChange={set("terms_text")} /></Field>
        <div className="setup-inline-action">
          <span>{tx("Have an old proposal? We fill in the company language it prints under Inclusions, Exclusions, Warranty and Terms, and list that job's own tags, products, rooms and prices apart for you to review. Nothing is saved until you save.")}</span>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => fileRef.current?.click()} disabled={reading}>{reading ? tx("Reading…") : tx("Read an old proposal")}</button>
          <input ref={fileRef} type="file" accept=".pdf,.docx,.xlsx" hidden onChange={(e) => { readOld(e.target.files?.[0]); e.target.value = ""; }} />
        </div>
        {dropped && dropped.items.length > 0 && <div className="setup-suggest" role="region" aria-label={tx("Left out as job-specific")}>
          <span className="setup-label"><Tx k={"Left out of your standard language: <0/> job-specific line<1/> from"} c={[dropped.items.length, dropped.items.length === 1 ? "" : "s"]} />{" "} {dropped.file}</span>
          <span className="setup-help">{tx("These name one job's finish tags, products, rooms, prices or alternates, so they are not filled in. Add one back only if it belongs on every proposal.")}</span>
          <ul className="proposal-list">{dropped.items.map((x, i) => (
            <li key={`${x.key}-${i}`}><b>{DROPPED_FIELD[x.key] || x.key}</b> · {x.text} <span className="setup-help">({x.why})</span>{" "}
              <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => {
                update({ [x.key]: [String(d[x.key] || "").trim(), x.text].filter(Boolean).join("\n") });
                setDropped((cur) => cur && { ...cur, items: cur.items.filter((_, j) => j !== i) });
              }}>{tx("Add back")}</button></li>))}</ul>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setDropped(null)}>{tx("Done reviewing")}</button>
        </div>}
      </>}
    </SetupSheet>
  );
}
