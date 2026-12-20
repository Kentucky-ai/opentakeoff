// The services a company admin cannot fully set up from these sheets, stated honestly with the next step that works
// (UX audit area 1 #14/#15: AI and email were dead ends discovered mid-task).
//   AI: runs on Kentucky AI models through the Kentucky AI account (GET /api/ka/account features.hosted_models); signed
//       out it says "Sign in to Kentucky AI to use AI features"; there is no key of your own to add.
//   Plan Indexer: automatic plan reading is the paid Plan Indexer (no free indexing); manual naming and scales still work.
//   Email: a connected mailbox (Gmail / Outlook) when the server offers the sign-in; otherwise plans are uploaded by
//       hand — said plainly, nothing to chase.
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { StatusMark } from "../../components/set/index.js";
import { emailPossible } from "../../components/CompanySetup.jsx";
import { usePaidFeatures } from "../../hooks/useKentuckyExtensions.js";
import { AddFeatureAction } from "../../components/PaidFeatureLocked.jsx";
import { marketplacePath } from "../../lib/kaAccess.js";
import { useBilling } from "../../lib/billing.js";
import { AI_KINDS, cardState, freeRuleWords, indexerRateWords } from "../../lib/stacks.js";
import { AddCardButton } from "../../components/AddCardCard.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function ServicesStatus({ compact = false }) {
  const ka = usePaidFeatures();
  const [mail, setMail] = useState(null);
  useEffect(() => {
    let live = true;
    api.mailboxes().catch(() => null).then((m) => live && setMail({ possible: emailPossible(m),
      connected: !!((m?.mine || []).length || (m?.shared || []).length) }));
    return () => { live = false; };
  }, []);
  const models = !!ka.features?.hosted_models;
  // added on the account but no card on file: "Added — needs a card", never a green tick, only once its free part of the
  // starter allowance is used (lib/stacks.js cardState); with free questions, runs or pages left it runs now and says what is free
  const billing = useBilling();
  const ai = cardState(billing, AI_KINDS), ix = cardState(billing, ["pages"]);
  const rate = indexerRateWords(billing?.indexer);
  const rows = [
    {
      id: "ai", label: "AI",
      status: !ka.loaded ? "progress" : models && ai !== "needs_card" ? "done" : "needs",
      text: !ka.loaded ? tx("Checking…") : models && ai === "free" ? <>{freeRuleWords(billing, AI_KINDS)}{" "}<AddCardButton className="ot-btn ot-btn-sm" /></>
        : models && ai === "needs_card" ? <>{tx("Added — needs a card. It runs on Kentucky AI, billed to your company, once a card is on file.")}{" "}<AddCardButton className="ot-btn ot-btn-sm" /></>
        : models ? tx("Runs on Kentucky AI, billed to your company. No key needed.")
        : ka.error && !ka.signed_in ? <><Tx k={"Could not reach Kentucky AI. See <0>Account & AI</0>"} c={[<Link to="/library#account-ai" className="ot-link" />]} />.</>
        : !ka.signed_in ? <><Tx k={"Sign in to Kentucky AI to use AI features (<0>Account & AI</0>). Manual takeoff, pricing and bids work without it."} c={[<Link to="/library#account-ai" className="ot-link" />]} /></>
        : <>{tx("Your Kentucky AI account has no models yet.")}{" "}<AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" />{" "}{tx("Manual takeoff, pricing and bids work without them.")}</>,
    },
    {
      id: "indexer", label: tx("Plan Indexer"),
      status: !ka.loaded ? "progress" : ka.features?.plan_indexer ? (ix === "needs_card" ? "needs" : "done") : "none",
      text: ka.features?.plan_indexer && ix === "free" ? `${tx("On: every sheet's numbers, titles, scales, legends, schedules and specs are read automatically, and search works across the set.")} ${freeRuleWords(billing, ["pages"])}`
        : ka.features?.plan_indexer && ix === "needs_card" ? tx("Added — needs a card. Until then sheet numbers, printed scales and page text are read free on this computer.")
        : ka.features?.plan_indexer ? tx("On: every sheet's numbers, titles, scales, legends, schedules and specs are read automatically, and search works across the set.")
        // the Plan Indexer's prices from the platform's own (the billing answer: lib/stacks.js indexerRateWords), never written here
        : <>{rate ? tx("Free on this computer: sheet numbers, printed scales, page text, and finding and counting drawn doors. The Plan Indexer ({{rate}}) reads sheet titles, every schedule, legends and specs, so the set is searchable and the Assistant can answer from it. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.", { rate })
          : tx("Free on this computer: sheet numbers, printed scales, page text, and finding and counting drawn doors. The Plan Indexer reads sheet titles, every schedule, legends and specs, so the set is searchable and the Assistant can answer from it. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.")}{" "}<Link to={marketplacePath("plan_indexer")} className="ot-link">{tx("See it in the Marketplace")}</Link>.</>,
    },
    {
      id: "mail", label: tx("Bid invites by email"),
      status: mail == null ? "progress" : mail.connected || mail.possible ? "done" : "none",
      text: mail == null ? tx("Checking…") : mail.connected ? tx("A mailbox is connected: bid invites and RFI replies come into the Inbox.")
        : mail.possible ? tx("Connect a mailbox in Company › More settings › Mail.")
        : tx("Not turned on in this copy. Upload plan sets by hand for now."),
    },
  ];
  return (
    <section className="setup-services" aria-label={tx("Services")} data-compact={compact ? "" : undefined}>
      <h3 className="set-h">{tx("Services")}</h3>
      <ul>
        {rows.map((r) => (
          <li key={r.id}>
            <StatusMark status={r.status} label={r.label} size="sm" />
            <span><b>{r.label}</b><span className="setup-services-text">{r.text}</span></span>
          </li>
        ))}
      </ul>
    </section>
  );
}
