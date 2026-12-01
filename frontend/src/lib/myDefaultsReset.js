// Reset my settings to defaults — the open-source app's "Reset profile to defaults" (lib/profile.js
// resetProfileDefaults), scoped to what is the person's own in Premium. The open-source app keeps everything in one
// browser, so its reset empties the condition templates, material library, stamps and assemblies too; in Premium those
// are the company's shared libraries (Library), so they stay, and the reset touches only the person's own setup:
//   • the Report tab's saved templates, its theme, its column choices and grouping (this browser, as in the open source)
//   • my default waste (server; my new conditions then take the company default)
// Project takeoffs are never touched.
import { overwriteTemplates } from "./osreport/reportTemplates.js";
import { clearActiveTheme } from "./osreport/reportTheme.js";
import { saveColPrefs, saveGroupBy } from "./osreport/reportColumns.js";

/** What the reset clears, for the confirm dialog. */
export const RESET_SCOPE = [
  "your saved report templates, report theme, columns and grouping (this browser)",
  "your own default waste (your new conditions take the company default)",
];

/** Clear the person's own settings. `api` needs saveMyPrefs. Resolves {waste: true|false} (false: the server one could
 *  not be cleared, e.g. an agent seat); the browser settings are always cleared. */
export async function resetMyDefaults(api) {
  overwriteTemplates([]);
  clearActiveTheme();
  saveColPrefs({});
  saveGroupBy("");
  try { await api.saveMyPrefs({ default_waste_pct: null }); return { waste: true }; }
  catch { return { waste: false }; }
}
