// The one cost-code picker (library item inspector, the items table's bulk "Cost code / trade", and anywhere a cost
// code is chosen): the company's own trades first — its codes, then the standard codes of its trades it has not added
// yet (CSI MasterFormat numbers, lib/costCodes.js; picking one adds it to Library › Cost codes) — and every other code
// behind "Other divisions". Never Flooring first for a company that does not bid flooring (e2e P1-11).
//
//   <CostCodeSelect book={book} value={id} onChange={(id) => …} canAdd onAdded={(row) => …} />
import { useState } from "react";
import { api } from "../api.js";
import { codeOptionLabel, costCodeGroups, standardCodeRow } from "../lib/costCodes.js";
import { useTradeCatalog } from "../lib/tradeCatalog.js";
import { toast } from "../lib/toast.js";
import { tx } from "../i18n/index.js";

const ADD = "add:";
const newId = () => crypto.randomUUID().replaceAll("-", "").slice(0, 12);

export default function CostCodeSelect({ book, value, onChange, canAdd = false, onAdded, noneLabel = "None", className = "ot-input", disabled, ...rest }) {
  const catalog = useTradeCatalog(api.trades);
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState([]);   // codes added here, until the caller's book has them
  const saved = book?.cost_codes || [];
  const codes = [...saved, ...added.filter((a) => !saved.some((c) => c.id === a.id))];
  const { mine, offered, other, order } = costCodeGroups(codes, catalog.company?.trades || [], catalog.trades);
  const tradeLabel = (id) => catalog.trades.find((t) => t.id === id)?.label || id;
  async function pick(v) {
    if (!v.startsWith(ADD)) { onChange(v); return; }
    const offer = offered.find((o) => o.code === v.slice(ADD.length));
    if (!offer) return;
    setBusy(true);
    try {
      const id = newId();
      const body = standardCodeRow(offer, catalog.trades);
      const r = await api.costbookPut("cost_codes", id, body);
      const row = r?.id ? r : { id, ...body };
      setAdded((a) => [...a, row]);
      onChange(row.id);
      onAdded?.(row);
      toast.success(tx("{{code}} {{name}} added to your cost codes", { code: offer.code, name: offer.name }), { key: "cost-code-add" });
    } catch (e) { toast.error(e.message); }
    setBusy(false);
  }
  // one group per company trade, in the company's own order (its codes, then the standard ones it can add)
  const groups = order.filter((t) => mine.some((c) => c.tradeId === t) || (canAdd && offered.some((o) => o.trade === t)));
  return (
    <select className={className} value={value || ""} disabled={busy || disabled} onChange={(e) => pick(e.target.value)} {...rest}>
      <option value="">{noneLabel}</option>
      {groups.map((t) => (
        <optgroup key={t} label={tradeLabel(t)}>
          {mine.filter((c) => c.tradeId === t).map((c) => <option key={c.id} value={c.id}>{codeOptionLabel(c)}</option>)}
          {canAdd && offered.filter((o) => o.trade === t).map((o) => <option key={o.code} value={`${ADD}${o.code}`}>{codeOptionLabel(o)}{" "}{tx("(add)")}</option>)}
        </optgroup>
      ))}
      {other.length > 0 && <optgroup label={tx("Other divisions")}>
        {other.map((c) => <option key={c.id} value={c.id}>{codeOptionLabel(c)}</option>)}
      </optgroup>}
    </select>
  );
}
