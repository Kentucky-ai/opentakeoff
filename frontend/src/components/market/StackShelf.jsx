// The Stack Shelf: a compact band above the Marketplace pane (pages/Marketplace.jsx). It offers the platform's featured
// stacks (a hosted model plus the Plan Indexer, bundled and priced per job) with one Add each, takes the card first when the
// account has none, and once a stack is on shrinks to one "Using" line saying what is on and what it unlocked. The pane
// below is untouched: this component never navigates it except to open the platform's billing page for the card step, and
// the add itself is the same add the portal's own buttons do, so the app's sync of the account sees it like any other.
// Stacks come from the platform (backend/ka_stacks.py), so a new stack appears with no app update. The shelf is silent
// when signed out, when the platform lists nothing, and for a person who dismissed the "Using" line.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api.js";
import { Icon } from "../../brand/icons.jsx";
import { SIGNED_IN, refreshNow, useAccount } from "../../lib/account.js";
import { canAddFeatures } from "../../lib/kaAccess.js";
import { addConfirm, addStep, addedState, activeStack, anyAdded, freeRuleWords, indexerPrices, money, questionWords, shelfMode, unlocksOf, usdToCents } from "../../lib/stacks.js";
import { FreeUseNotes } from "../AddCardCard.jsx";
import { openAddCard, useBilling } from "../../lib/billing.js";
import { usePaidFeatures } from "../../hooks/useKentuckyExtensions.js";
import { tx } from "../../i18n/index.js";
import "../../styles/stackShelf.css";

const COLLAPSED_KEY = "ot.stackShelf.collapsed";
const dismissKey = (key) => `ot.stackShelf.using.${key}`;
const read = (k) => { try { return window.localStorage.getItem(k); } catch { return null; } };
const write = (k, v) => { try { if (v == null) window.localStorage.removeItem(k); else window.localStorage.setItem(k, v); } catch { /* private window: the choice lasts this visit */ } };

// the last answer, so coming back to the tab shows the shelf at once (the pane keeps its page the same way)
const LAST = { view: null };

function unlockLabel(id) {
  if (id === "assistant") return tx("Assistant");
  if (id === "schedules") return tx("Schedules");
  if (id === "find_doors") return tx("Find more doors");
  if (id === "search") return tx("Search across the set");
  if (id === "shared_projects") return tx("Shared projects");
  return "";
}

const Tick = () => <svg width="12" height="12" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5l3.2 3L13 4.8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>;

function Unlocks({ stack, waiting = false }) {
  const ids = unlocksOf(stack);
  if (!ids.length) return null;
  // no card on file: what it will turn on, without the ticks that would say it is on now
  return <ul className="sshelf-unlocks" data-waiting={waiting ? "true" : undefined} aria-label={waiting ? tx("What it turns on once a card is on file") : tx("What it turns on")}>
    {ids.map((u) => <li key={u}>{waiting ? null : <Tick />}{unlockLabel(u)}</li>)}</ul>;
}

function StackCard({ stack, busy, canAdd, onAdd, step }) {
  const items = stack.items.map((i) => i.name).join(" + ");
  const job = usdToCents(stack.job_usd);
  // the platform's usual job label is worded here so it follows the app's language; any other label is shown as sent
  const jobLabel = !stack.job_label || stack.job_label === "a typical bid package" ? tx("a typical bid package") : stack.job_label;
  const disabled = busy || step === "none";
  return (
    <article className="sshelf-card" data-featured={stack.featured ? "true" : undefined} data-active={stack.active ? "true" : undefined} data-testid={`stack-${stack.key}`}>
      <header>
        <h3>{stack.name}</h3>
        {stack.badge && <span className="sshelf-badge">{stack.badge}</span>}
        {(stack.also || []).map((a) => <span key={a} className="sshelf-tag">{a}</span>)}
      </header>
      <p className="sshelf-items">{items}</p>
      {stack.tagline && <p className="sshelf-tagline">{stack.tagline}</p>}
      {questionWords(stack) && <p className="sshelf-tagline" data-testid={`stack-question-${stack.key}`}>{questionWords(stack)}</p>}
      <div className="sshelf-foot">
        <div className="sshelf-price" title={stack.job_parts?.length ? stack.job_parts.map((p) => `${p.name} ${money(usdToCents(p.usd))}`).join(" + ") : undefined}>
          {job != null
            ? <><b>{money(job)}</b> <span>{stack.job_estimate ? tx("about, for {{job}}", { job: jobLabel }) : tx("for {{job}}", { job: jobLabel })}</span></>
            : <span>{tx("Pay as you go")}</span>}
        </div>
        {stack.active
          ? <span className="sshelf-inuse"><Tick /> {tx("In use")}</span>
          : <button type="button" className={`ot-btn ot-btn-sm${stack.featured ? " ot-btn-primary" : ""}`} disabled={disabled} onClick={() => onAdd(stack)}
              title={canAdd === false ? tx("Ask your company owner to add this") : undefined} data-testid={`stack-add-${stack.key}`}>
              {busy ? tx("Adding…") : tx("Add {{name}}", { name: stack.name })}
            </button>}
      </div>
    </article>
  );
}

