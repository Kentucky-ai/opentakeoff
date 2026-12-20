import { formatMoney } from "./displayFormat.js";
// Switching the app's AI to a pricier model asks first (2026-12-10: "deepseek to sonnet is a major jump in price").
// A language model's blended price per 1M tokens (3 input : 1 output, the shape of an Assistant turn), or null when not known.
export const blended = (m) => {
  const p = m?.pricing; if (!p) return null;
  const i = Number(p.input_per_mtok_usd), o = Number(p.output_per_mtok_usd);
  return Number.isFinite(i) && Number.isFinite(o) && (i > 0 || o > 0) ? (3 * i + o) / 4 : null;
};
const perM = (m) => `${formatMoney(Number(m.pricing.input_per_mtok_usd))} in / ${formatMoney(Number(m.pricing.output_per_mtok_usd))} out`;
/** Switching from `fromId` to `toId` costs at least twice as much (DeepSeek → Sonnet is ~10×): what to say, else null. */
export function priceStep(models, fromId, toId) {
  const from = models.find((x) => x.id === fromId), to = models.find((x) => x.id === toId);
  const a = blended(from), b = blended(to);
  if (!from || !to || a == null || b == null || b < 2 * a) return null;
  return { from, to, times: b / a >= 10 ? Math.round(b / a) : Math.round((b / a) * 10) / 10, fromPrice: perM(from), toPrice: perM(to) };
}


// One Assistant question in tokens: the same shape backend/ka_stacks.py QUESTION_TOKENS prices a stack's model with.
export const QUESTION_TOKENS = { input: 8000, output: 600 };
/** What one question costs on model `m` from its own per-1M-token prices, in dollars; null when it lists none (live test
 *  2026-12-14: small and large models both read "about 0.5 cents a question"). */
export function questionUsd(m) {
  const p = m?.pricing; if (!p) return null;
  const i = Number(p.input_per_mtok_usd), o = Number(p.output_per_mtok_usd);
  if (!Number.isFinite(i) || !Number.isFinite(o) || (i <= 0 && o <= 0)) return null;
  return (i * QUESTION_TOKENS.input + o * QUESTION_TOKENS.output) / 1e6;
}
