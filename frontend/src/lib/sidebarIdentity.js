// One company and one person in the sidebar (founder test 2026-11-25). Signed in to Kentucky AI, the app showed three
// identities: the workspace's company ("Pat's Space · Company settings"), the account chip ("Acme Builders · Pat
// Example") and the local seat ("Local estimator · Admin"). Signed in, the company is the account's company and the
// person is the account's person; signed out, the local look stays as it was.
//
// Pure functions: the Shell renders what sidebarPerson() returns and saves what companyToAdopt() returns.

// The names a workspace has before anyone chose one: unset, the sidebar's own ask, the product's stand-in, and the
// "<first name>'s Space" style names a personal workspace is given (also "… Workspace", "… Company", "… Team",
// "… Organization"). A name the person typed that is none of these is theirs, and is never replaced.
const DEFAULT_NAMES = new Set(["", "name your company", "my company", "your company", "my workspace", "opentakeoff workspace",
  "opentakeoff", "opentakeoff premium workspace", "local workspace", "workspace", "company"]);
const POSSESSIVE_DEFAULT = /^[^\s].{0,60}?['’‘`]s?\s+(space|workspace|company|team|organi[sz]ation|org)$/i;

export function isDefaultCompanyName(name) {
  const n = String(name ?? "").replace(/\s+/g, " ").trim();
  if (DEFAULT_NAMES.has(n.toLowerCase())) return true;
  return POSSESSIVE_DEFAULT.test(n);
}

// The account is "inside" while signed in, and while offline with the last known profile (the app keeps working).
export function accountInside(account) {
  return !!account && (account.state === "signed_in" || account.state === "offline") && !!account.profile;
}

/** The Kentucky AI company name to give the workspace, or "" to leave it: only while the account is signed in, only when
 *  the account names a company, and only over a default name (never over one the person set). */
export function companyToAdopt(currentName, account) {
  if (!account || account.state !== "signed_in") return "";
  const company = String(account.profile?.company || "").replace(/\s+/g, " ").trim().slice(0, 80);
  if (!company || currentName == null) return "";   // null: the setting has not answered yet
  if (company === String(currentName).trim()) return "";
  return isDefaultCompanyName(currentName) ? company : "";
}

const LOCAL_DEFAULT_PERSON = /^local estimator$/i;
/** Whether `name` is the local seat's stand-in ("Local estimator", backend/local_mode.py): the sidebar says it in the
 *  person's language (retest I4). */
export const isLocalStandIn = (name) => LOCAL_DEFAULT_PERSON.test(String(name ?? "").trim());

/** The one person row: {name, role, company, account} where `role` is a ROLE key or a Kentucky AI role word and `account`
 *  says the row is the Kentucky AI account (it carries the signed-in dot and the account's menu). Signed in, the account's
 *  name and company role replace the local seat's stand-in ("Local estimator · Admin"); a local seat someone named on
 *  purpose (OTP_LOCAL_USER_NAME) keeps its name, with the account's role. Signed out: the local seat as it is. */
export function sidebarPerson(localUser, account, savedCompany = "") {
  const local = { name: String(localUser?.name || ""), role: localUser?.role || "", kaRole: "", company: "", account: false, state: "" };
  if (!accountInside(account)) return local;
  const p = account.profile || {};
  const accountName = String(p.name || p.email || "").trim();
  const keepLocal = local.name && !LOCAL_DEFAULT_PERSON.test(local.name.trim());
  return { name: keepLocal ? local.name : accountName || local.name, role: local.role, kaRole: String(p.role || ""),
    company: shownCompany(savedCompany, account), account: true, state: account.state };
}

/** The company the sidebar names: the workspace's saved company name (Settings) once the person set one, else the
 *  Kentucky AI account's company. Live e2e: after a rename in Settings the footer kept the sign-in's old name. */
export function shownCompany(savedCompany, account) {
  const saved = String(savedCompany ?? "").replace(/\s+/g, " ").trim();
  if (saved && !isDefaultCompanyName(saved)) return saved;
  return String(account?.profile?.company || "");
}
