// The 3D view's doorway: three.js (≈150 kB gz) is fetched only when someone presses the canvas's 3D
// button — the canvas bundle never carries it. A failed chunk load (a stale deploy's hashed file
// is gone) closes the overlay with a message instead of a white screen — Kevin Murphy's pattern
// from OpenTakeoff feat/3d-takeoff-view, kept.
import React, { Suspense, lazy } from "react";
import { Z } from "../lib/ui.js";
import { tx } from "../i18n/index.js";

const View3D = lazy(() => import("./View3D.jsx"));

class Boundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error) { this.props.onFail?.(String(error?.message || error)); }
  render() { return this.state.error ? null : this.props.children; }
}

export default function Lazy3D(props) {
  return (
    <Boundary onFail={(msg) => { props.onFail?.(msg); props.onClose?.(); }}>
      <Suspense fallback={<div style={{ position: "fixed", inset: 0, zIndex: Z.modal, background: "rgba(13,21,38,.55)", color: "#fff", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 14 }}>{tx("Loading the 3D view…")}</div>}>
        <View3D {...props} />
      </Suspense>
    </Boundary>
  );
}