export default function StackShelf() {
  const account = useAccount();
  const ka = usePaidFeatures();
  const signedIn = SIGNED_IN(account);
  const [view, setView] = useState(LAST.view);   // {stacks, billing, source}
  const [collapsed, setCollapsed] = useState(() => read(COLLAPSED_KEY) === "1");
  const [expanded, setExpanded] = useState(false);
  const [dismissed, setDismissed] = useState(null);   // the active stack key whose "Using" line was dismissed
  const [busy, setBusy] = useState("");               // the key being added
  const [card, setCard] = useState("");               // the key waiting for a card
  const [asking, setAsking] = useState("");           // the key whose Add waits for the person's OK, its price shown
  const [error, setError] = useState("");
  const [justOn, setJustOn] = useState("");           // a stack added in this visit: its line says "turned on just now"
  const adding = useRef(false);

  const billing = useBilling();
  const load = useCallback(() => api.marketplaceStacks().then((v) => { LAST.view = v; setView(v); return v; }, () => null), []);
  // asked on opening, again when the account's features change (an add made in the portal pane below) and on sign-in
  const featuresKey = JSON.stringify(ka.features || {});
  useEffect(() => { if (signedIn) load(); }, [signedIn, featuresKey, billing.card_on_file, load]);
  // who may add: the platform's own answer (can_add, on the list and per stack) when it sent one, else the account's rule
  const canAdd = signedIn ? canAddFeatures(ka) && view?.can_add !== false : true;

  const stacks = view?.stacks || null;
  const on = activeStack(stacks);
  useEffect(() => { setDismissed(on ? read(dismissKey(on.key)) === "1" ? on.key : null : null); }, [on?.key]);

  const add = useCallback(async (stack) => {
    if (adding.current) return;
    adding.current = true; setBusy(stack.key); setError("");
    try {
      const r = await api.addMarketplaceStack(stack.key);
      setCard(""); setJustOn(stack.key); setExpanded(false);
      write(dismissKey(stack.key), null); setDismissed(null);
      refreshNow();            // the features are on at once: the rest of the app asks Kentucky AI again
      await load();
      // no card: with the starter allowance left it runs now (the shelf says what is free); only with nothing free left does it wait
      if (r?.card_required && !freeRuleWords(r.billing || billing)) setError(tx("Added. Add a card on Billing before it is used."));
    } catch (e) {
      if (e?.detail?.code === "card_required" || e?.status === 402) setCard(stack.key);
      else setError(e?.message || tx("Kentucky AI could not add this stack."));
    } finally { adding.current = false; setBusy(""); }
  }, [load, billing]);

  // Add asks first, with the price (and, switching to a pricier stack, how much more): never one click to a paid add
  const onAdd = (stack) => { setError(""); setAsking(stack.key); };
  const confirmAdd = (stack) => {
    setAsking("");
    if (addStep({ stack, billing: view?.billing, canAdd }) === "card") { setCard(stack.key); setError(""); return; }
    add(stack);
  };

  // The card step: the person adds the card on Kentucky AI's billing page (the pane below); the shelf asks again every few
  // seconds and finishes the add itself the moment the card is on file.
  useEffect(() => {
    if (!card) return undefined;
    const id = setInterval(() => { if (document.visibilityState === "visible") load().then((v) => { if (v?.billing?.card_on_file) { const s = (v.stacks || []).find((x) => x.key === card); if (s) add(s); } }); }, 3_000);
    return () => clearInterval(id);
  }, [card, load, add]);

  const mode = shelfMode({ signedIn, stacks, dismissedKey: dismissed, expanded });
  if (mode === "hidden") return null;
  const pending = card ? stacks.find((s) => s.key === card) : null;
  const ask = asking ? stacks.find((s) => s.key === asking) : null;
  const askWords = ask ? addConfirm(ask, on) : null;
  const prices = indexerPrices(stacks);
  const toggle = () => { const v = !collapsed; setCollapsed(v); write(COLLAPSED_KEY, v ? "1" : null); };
  // what is free with no card and when a card is needed: the same line as the canvas's free pill (lib/stacks.js freeRuleWords)
  const freeRule = freeRuleWords(view?.billing);

  return (
    <section className="sshelf" aria-label={tx("Stacks")} data-mode={mode} data-testid="stack-shelf">
      {(mode === "using" || mode === "both") && on && (
        <div className="sshelf-using" data-testid="stack-using" data-state={addedState(true, view?.billing)}>
          <span className="sshelf-tick">{addedState(true, view?.billing) === "needs_card" ? <Icon name="lock" size={12} /> : <Tick />}</span>
          <div className="sshelf-using-text">
            {addedState(true, view?.billing) === "needs_card"
              ? <b>{tx("{{name}}: added — needs a card", { name: on.name })}</b>
              : <b>{justOn === on.key ? tx("{{name}} is on. Turned on just now:", { name: on.name }) : tx("Using {{name}}", { name: on.name })}</b>}
            <span className="sshelf-muted"> {on.items.map((i) => i.name).join(" + ")}</span>
            <Unlocks stack={on} waiting={addedState(true, view?.billing) === "needs_card"} />
            {freeRule && <div className="sshelf-muted" data-testid="stack-free-rule">{freeRule}</div>}
          </div>
          {addedState(true, view?.billing) === "needs_card" && <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" onClick={() => openAddCard("marketplace")} data-testid="stack-using-add-card">{tx("Add a card")}</button>}
          {stacks.length > 1 && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setExpanded((v) => !v)} aria-expanded={mode === "both"}>{mode === "both" ? tx("Hide other stacks") : tx("Other stacks")}</button>}
          <button type="button" className="sshelf-x" aria-label={tx("Dismiss")} title={tx("Dismiss")} onClick={() => { write(dismissKey(on.key), "1"); setDismissed(on.key); setJustOn(""); }}><Icon name="close" size={13} /></button>
        </div>
      )}
      {(mode === "offer" || mode === "both") && (
        <div className="sshelf-offer">
          <div className="sshelf-head">
            <div><b>{mode === "offer" && !anyAdded(stacks) ? tx("Start here") : tx("Stacks")}</b><span className="sshelf-muted"> · {tx("A model and the Plan Indexer, one click. Pay as you go; nothing is charged until you use it.")}</span></div>
            <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={toggle} aria-expanded={!collapsed} data-testid="stack-collapse">{collapsed ? tx("Show") : tx("Hide")}</button>
          </div>
          {!collapsed && (
            <>
              {pending ? (
                <div className="sshelf-card-step" role="status" data-testid="stack-card-step">
                  <div><b>{tx("Add a card to start {{name}}", { name: pending.name })}</b>
                    <div className="sshelf-muted">{tx("Your card is entered on Kentucky AI's secure billing page, below. It finishes adding {{name}} by itself when the card is saved.", { name: pending.name })}</div>
                    <FreeUseNotes billing={view?.billing} className="sshelf-muted" /></div>
                  <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" onClick={() => openAddCard("marketplace")} data-testid="stack-open-billing">{tx("Add a card")}</button>
                  <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setCard("")}>{tx("Cancel")}</button>
                </div>
              ) : ask ? (
                <div className="sshelf-card-step" role="alertdialog" aria-labelledby="sshelf-ask-title" data-testid="stack-confirm">
                  <div><b id="sshelf-ask-title">{askWords.title}</b>
                    <div className="sshelf-muted">{askWords.message}</div>
                    {freeRule ? <div className="sshelf-muted" data-testid="stack-free-rule">{freeRule}</div> : <FreeUseNotes billing={view?.billing} className="sshelf-muted" />}</div>
                  <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" onClick={() => confirmAdd(ask)} data-testid="stack-confirm-add">{askWords.button}</button>
                  <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setAsking("")}>{tx("Cancel")}</button>
                </div>
              ) : (
                <div className="sshelf-grid">
                  {stacks.map((s) => <StackCard key={s.key} stack={s} canAdd={canAdd && s.can_add !== false} busy={busy === s.key} step={addStep({ stack: s, billing: view.billing, canAdd: canAdd && s.can_add !== false })} onAdd={onAdd} />)}
                </div>
              )}
              {error && <p className="sshelf-error" role="alert">{error}</p>}
              {freeRule && !ask && <p className="sshelf-fine" data-testid="stack-free-rule">{freeRule}</p>}
              <p className="sshelf-fine">
                {prices ? tx("Plan Indexer: {{drawing}} a drawing page, {{spec}} a spec page, {{min}} minimum per upload once at least one page is indexed.", prices) : ""}
                {!canAdd ? " " + tx("Ask your company owner to add this") + "." : ""}
              </p>
            </>
          )}
        </div>
      )}
    </section>
  );
}
