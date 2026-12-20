// "Price N lines from your Library" (TakeoffCanvas libOffer, lib/libraryCodePrice.js libraryPriceOffer): conditions
// waiting for a price that a Library item now prices by its code, in one click. Shown under the Conditions header, and
// at the top of the Schedules panel while it is docked in the Conditions column's place (the offer was out of reach then).
import { formatMoney } from "../lib/displayFormat.js";
import { pickPriceText } from "../lib/libraryCodePrice.js";
import { tx } from "../i18n/index.js";

export default function LibraryPriceOffer({ offer = [], onPrice, where = "conditions" }) {
  if (!offer.length || !onPrice) return null;
  return <div className="cv-lib-offer" data-library-price-offer={where} role="status">
    <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={onPrice}
      title={tx("Priced by the Library item of each code, material only: {{list}}", { list: offer.map((o) => `${o.condition.finish_tag || o.condition.name} ← ${pickPriceText(o.pick, (n) => formatMoney(n, "USD"))}`).join(", ") })}>
      {offer.length === 1 ? tx("Price 1 line from your Library") : tx("Price {{n}} lines from your Library", { n: offer.length })}</button>
  </div>;
}
