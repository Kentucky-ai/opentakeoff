// Words the server stores in English and the app prints: a Library price's source label ("Typed on an estimate",
// "Northfork quote Q-12") and an import batch's name ("Library drop: doors.csv + 4 more files", "… (labor)"). The server
// keeps them English (they are data: the record, exports and the MCP server read them as written); these read the
// shapes the server writes (backend/library_drop.py _source_for, remember, batch_name; costbook.typed_source) back into
// the app's language. Anything else (a label a person typed, a file's own name) prints as stored.
import { appLocale, tx } from "../i18n/index.js";

// [shape, words]: the shape's groups are the parts that stay as written (a vendor, a file, a project, a count)
const SOURCE_SHAPES = [
  [/^Typed on an estimate$/, () => tx("Typed on an estimate")],
  [/^Typed in the Library$/, () => tx("Typed in the Library")],
  [/^Typed on (.+)$/, (m) => tx("Typed on {{project}}", { project: m[1] })],
  [/^Price pack$/, () => tx("Price pack")],
  [/^Price list$/, () => tx("Price list")],
  [/^Paid (.+)$/, (m) => tx("Paid {{vendor}}", { vendor: m[1] })],
  [/^Bid tab (.+), low bid$/, (m) => tx("Bid tab {{name}}, low bid", { name: m[1] })],
  [/^Old bid (.+)$/, (m) => tx("Old bid {{name}}", { name: m[1] })],
  [/^(.+) quote$/, (m) => tx("{{vendor}} quote", { vendor: m[1] })],
  [/^(.+) quote (\S+)$/, (m) => tx("{{vendor}} quote {{ref}}", { vendor: m[1], ref: m[2] })],
  [/^(.+) invoice$/, (m) => tx("{{vendor}} invoice", { vendor: m[1] })],
  [/^(.+) invoice (\S+)$/, (m) => tx("{{vendor}} invoice {{ref}}", { vendor: m[1], ref: m[2] })],
];

/** A price source's stored label in the app's language ("Typed on an estimate" → "Escrito en una estimación"). */
export function sourceLabelText(label) {
  const s = String(label ?? "").trim();
  for (const [shape, words] of SOURCE_SHAPES) {
    const m = shape.exec(s);
    if (m) return words(m);
  }
  return s;
}

/** An import batch's stored name in the app's language ("Library drop: a.csv + 2 more files" → "Carga en la biblioteca:
 *  a.csv y 2 archivos más"), with the server's " (labor)" / " (cost codes)" part for the batches a drop also writes. */
export function batchNameText(name) {
  const s = String(name ?? "").trim();
  const part = /^(.*) \((labor|cost codes)\)$/.exec(s);
  if (part) {
    const head = batchNameText(part[1]);
    return part[2] === "labor" ? tx("{{batch}} (labor)", { batch: head }) : tx("{{batch}} (cost codes)", { batch: head });
  }
  if (s === "Library drop") return tx("Library drop");
  if (s === "Reviewed table edits") return tx("Reviewed table edits");
  const more = /^Library drop: (.+) \+ (\d+) more files?$/.exec(s);
  if (more) {
    const n = Number(more[2]);
    return n === 1 ? tx("Library drop: {{file}} + 1 more file", { file: more[1] })
      : tx("Library drop: {{file}} + {{n}} more files", { file: more[1], n: n.toLocaleString(appLocale()) });
  }
  const one = /^Library drop: (.+)$/.exec(s);
  if (one) return tx("Library drop: {{file}}", { file: one[1] });
  return s;
}
