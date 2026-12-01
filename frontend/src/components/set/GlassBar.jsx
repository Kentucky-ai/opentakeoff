// GlassBar — the canvas's floating dark glass (the dock, the view bar, the selection bar) for any page: a bulk
// action bar over a table, a floating review bar, a segmented control on a preview. Charcoal in every look, the
// teal pressed face, 12 px pill, buttons at 9 px — the canvas's own values (styles/canvas.css --cv-glass*).
//
//   <GlassBar label="3 lines selected" floating>
//     <span className="set-glass-count">3 selected</span>
//     <GlassButton onClick={keep}>Mark reviewed</GlassButton>
//     <GlassButton aria-pressed={lens} onClick={toggleLens}>Changed only</GlassButton>
//   </GlassBar>

/**
 * @param {object} p
 * @param {string} p.label             toolbar name
 * @param {boolean} [p.floating]      sticky at the bottom of its scroll area, centred (bulk bar)
 * @param {"row"|"column"} [p.direction]
 */
export function GlassBar({ label, floating = false, direction = "row", className = "", children, ...rest }) {
  return (
    <div role="toolbar" aria-label={label} className={`set-glass ${className}`.trim()} data-floating={floating ? "" : undefined}
      data-direction={direction} {...rest}>
      {children}
    </div>
  );
}

/** A button on the glass; `primary` is the canvas's teal action, `aria-pressed` the glass-on face. */
export function GlassButton({ primary = false, className = "", children, ...rest }) {
  return <button type="button" className={`set-glass-btn ${className}`.trim()} data-primary={primary ? "" : undefined} {...rest}>{children}</button>;
}

/** A hairline between groups on the glass. */
export function GlassRule() { return <span className="set-glass-rule" aria-hidden="true" />; }

export default GlassBar;
