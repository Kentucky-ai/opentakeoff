// A render error inside a child (the tile layout panel, the tile overlay) shows a small error chip
// instead of unmounting the canvas. The app had no error boundary anywhere; this one is scoped to the
// tile surfaces it wraps (the tile engine runs inside a canvas memo, and one bad pattern name took the
// whole canvas down). It also wraps the routed page, the Assistant and the whole app (main.jsx,
// components/Shell.jsx), so one render error is a message, not a blank white page; `reload` offers
// a page reload where a retry cannot help.
import { Component } from "react";
import { tx } from "../i18n/index.js";
import { captureException } from "../lib/track.js";

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  componentDidUpdate(prev) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }
  componentDidCatch(error) {

    console.warn(`[${this.props.name || "boundary"}]`, error);
    captureException(error, { boundary: String(this.props.name || "boundary").slice(0, 40) });   // error tracking (consent-gated, no-op when off)
  }
  render() {
    if (!this.state.error) return this.props.children;
    if (this.props.silent) return null;
    return (
      <div role="alert" data-error-boundary={this.props.name || ""} style={{ margin: 8, padding: "6px 10px", border: "1px solid var(--c-danger)", background: "color-mix(in srgb, var(--c-danger) 10%, transparent)", color: "var(--ink)", fontSize: 12 }}>
        {this.props.label || tx("This panel hit an error")}: {String(this.state.error?.message || this.state.error).slice(0, 200)}
        {" "}<button onClick={() => this.setState({ error: null })} style={{ marginLeft: 6, fontSize: 11 }}>{tx("retry")}</button>
        {this.props.reload && <button onClick={() => window.location.reload()} style={{ marginLeft: 6, fontSize: 11 }}>{tx("reload page")}</button>}
      </div>
    );
  }
}
