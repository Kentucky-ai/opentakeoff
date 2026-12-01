import { tx } from "../i18n/index.js";
export function applyCommentOps(comments, operations) {
  const rows = new Map(comments.map((comment) => [comment.id, { ...comment }]));
  for (const op of operations) {
    if (op.kind !== "comment") continue;
    if (op.op === "delete") rows.delete(op.id);
    else
      rows.set(op.id, {
        ...(op.op === "create" ? {} : rows.get(op.id)),
        ...op.after,
        id: op.id,
        seq: op.seq,
      });
  }
  return [...rows.values()].sort((left, right) =>
    left.created_at < right.created_at
      ? -1
      : left.created_at > right.created_at
        ? 1
        : left.id.localeCompare(right.id),
  );
}

export function commentAction(sync, method, args, kind = "comment_write") {
  const operation = {
    kind,
    id: crypto.randomUUID(),
    op: "create",
    fields: { method, args: structuredClone(args) },
  };
  return new Promise((resolve, reject) => {
    let id;
    const ack = sync.subscribe("ack", (receipt) => {
      if (!receipt.ops?.some((op) => op.client_op_id === id)) return;
      cleanup();
      resolve(receipt);
    });
    const conflict = sync.subscribe("conflict", ({ error, item }) => {
      if (!item.ops.some((op) => op.client_op_id === id)) return;
      cleanup();
      error.queuedOpId = id;
      reject(error);
    });
    // discarded unsent: settle as a cancellation rather than leave the caller waiting forever
    const discard = sync.subscribe("discard", (receipt) => {
      if (!receipt.ops?.some((op) => op.client_op_id === id)) return;
      cleanup();
      reject(Object.assign(new Error("This change was discarded before it saved."), { cancelled: true, queuedOpId: id }));
    });
    const cleanup = () => {
      ack();
      conflict();
      discard();
    };
    id = sync.enqueue([operation]).ops[0].client_op_id;
  });
}

// A sheet as people say it: its printed number when known, else the file and page ("bidset p.13"), never the
// storage key ("county-eoc-bidset.pdf#13"); a shape by its condition and sheet, never its id (owner sweep,
// 2026-10-31: internal ids must not reach the UI).
export function sheetWords(key, sheetNo = "") {
  if (sheetNo) return sheetNo;
  const raw = String(key || "");
  const i = raw.lastIndexOf("#");
  const paged = i > 0 && /^\d+$/.test(raw.slice(i + 1));
  const file = (paged ? raw.slice(0, i) : raw).replace(/\.pdf$/i, "");
  return `${file.length > 28 ? `${file.slice(0, 12)}…${file.slice(-12)}` : file} p.${paged ? raw.slice(i + 1) : 1}`;
}

export function commentAnchors(snapshot) {
  const options = [
    { label: tx("Project"), anchor: { kind: "project_meta", entity_id: "root" } },
  ];
  const conditions = new Map((snapshot.annotations?.conditions || []).map((c) => [c.id, c]));
  const sheetNo = new Map((snapshot.annotations?.sheets || []).map((s) => [s.sheet_id, s.sheet_no || s.label || ""]));
  const seen = new Map();
  for (const shape of snapshot.annotations?.shapes || []) {
    const c = conditions.get(shape.condition_id);
    const name = shape.label || c?.finish_tag || c?.name || "Shape";
    const n = (seen.get(name) || 0) + 1;
    seen.set(name, n);
    options.push({
      label: tx("Shape: {{name}} #{{n}}{{v1}}", { name, n, v1: shape.sheet_id ? ` on ${sheetWords(shape.sheet_id, sheetNo.get(shape.sheet_id))}` : "" }),
      anchor: { shape_id: shape.id },
    });
  }
  for (const sheet of snapshot.annotations?.sheets || [])
    options.push({
      label: tx("Sheet: {{sheetWords}}", { sheetWords: sheetWords(sheet.sheet_id, sheet.sheet_no || sheet.label) }),
      anchor: { sheet_id: sheet.sheet_id, region: [0, 0, 1, 1] },
    });
  for (const [field, kind] of [
    ["scope_items", "scope_item"],
    ["addons", "addon"],
    ["alternates", "alternate"],
  ])
    for (const row of snapshot.model?.[field] || [])
      options.push({
        label: `${kind === "scope_item" ? "Scope" : "Estimate"}: ${row.finish_tag || row.name || row.label || row.id}`,
        anchor: { kind, entity_id: row.id },
      });
  for (const rfi of snapshot.model?.rfis || [])
    options.push({
      label: tx("RFI: {{v1}}", { v1: rfi.title || rfi.id }),
      anchor: { rfi_id: rfi.id },
    });
  return options;
}
