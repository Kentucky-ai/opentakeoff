// The Kentucky AI account in the sidebar footer: who is signed in and the company, or "Sign in with Kentucky AI".
// A click opens Settings › Account & AI (signed in) or starts the sign-in in the system browser (signed out).
import { useNavigate } from "react-router";
import { Icon } from "../brand/icons.jsx";
import { startSignIn, useAccount } from "../lib/account.js";
import { useCompanyName } from "../lib/companyName.js";
import { shownCompany } from "../lib/sidebarIdentity.js";
import "../styles/account.css";
import { tx } from "../i18n/index.js";

const SUB = { signed_in: null, offline: "Offline · last known", not_allowed: "Can't use this app yet", signed_out: "Not signed in" };

export default function AccountChip({ rail }) {
  const a = useAccount();
  const savedCompany = useCompanyName();   // the company named in Settings wins over the sign-in's
  const nav = useNavigate();
  if (!a.loaded || !a.available) return null;
  const inside = a.state === "signed_in" || a.state === "offline";
  const title = inside ? (shownCompany(savedCompany, a) || a.profile?.name || "Kentucky AI") : tx("Sign in with Kentucky AI");
  const sub = inside ? (a.state === "offline" ? SUB.offline : a.profile?.name || "Kentucky AI") : SUB[a.state] || SUB.signed_out;
  const onClick = () => (inside || a.state === "not_allowed" ? nav("/library#account-ai") : startSignIn().catch(() => nav("/library#account-ai")));
  return (
    <button type="button" className={`ka-chip ph-mask${rail ? " is-rail" : ""}`} data-state={a.state} data-testid="account-chip" onClick={onClick}
      title={rail ? `${title} — ${sub}` : inside ? tx("Kentucky AI account") : tx("Sign in to use your company's Kentucky AI extensions")}
      aria-label={tx("Kentucky AI account: {{title}}, {{sub}}", { title, sub })}>
      <span className="ka-dot" aria-hidden="true" />
      {!rail && <span className="ka-chip-text"><b>{title}</b><span>{sub}</span></span>}
      {rail && <Icon name="sparkle" size={14} />}
    </button>
  );
}
