// The language picker (Settings › Account). One setting shared with the Kentucky AI platform: the choice is saved on the
// Kentucky AI account (and cached on this computer), so the platform's pages follow it too. "Browser language" clears
// the choice. Every language in ../locales is offered; adding one there adds it here.
import { useState } from "react";
import { api } from "../api.js";
import { tx, appLanguage, languageName } from "../i18n/index.js";
import { LANGUAGES, chooseLanguage, savedLanguage } from "../i18n/load.js";

export default function LanguagePicker({ id = "ot-language", help = true, onPicked = null, wide = false }) {
  const [value, setValue] = useState(savedLanguage() || "");
  const [busy, setBusy] = useState(false);
  const here = appLanguage();
  async function pick(code) {
    setValue(code);
    setBusy(true);
    onPicked?.(code);
    await chooseLanguage(code, (c) => api.setAccountLanguage(c));
    setBusy(false);   // no reload: the language shown did not change
  }
  return (
    <div className="ot-field" data-testid="language-picker">
      <label className="ot-label" htmlFor={id}>{tx("Language")}</label>
      <select id={id} className="ot-input" value={value} disabled={busy} onChange={(e) => pick(e.target.value)} style={wide ? undefined : { maxWidth: 320 }}>
        <option value="">{tx("Browser language")}</option>
        {LANGUAGES.map((code) => {
          const own = languageName(code);
          const inHere = (() => { try { return new Intl.DisplayNames([here], { type: "language" }).of(code); } catch { return ""; } })();
          return <option key={code} value={code} lang={code}>{own}{inHere && inHere.toLowerCase() !== own.toLowerCase() ? ` — ${inHere}` : ""}</option>;
        })}
      </select>
      {help && <p className="ot-help">{tx("Shared with your Kentucky AI account: the app and the Kentucky AI platform use the same language. Measurements keep their units.")}</p>}
    </div>
  );
}
