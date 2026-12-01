// The gallery Tree view's drag reorder (components/SheetTree.jsx): a page dropped on another page of its PDF.
/** The new page order of `file` (1-based old page numbers) after dragging page `from` onto page `to`; null when
 * nothing moves. Pure. */
export function dragOrder(total, from, to) {
  if (!(total > 1) || from === to || from < 1 || to < 1 || from > total || to > total) return null;
  const order = Array.from({ length: total }, (_, i) => i + 1);
  order.splice(from - 1, 1);
  order.splice(to - 1, 0, from);
  return order;
}

