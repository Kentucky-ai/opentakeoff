// "Email me when I'm mentioned": one switch, saved the moment it flips.
// `mention_email` from GET /me/mention-email (written by POST /me/prefs) is true/false, or null when this tenant has no mention storage
// (no toggle is shown). The switch moves at once; a failed save puts it back and says why.
import { tx } from "../i18n/index.js";
export function mentionToggleState(prefs) {
  if (!prefs || prefs.mention_email == null) return { visible: false, on: false };
  return { visible: true, on: prefs.mention_email === true };
}

export async function flipMentionEmail(api, prefs, onChange) {
  const { visible, on } = mentionToggleState(prefs);
  if (!visible) return { prefs, error: "" };
  const next = !on;
  onChange?.({ ...prefs, mention_email: next });
  try {
    const saved = await api.saveMyPrefs({ mention_email: next });
    return { prefs: { mention_email: saved.mention_email }, error: "" };
  } catch (e) {
    return { prefs, error: e?.message || tx("Could not save") };
  }
}
