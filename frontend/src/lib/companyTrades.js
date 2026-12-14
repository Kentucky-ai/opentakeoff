// Trade-specific company settings show only to a company that does that trade (Michael 2026-12-04): "Tile with a
// figured layout orders" and the flooring rows of More settings were shown to every company. A company does a trade
// when its saved trades (settings.trades_in_scope, trade_catalog ids or typed trades) name it or one of its aliases;
// a company that has not picked its trades yet sees none of them (trade_catalog: never show a trade it did not select).
const ALIASES = {
  flooring: ["flooring", "floor", "floors", "floor covering", "floor coverings", "carpet", "resilient", "resilient flooring",
    "tile", "ceramic tile", "lvt", "vct", "terrazzo", "epoxy flooring", "division 9 flooring"],
  tile: ["tile", "ceramic tile", "tiling", "flooring", "floor", "floors", "floor covering", "floor coverings", "terrazzo", "division 9 flooring"],
};

const norm = (t) => String(t ?? "").toLowerCase().replace(/[_\s]+/g, " ").trim();

/** Whether the company's saved trades include ``trade`` ("flooring", "tile", or any trade id). */
export function companyDoes(settings, trade) {
  const mine = (Array.isArray(settings?.trades_in_scope) ? settings.trades_in_scope : []).map(norm).filter(Boolean);
  const want = ALIASES[trade] || [norm(trade)];
  return mine.some((t) => want.includes(t));
}
