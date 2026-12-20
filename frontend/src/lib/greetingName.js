// The first name a page may greet the person with. The local seat's stand-in name ("Local estimator", backend
// local_mode.DEFAULT_USER_NAME) is a role label, not a person: greeting "Local, start your first project" read as a
// bug on every fresh install, so a placeholder or empty name gives no greeting at all. Nor does an email address: a
// Kentucky AI account with no name on its profile stands in its email for the name (lib/sidebarIdentity.js), and the
// empty Projects page greeted "pat@example.com, start your first project" (live test 2026-12-15).
const PLACEHOLDER_NAMES = new Set(["local estimator", "local user", "local"]);

export function greetingName(name) {
  const full = String(name || "").trim().replace(/\s+/g, " ");
  if (!full || PLACEHOLDER_NAMES.has(full.toLowerCase()) || full.includes("@")) return "";
  return full.split(" ")[0];
}
