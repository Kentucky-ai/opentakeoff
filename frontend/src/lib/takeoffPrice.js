// Use the platform's listed rate and remaining free sheets on the HVAC panel.
import { tx } from "../i18n/index.js";
import { formatMoney } from "./displayFormat.js";

export function sheetPrice(usd, free) {
  const n = Number(usd);
  if (usd === undefined || usd === null || usd === "" || !Number.isFinite(n) || n < 0) return "";
  return free || n === 0 ? tx("1 sheet · free") : tx("1 sheet · {{price}}", { price: formatMoney(n) });
}

export function freeModelSheets(billing) {
  const fm = billing?.first_model_sheets;
  if (fm && fm.left > 0) return { granted: fm.granted, left: fm.left };
  // billing.js freeLeft(billing, "model_sheets"): only without a card on file
  const n = billing?.card_on_file === false ? billing?.starter?.model_sheets?.left : 0;
  const left = Number.isInteger(n) && n > 0 ? n : 0;
  return left > 0 ? { granted: billing?.starter?.model_sheets?.granted || left, left } : null;
}

export function freeLeftLine(fm) {
  return fm && fm.left > 0 ? tx("First {{granted}} sheets free: {{left}} left.", { granted: fm.granted, left: fm.left }) : "";
}

export function modelRunWords(usd, fm) {
  const line = freeLeftLine(fm);
  return sheetPrice(usd, !!line) || line || tx("No price is listed for this model yet; each run shows on Billing.");
}
