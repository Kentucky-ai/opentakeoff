// What the Inbox summary and the mailbox settings say about automatic job mail. Job-mail ingestion (filing mail to
// its job, auto-import of bid invites) is a paid Kentucky AI feature: while it is not added, nothing is filed on its
// own, so the page must not say "On" or "coming into the Inbox now". Label / folder mode and reading stay free.
import { tx } from "../i18n/index.js";

/** The Auto-import cell of the Inbox summary. `paid` = { loaded, added } from usePaidFeatures (mail_ingestion). */
export function autoImportCell(auto, paid = {}) {
  if (paid.loaded && !paid.added) return { value: tx("Off"), tone: "muted", note: tx("sign in to Kentucky AI") };
  const value = auto === "on" ? tx("On") : auto === "off" ? tx("Off") : auto === "actions_off" ? tx("Inbox actions off") : "—";
  return { value, tone: auto === "on" ? "accent" : "muted", note: auto === "on" ? tx("invites become projects") : tx("invites wait for you") };
}

/** Whether the Inbox summary shows the mail it has rather than "No mail yet / Not set up": a connected mailbox, any message
 *  listed (or counted), or job-mail ingestion added (app e2e 2026-11-25: the header said "No mail yet" over a list of messages). */
export function inboxHasMail({ connected = false, messages = 0, total = 0, ingestion = false } = {}) {
  return Boolean(connected || messages > 0 || total > 0 || ingestion);
}

/** The line shown when the person comes back from a provider's consent page connected. */
export function connectedNotice(paid = {}) {
  return paid.loaded && !paid.added
    ? tx("Mailbox connected. Sign in to Kentucky AI and job mail is read and filed on its own (it costs only the AI use), or choose \"Only mail in one label or folder\" to bring in a label's mail.")
    : tx("Mailbox connected. Job mail from the last two weeks is coming into the Inbox now.");
}
