// What a person is told when the server refuses one of their canvas writes for good (lib/liveSync.js refusedRecordOps).
// Plain words, the teammate's name when the live channel told us who, and only what was really not saved.
import { tx } from "../i18n/index.js";

const NOUN = { shape: "takeoff", condition: "condition", markup: "markup", approval: "approval seal", sheet: "sheet setting" };

/** The notice for a refused write, or null when the refusal is not one of these (a sheet lock says its own). `byKey`
 *  maps "kind:id" to the teammate who last wrote that record (lib/honestUndo.js recordForeign), when known. */
export function refusalNotice(detail, ops = [], byKey = () => null) {
  if (!detail || typeof detail !== "object") return null;
  const kind = detail.kind || ops?.[0]?.kind, noun = NOUN[kind] || "change";
  if (detail.error === "condition_gone") {
    const by = byKey(`condition:${detail.condition_id}`);
    return tx("{{v1}} deleted the condition you were drawing with, so that takeoff was not saved. Pick another condition and draw it again.", { v1: by || tx("A teammate") });
  }
  if (detail.error === "entity_gone") {
    const by = byKey(`${kind}:${detail.id}`);
    return tx("{{v1}} deleted this {{noun}} while you were bringing it back, so it stays deleted.", { v1: by || tx("A teammate"), noun });
  }
  if (detail.error === "entity_exists") return tx("That {{noun}} was already saved; the canvas shows the saved copy.", { noun });
  if (detail.error === "idempotency_key_reused") return tx("One {{noun}} change could not be saved as sent; the canvas now shows what is saved.", { noun });
  return null;
}
