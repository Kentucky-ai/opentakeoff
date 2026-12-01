import { useEffect, useRef, useState } from 'react';
import { Icon } from '../brand/icons.jsx';
import { tx } from "../i18n/index.js";

// One row of tools across the top of the canvas. When the window is too narrow for the
// whole row, explicit arrows scroll it sideways; the buttons stay keyboard reachable and
// never pan the plan.
export default function CanvasToolRail({ children }) {
  const ref = useRef(null), [edges, setEdges] = useState({ left: false, right: false, fits: true });
  // `fits` is judged against the whole strip, not the row beside the arrows — otherwise the arrows' own width keeps
  // a row that would fit scrolling forever
  const update = () => {
    const row = ref.current;
    if (!row) return;
    const fits = row.scrollWidth <= (row.parentElement?.clientWidth ?? row.clientWidth) + 1;
    const next = { fits, left: !fits && row.scrollLeft > 1, right: !fits && row.scrollLeft + row.clientWidth < row.scrollWidth - 1 };
    setEdges(old => old.left === next.left && old.right === next.right && old.fits === next.fits ? old : next);
  };
  useEffect(() => {
    const observer = new ResizeObserver(update); observer.observe(ref.current); observer.observe(ref.current.parentElement);
    update(); return () => observer.disconnect();
  }, []);
  const scroll = direction => ref.current.scrollBy({ left: direction * Math.max(120, ref.current.clientWidth * 0.6), behavior: 'auto' });
  const overflow = !edges.fits;
  return <div className="cv-tool-strip">
    {overflow && <button type="button" className="cv-rail-scroll" disabled={!edges.left} aria-label={tx("Scroll tools left")} title={tx("Scroll tools left")} onClick={() => scroll(-1)}><Icon name="chevronLeft" size={14} /></button>}
    <nav ref={ref} data-tool-rail role="toolbar" aria-label={tx("Tools")} tabIndex={0} onScroll={update} className="cv-tool-row"
      data-fade={edges.left && edges.right ? "both" : edges.left ? "left" : edges.right ? "right" : undefined}>{children}</nav>
    {overflow && <button type="button" className="cv-rail-scroll" disabled={!edges.right} aria-label={tx("Scroll tools right")} title={tx("Scroll tools right")} onClick={() => scroll(1)}><Icon name="chevronRight" size={14} /></button>}
  </div>;
}
