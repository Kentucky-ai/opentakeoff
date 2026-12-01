// Is the Kentucky AI Marketplace open in this app? Closed until it opens on Dec 1 (owner 2026-11-21: "Marketplace
// is hidden until Dec 1. That includes the LLMs, models, extensions and the Indexer. No Index button, no Schedules button,
// no upsell"). The server says so on GET /api/auth/config (marketplace_open, from OTP_MARKETPLACE_OPEN). Closed until
// the answer arrives, so no upsell flashes on load. Paid routes keep refusing on the server either way.
import { useEffect, useState } from "react";

let open = false;
let asked = null;
const subs = new Set();

export function setMarketplaceOpen(v) {
  open = !!v;
  subs.forEach((f) => f(open));
}

export const marketplaceOpenNow = () => open;

export function loadMarketplaceFlag(fetchConfig) {
  if (!asked) asked = Promise.resolve().then(fetchConfig).then((c) => setMarketplaceOpen(c?.marketplace_open)).catch(() => {});
  return asked;
}

export function useMarketplaceOpen() {
  const [v, setV] = useState(open);
  useEffect(() => { subs.add(setV); setV(open); return () => { subs.delete(setV); }; }, []);
  return v;
}
