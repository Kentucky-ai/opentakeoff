// One line that says what a condition is (UI rewrite 2026-10-30, audit #53, #18): swatch, tag, kind, the live
// parameters (×N, H, T, pitch) and where it came from — with one Edit action. The canvas rail used to hold a permanent
// settings form for the active condition, and the Quantities panel a second one for the same fields; both now show
// this line, and the one editor (the rail's) opens from either.
import { tradeWord } from "../lib/tradeWords.js";
import { HatchSwatch } from "./hatches.jsx";
import { pitchLabel } from "../lib/conditionDefaults.js";
import { tx } from "../i18n/index.js";

// Truthful provenance: only a stamp written when the condition was created is reported; an older condition with no
// stamp says nothing rather than guess.
export function conditionOrigin(c) {
  const via = c?.created_via;
  if (via === "typed") return { text: tx("Created by you"), title: tx("You named this condition. Nothing about it was read from the documents.") };
  if (via === "plans") return { text: tx("From the plans"), title: tx("Adopted from an item the plans parsed — it keeps its place in the scope.") };
  if (via === "schedule") return { text: tx("From a schedule"), title: tx("Adopted from a schedule row.") };
  if (via === "assistant") return { text: tx("Suggested by OpenTakeoff"), title: tx("The assistant created this condition.") };
  return null;
}

// i18n: translate values
const KIND_WORDS = { area: "area", linear: "linear", count: "count", volume: "volume" };
const kindWord = (k) => (KIND_WORDS[k] ? tx(KIND_WORDS[k]) : k);
export function conditionKind(c) {
  if (!c) return "";
  if (c.trade) return `${tradeWord(c.trade)} · ${kindWord(c.measure_kind === "each" ? "count" : c.measure_kind || "area")}`;
  const ft = String(c.flooring_type || "unknown").replace(/_/g, " ");
  return c.measure_kind === "count" ? `${ft} · ${kindWord("count")}` : ft;
}

export default function ConditionSummary({ cond: c, onEdit, editing = false, editLabel = "Edit", compact = false }) {
  if (!c) return null;
  const parts = [conditionKind(c)];
  if ((c.multiplier || 1) > 1) parts.push(`×${c.multiplier}${c.unit_type ? ` ${c.unit_type}` : ""}`);
  if (Number(c.height_ft) > 0) parts.push(`H ${+Number(c.height_ft).toFixed(2)}′`);
  if (Number(c.thickness_in) > 0) parts.push(`T ${+Number(c.thickness_in).toFixed(2)}″`);
  const pitch = pitchLabel(c.pitch_rise ?? c.params?.pitch_rise);
  if (pitch) parts.push(`pitch ${pitch}`);
  const origin = conditionOrigin(c);
  return (
    <div className="cv-cond-summary" data-compact={compact || undefined}>
      <span className="cv-cond-summary-swatch" aria-hidden="true"><HatchSwatch type={c.hatch || "solid"} line={c.color} fill={c.fill} /></span>
      <span className="cv-cond-summary-text">
        <b>{c.finish_tag}</b>
        <span>{parts.filter(Boolean).join(" · ")}</span>
        {origin && <span className="cv-cond-summary-origin" title={origin.title}>{origin.text}</span>}
      </span>
      {onEdit && (
        <button type="button" className="ot-btn ot-btn-sm" onClick={onEdit} aria-expanded={editing}
          aria-label={tx("{{v1}} settings for {{finish_tag}}", { v1: editing ? "Close" : editLabel, finish_tag: c.finish_tag })}>{editing ? tx("Done") : editLabel}</button>
      )}
    </div>
  );
}
