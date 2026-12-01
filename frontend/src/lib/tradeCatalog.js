// The one trade catalog (backend/trade_catalog.py, GET /api/trades): every trade a company or a project can pick, all
// equal, nothing preselected (owner 2026-10-31: "They should be able to select any and all trades but we shouldn't show
// them anything they didn't select. Why do we show them flooring at all if they didn't select flooring?"). There is no
// copy of the list in the browser: company setup, Settings, the Scope chips and condition dialogs read this one.
//
//   useTradeCatalog() -> { trades: [{id, label, measure, suite, trade, package, aliases}], company: {trades, set}, loaded }
//   findTrade(trades, name)  the catalog entry a saved or typed name means (id, package trade, package id, label, alias)
//   splitPicks(trades, saved) -> { picked: catalog ids, other: "typed, trades" }   for a picker's initial state
//   joinPicks(picked, other)  -> the trades_in_scope list to save
import { useEffect, useSyncExternalStore } from "react";

let state = { trades: [], company: { trades: [], set: false }, loaded: false };
let pending = null;
const listeners = new Set();
const emit = () => listeners.forEach((l) => l());

export function setTradeCatalog(body) {
  state = { trades: Array.isArray(body?.trades) ? body.trades : [],
    company: { trades: Array.isArray(body?.company?.trades) ? body.company.trades : [], set: !!body?.company?.set }, loaded: true };
  emit();
}

/** Load (once) and return a promise of the catalog; `force` re-reads it (after the company saves its trades). */
export function loadTradeCatalog(fetcher, force = false) {
  if (!fetcher) return Promise.resolve(state);
  if (pending && !force) return pending;
  pending = Promise.resolve().then(fetcher).then((body) => { setTradeCatalog(body); return state; })
    .catch(() => { pending = null; return state; });
  return pending;
}

const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
export function useTradeCatalog(fetcher) {
  useEffect(() => { loadTradeCatalog(fetcher); }, [fetcher]);
  return useSyncExternalStore(subscribe, () => state, () => state);
}

const key = (s) => String(s ?? "").toLowerCase().replace(/&/g, " and ").replace(/[_/-]+/g, " ").replace(/\s+/g, " ").trim();

export function findTrade(trades, name) {
  const k = key(name);
  if (!k) return null;
  return (trades || []).find((t) => [t.id, t.trade, t.package, t.label, ...(t.aliases || [])].some((v) => key(v) === k)) || null;
}

export function splitPicks(trades, saved) {
  const picked = [], other = [];
  for (const raw of saved || []) {
    const name = String(raw ?? "").trim().toLowerCase();
    if (!name) continue;
    const t = findTrade(trades, name);
    if (t) { if (!picked.includes(t.id)) picked.push(t.id); } else if (!other.includes(name)) other.push(name);
  }
  return { picked, other: other.join(", ") };
}

export function joinPicks(picked, other) {
  return [...new Set([...(picked || []), ...String(other || "").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean)])];
}
