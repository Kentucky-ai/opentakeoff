import { tx } from "../i18n/index.js";

// Settings › Account & AI "Signed in as": the person's name and email, the email once. An account with no name has
// its email as its name, and the row read "tester@… · tester@…" (roofing trade check against the local platform,
// 2026-11-21).
export function signedInAs(profile) {
  const name = String(profile?.name || "").trim();
  const email = String(profile?.email || "").trim();
  if (!name) return email || "—";
  if (!email || name.toLowerCase() === email.toLowerCase()) return name;
  return `${name} · ${email}`;
}

// Settings › Account & AI "Role": the company role Kentucky AI names (owner / admin / member, kentucky/security.py role_of) in
// the app's language. The raw value showed ("owner" in the French app, app e2e 2026-11-25); one this app does not know stays as sent.
export function companyRole(role) {
  const r = String(role || "").trim();
  const known = { owner: tx("Owner"), admin: tx("Admin"), member: tx("Member") };
  return known[r.toLowerCase()] || r || "—";
}
