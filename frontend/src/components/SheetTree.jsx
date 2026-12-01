// The plan set as a tree — the open-source app's Sheets tree (OpenTakeoff #523), shown in Premium's sheet gallery as
// its "Tree" view: a multi-page PDF is a folder of its pages, a one-page PDF a row of its own; each row reads the
// sheet number from the title block (the gallery's label: the plan-set index, or the free open-source reader), and a
// page dragged onto another page of the same PDF moves there (the gallery's page tools: a reorder makes a new revision
// of the file and the takeoff moves with its page). Tree rules are the open-source lib/os/sheetTree.ts, verbatim.
import { useEffect, useMemo, useRef, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { buildTree, filterTree, visibleRows, nextFocus, treeKey, rowTitle } from "../lib/os/sheetTree.ts";
import { parseSheetKey } from "../lib/sheets.js";
import { dragOrder } from "../lib/sheetTreeOrder.js";
import { tx } from "../i18n/index.js";
export { dragOrder };

const base = (file) => file.replace(/\.pdf$/i, "");
export const PAGE_DRAG_TYPE = "application/x-opentakeoff-page";

/** The gallery's sheets → the tree's NavItems (one per page, in drawing order). */
export function navItems(keys, { labelOf, levels = {}, shapeCount = () => 0 }) {
  return keys.map((key) => {
    const { file, page } = parseSheetKey(key);
    // the tree's keys carry the page as "#n" (page 1 included) — the open-source convention lib/os/sheetTree.ts reads
    return { key, treeKey: `${file}#${page}`, file, page, label: labelOf(key), count: shapeCount(key), level: levels[key] || "" };
  });
}

export default function SheetTree({ keys, current = null, labelOf, numberOf, titleOf = () => "", levels, shapeCount, pageCounts = {}, query = "",
  onOpen, onReorder = null, onRotate = null }) {
  const items = useMemo(() => navItems(keys, { labelOf, levels, shapeCount }), [keys, labelOf, levels, shapeCount]);
  const byTreeKey = useMemo(() => new Map(items.map((i) => [i.treeKey, i])), [items]);
  const tree = useMemo(() => buildTree({
    items: items.map((i) => ({ key: i.treeKey, label: i.label, file: i.file, count: i.count, level: i.level })),
    countKnown: (f) => pageCounts[f] !== undefined,
    numberOf: (f, p) => numberOf?.(p > 1 ? `${f}#${p}` : f) ?? null,
  }), [items, pageCounts, numberOf]);
  const { nodes, open: searchOpen } = useMemo(() => filterTree(tree, query), [tree, query]);
  // every folder starts open, and so does one that appears later (a page edit's new revision of a file)
  const [expanded, setExpanded] = useState(() => new Set(tree.filter((n) => n.kind === "folder").map((n) => n.file)));
  const seenFolders = useRef(new Set(expanded));
  useEffect(() => {
    const fresh = tree.filter((n) => n.kind === "folder" && !seenFolders.current.has(n.file)).map((n) => n.file);
    if (!fresh.length) return;
    for (const f of fresh) seenFolders.current.add(f);
    setExpanded((s) => new Set([...s, ...fresh]));
  }, [tree]);
  const [dragOver, setDragOver] = useState(null);
  const isOpen = (f) => searchOpen.has(f) || expanded.has(f);
  const rows = visibleRows(nodes, isOpen);
  const [focusId, setFocusId] = useState(null);
  const prevRows = useRef(rows);
  const treeRef = useRef(null);
  const rowIds = rows.map((r) => r.id).join("\n");
  useEffect(() => {
    const prev = prevRows.current;
    prevRows.current = rows;
    if (focusId == null || rows.some((r) => r.id === focusId)) return;
    const at = nextFocus(focusId, prev, rows);
    setFocusId(at >= 0 ? rows[at].id : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rowIds]);
  const curTree = current ? `${parseSheetKey(current).file}#${parseSheetKey(current).page}` : null;
  const tabRow = rows.find((r) => r.id === focusId)?.id ?? rows.find((r) => r.node.kind !== "folder" && r.node.key === curTree)?.id ?? rows[0]?.id;
  const keyOf = (treeKeyStr) => byTreeKey.get(treeKeyStr)?.key;
  const toggle = (file) => setExpanded((s) => { const n = new Set(s); if (n.has(file)) n.delete(file); else n.add(file); return n; });
  const focusRow = (i) => { const r = rows[i]; if (!r) return; setFocusId(r.id); treeRef.current?.querySelector(`[data-row="${CSS.escape(r.id)}"]`)?.focus(); };
  const onKeyDown = (e) => {
    if (!(e.target instanceof Element) || !e.target.closest("[role=treeitem]")) return;
    const at = rows.findIndex((r) => r.id === (focusId ?? tabRow));
    const res = treeKey(e, rows, at, isOpen, false);
    if (res.swallow) { e.preventDefault(); e.stopPropagation(); }
    if (res.move !== undefined) focusRow(res.move);
    if (res.expand) setExpanded((s) => new Set(s).add(res.expand));
    if (res.collapse) setExpanded((s) => { const n = new Set(s); n.delete(res.collapse); return n; });
    if (res.toggle) toggle(res.toggle);
    if (res.open && keyOf(res.open)) onOpen(keyOf(res.open));
  };

  if (!keys.length) return <p className="sg-tree-empty">{tx("Open a plan to see its sheets here.")}</p>;
  return (
    <div className="sg-tree" data-sheet-tree>
      <div role="tree" aria-label={tx("Sheets")} ref={treeRef} onKeyDown={onKeyDown}>
        {rows.map((r) => {
          const n = r.node;
          const common = { "data-row": r.id, role: "treeitem", "aria-level": r.depth, tabIndex: r.id === tabRow ? 0 : -1, onFocus: () => setFocusId(r.id) };
          if (n.kind === "folder") {
            return <div key={r.id} {...common} className="sg-tree-folder" aria-expanded={isOpen(n.file)} data-tree-file={n.file}
              title={tx("{{file}} · {{n}} sheets", { file: n.file, n: n.pages })} onClick={() => { setFocusId(r.id); toggle(n.file); }}>
              <span className="sg-tree-chev" data-open={isOpen(n.file) || undefined}><Icon name="chevronRight" size={14} /></span>
              <Icon name="document" size={15} /><strong>{base(n.file)}</strong><small>{tx("{{n}} sheets", { n: n.pages })}</small>
              {n.shapes > 0 && <em title={tx("Takeoff items on this file")}>{n.shapes}</em>}
            </div>;
          }
          const isPage = n.kind === "sheet";
          const total = pageCounts[n.file] || 0;
          const key = keyOf(n.key);
          return <div key={r.id} {...common} data-tree-sheet={key} data-page={n.page}
            className={`sg-tree-sheet${r.depth === 2 ? " is-child" : ""}${dragOver === n.key ? " is-drag-over" : ""}`}
            aria-current={n.key === curTree ? "page" : undefined} title={rowTitle(n)}
            draggable={isPage && !!onReorder}
            onDragStart={(e) => { e.dataTransfer.setData(PAGE_DRAG_TYPE, JSON.stringify({ file: n.file, page: n.page })); e.dataTransfer.effectAllowed = "move"; }}
            onDragOver={(e) => { if (!isPage || !onReorder) return; e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (dragOver !== n.key) setDragOver(n.key); }}
            onDragLeave={() => { if (dragOver === n.key) setDragOver(null); }}
            onDrop={(e) => {
              if (!isPage || !onReorder) return;
              e.preventDefault(); setDragOver(null);
              try {
                const d = JSON.parse(e.dataTransfer.getData(PAGE_DRAG_TYPE) || "null");
                const order = d && d.file === n.file ? dragOrder(total, d.page, n.page) : null;
                if (order) onReorder({ file: n.file, from: d.page, to: n.page, order });
              } catch { /* not a page drag */ }
            }}
            onClick={() => { setFocusId(r.id); if (key) onOpen(key); }}>
            {isPage && onReorder && <span className="sg-tree-grip" aria-hidden="true" title={tx("Drag onto another page of this PDF to move it there")}>⋮⋮</span>}
            <Icon name="sheets" size={15} />
            <span className="sg-tree-name">
              <strong className={n.number ? "sg-tree-number" : undefined}>{n.number ?? n.label}</strong>
              {key && titleOf(key) && <small data-sheet-title>{titleOf(key)}</small>}
              {n.kind !== "sheet" && <small>{n.file}</small>}
            </span>
            {n.level && <i className="sg-tree-level">{n.level}</i>}
            {n.shapes > 0 && <em title={tx("Takeoff items on this sheet")}>{n.shapes}</em>}
            {onRotate && key && <button type="button" className="sg-tree-act" aria-label={`Rotate ${n.number ?? n.label} 90°`} title={tx("Rotate this page 90° clockwise — its takeoff turns with it")}
              onClick={(e) => { e.stopPropagation(); onRotate({ file: n.file, page: n.page }); }}>↻</button>}
          </div>;
        })}
      </div>
      {!rows.length && <p className="sg-tree-empty">{tx("No sheets match your search.")}</p>}
    </div>
  );
}
