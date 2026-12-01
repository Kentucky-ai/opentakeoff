import { useContext } from "react";
import { LiveDraftContext } from "./DraftField.jsx";
import { tx } from "../../i18n/index.js";
export default function RowPresence({ kind, id }) {
  const { people = [] } = useContext(LiveDraftContext);
  const names = people
    .filter(
      (person) => person.where.kind === kind && person.where.entity_id === id,
    )
    .map((person) => person.name);
  return names.length ? (
    <small role="status" className="ot-badge no-dot is-info">
      {names.join(", ")}{" "}{tx("editing")}
    </small>
  ) : null;
}
