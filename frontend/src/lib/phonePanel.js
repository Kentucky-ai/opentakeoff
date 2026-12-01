// The canvas Takeoffs panel at phone width (coordinator decision 2026-11-21, concrete trade check: at 390 px the docked
// panel covered ~70% of the sheet). On a phone the panel opens and shuts for this visit only, starting shut so the sheet
// shows; the desktop preference (panel prefs `collapsed`, kept in localStorage) is neither read nor rewritten there.
// Pure: scripts/test_phone_panel.mjs.
export const PHONE_MAX_W = 600;   // the same width the takeoff column collapses at (TakeoffCanvas railOpen)
export const isPhoneWidth = (w) => Number(w) > 0 && Number(w) <= PHONE_MAX_W;

/** Is the panel open: a phone's own state, else the saved desktop preference. */
export const panelOpen = ({ phone, phoneOpen, collapsed }) => (phone ? !!phoneOpen : !collapsed);

