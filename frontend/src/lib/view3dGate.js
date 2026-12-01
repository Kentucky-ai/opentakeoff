// Whether a sheet can open in 3D, and what to say when it can't. 3D is feet-true, so it needs a usable scale; a scale the
// agent set that nobody has confirmed IS a scale (demo 2026-11-21: the toast said "Set the sheet scale first" on a sheet
// whose scale was set), so that case asks for the confirm instead and offers it.
//   gate({ upp, rawUpp, origin }) -> { ok: true } | { ok: false, confirm: boolean, message }
export const CONFIRM_3D = "Confirm the agent-set scale to open 3D.";
export const NO_SCALE_3D = "Set the sheet scale first — 3D is feet-true or nothing.";

export function view3dGate({ upp, rawUpp, origin } = {}) {
  if (upp > 0) return { ok: true };
  if (rawUpp > 0 && origin && origin.confirmed === false) return { ok: false, confirm: true, message: CONFIRM_3D };
  return { ok: false, confirm: false, message: NO_SCALE_3D };
}
