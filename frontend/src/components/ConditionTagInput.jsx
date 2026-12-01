import { useState } from "react";
import { renameTaken } from "../lib/tags.js";
import { tx } from "../i18n/index.js";

// Rename the existing condition without replacing its scope identity or geometry. A tag another condition of the same
// work package and trade already uses is refused (the two would read as one finish), as Add condition refuses it.
export default function ConditionTagInput({ condition, conditions = [], onChange }) {
  const [taken, setTaken] = useState(null);
  return <label className="ot-label" style={{ display: "block" }}>
    {tx("Condition tag")}
    <input key={`${condition.id}:${condition.finish_tag}`} className="ot-input"
      aria-label={tx("Condition tag")} defaultValue={condition.finish_tag} maxLength={60} required
      aria-invalid={taken ? true : undefined} aria-describedby={taken ? `cond-tag-taken-${condition.id}` : undefined}
      title={tx("Rename this condition; its measurements and linked scope stay attached")}
      onKeyDown={(e) => {
        if (e.key === "Enter") { e.preventDefault(); e.currentTarget.blur(); }
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); e.currentTarget.value = condition.finish_tag; setTaken(null); e.currentTarget.blur(); }
      }}
      onBlur={(e) => {
        const tag = e.currentTarget.value.trim();
        if (!tag) {
          e.currentTarget.value = condition.finish_tag;
          setTaken(null);
          return;
        }
        const clash = tag !== condition.finish_tag ? renameTaken(conditions, condition, tag) : null;
        setTaken(clash ? clash.finish_tag : null);
        if (clash) { e.currentTarget.value = condition.finish_tag; return; }
        e.currentTarget.value = tag;
        if (tag !== condition.finish_tag) onChange({ finish_tag: tag });
      }} />
    {taken && <span role="alert" id={`cond-tag-taken-${condition.id}`} style={{ display: "block", fontSize: "var(--fs-xs)", color: "var(--c-danger)" }}>
      {taken}{" "}{tx("is already a condition. Pick it in the list, or use another tag.")}</span>}
  </label>;
}
