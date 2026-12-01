// DraftingGrid — the faint 24 px drafting grid that empty states, onboarding and the proposal preview sit on:
// 1 px lines at 4 % ink, every 5th line at 7 %. It reads the look's ink, so it works in light, dark and deep dark.
// Never put it behind data (grids, tables, quantities).
//
//   <DraftingGrid className="empty-state">…</DraftingGrid>
//   <DraftingGrid as="section" fill>…</DraftingGrid>   (fill = take the parent's full height)

/**
 * @param {object} p
 * @param {string} [p.as]          element (default div)
 * @param {boolean} [p.fill]       stretch to the parent's height
 * @param {boolean} [p.framed]     draw a hairline frame round it
 * @param {React.ReactNode} [p.children]
 */
export default function DraftingGrid({ as: Tag = "div", fill = false, framed = false, className = "", children, ...rest }) {
  return (
    <Tag className={`set-grid ${className}`.trim()} data-fill={fill ? "" : undefined} data-framed={framed ? "" : undefined} {...rest}>
      {children}
    </Tag>
  );
}
