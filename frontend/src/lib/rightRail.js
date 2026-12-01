// One rail for the side launchers (Quantities, Schedules, Assistant): fixed to the window, vertically centred on
// the right edge (styles/app.css #otp-right-rail). Launchers are portalled into it, so no scrolling or transformed
// ancestor can move them, and they stack in a fixed order whichever of them a page shows.
export function rightRail() {
  if (typeof document === "undefined") return null;
  let el = document.getElementById("otp-right-rail");
  if (!el) {
    el = document.createElement("div");
    el.id = "otp-right-rail";
    document.body.appendChild(el);
  }
  return el;
}
