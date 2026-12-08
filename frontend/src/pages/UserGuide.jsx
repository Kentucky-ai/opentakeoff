// In-app user guide + hotkeys cheat sheet. Reached from the sidebar (Help), the account
// menu, or by pressing ?. Hotkeys here are the REAL bindings wired in Shell.jsx (⌘K, ?) and
// TakeoffCanvas.jsx (tools/edit) — keep this in sync if those change.
//
// Redesign v2 (R4): the guide is a sheet of the set — a title block, then the flow as a numbered, ruled list and the
// shortcuts as ruled key tables. Sections are anchors (#flow, #keys, #canvas) so other pages can link straight in.
import { Link } from "react-router";
import { useProduct } from "../product.jsx";
import { PageFrame } from "../components/set/index.js";
import { tx } from "../i18n/index.js";

const Kbd = ({ children }) => <kbd>{children}</kbd>;

const FLOW = [
  ["folder", tx("Start a project"), tx("New project names the job, sets the bid due date and takes the plan set — PDFs or a .zip, dropped on the form or anywhere on the Projects page. Uploading never spends AI; reading the plans does, and the project shows the estimate before it runs. Under “AI features” on a project, turn off what you don't want.")],
  ["area", tx("Take it off on the canvas"), tx("Add a condition for each item you take off (its trade, measure and assembly), then trace areas and linears and place counts. Pick the active condition with 1–9. What you draw saves to the estimate a few seconds after you stop — the top bar says when it landed. The assistant's suggestions draw dashed: select one and ↵ keeps it, ⌫ dismisses it, or “Keep all” takes them all.")],
  ["spec", tx("Review the scope"), tx("What you kept, by trade, beside the schedules read from the plans. Confirm each item's type; exclude by-others items with a reason.")],
  ["flag", tx("Raise RFIs"), tx("One standard RFI form — cite the sheet, detail, plan location and spec section. “Send to GC” drafts the email for you to send from your own mail.")],
  ["document", tx("Price and send the bid"), tx("Build the estimate from the scope, price it from your company's library, freeze a version, and export the proposal and the marked set.")],
  ["spline", tx("Work with the assistant"), tx("Open it from the sidebar or ⌘K. Ask it to take off a sheet, find a schedule, explain a quantity or draft an RFI — it proposes, you accept.")],
  ["library", tx("Keep your library"), tx("Your company's products, bid sheets and templates for estimates, proposals and RFIs live in the Library, ready for every project.")],
];

const GLOBAL_KEYS = [
  [["⌘", "K"], tx("Command palette — jump to any project or action")],
  [["?"], tx("Open this guide")],
  [["↑", "↓"], tx("Move through palette results (or Ctrl+J / Ctrl+K)")],
  [["Esc"], tx("Close the palette, a menu or a dialog")],
];

// The canvas's own "?" overlay (components/ShortcutsOverlay.jsx) is the full list; these are the same names.
const CANVAS_KEYS = [
  [["V"], tx("Select")], [["A"], tx("Area")], [["R"], tx("Rectangle")], [["L"], tx("Linear")], [["S"], tx("Surface area")], [["C"], tx("Count")],
  [["D"], tx("Polygon cutout")], [["⇧", "D"], tx("Rectangle cutout")], [["O"], tx("One-click area")], [["⇧", "K"], tx("Calibrate scale")], [["K"], tx("Check a dimension")],
  [["T"], tx("Trace another like the selected shape")], [["⌘", "F"], tx("Find in drawings — every sheet's text")],
  [["1", "–", "9"], tx("Pick the active condition")], [["↵"], tx("Finish the shape")], [["Esc"], tx("Cancel / deselect")],
  [["⌘", "Z"], tx("Undo (mid-trace: the last point)")], [["⇧", "⌘", "Z"], tx("Redo (Ctrl+Y on Windows)")], [["⌘", "C"], tx("Copy")], [["⌘", "V"], tx("Paste")], [["⌘", "D"], tx("Duplicate")], [["⌫"], tx("Delete selected")],
  [["⇧", "H"], tx("Flip horizontally")], [["⇧", "V"], tx("Flip vertically")], [["+", "−"], tx("Zoom in / out")], [["0"], tx("Fit the sheet")],
  [["PgUp", "PgDn"], tx("Previous / next sheet")], [["?"], tx("Shortcuts over the canvas")],
];

function KeyTable({ rows, cols = 1 }) {
  return (
    <div className="pf-keys" style={{ "--cols": cols }}>
      {rows.map(([keys, desc], i) => (
        <div key={i}>
          <span>{desc}</span>
          <span className="pf-keys-k">{keys.map((k, j) => <Kbd key={j}>{k}</Kbd>)}</span>
        </div>
      ))}
    </div>
  );
}

export default function UserGuide() {
  const prod = useProduct();
  const cells = [
    { label: tx("Help"), value: tx("User guide"), lead: true, note: tx("how {{name}} runs a bid", { name: prod.name }) },
    { label: tx("From plans to a bid"), value: tx("{{count}} steps", { count: FLOW.length }), href: "#flow" },
    { label: tx("Shortcuts"), value: String(GLOBAL_KEYS.length + CANVAS_KEYS.length), mono: true, href: "#keys", note: tx("app and canvas") },
    { label: tx("Open this guide"), value: <Kbd>?</Kbd>, note: tx("from anywhere") },
  ];
  return (
    <PageFrame className="pf" mainLabel={tx("User guide")} titleBlock={{ cells, label: tx("User guide"), actions: <Link to="/about" className="ot-btn ot-btn-ghost">{tx("About")}{" "}{prod.name}</Link> }}>
      <div className="pf-body">
        <div className="pf-narrow" style={{ display: "flex", flexDirection: "column", gap: 32 }}>
          <p className="set-t-body">{prod.name}{" "}{tx("runs a bid the way you do: you author the conditions and the takeoff, for every trade you bid, and the assistant helps where you turn it on. It suggests; nothing it drafts counts until you keep it.")}</p>
          <section className="pf-section" aria-labelledby="flow" id="flow-sec">
            <h2 className="set-h" id="flow">{tx("From plans to a priced bid")}<span className="set-h-n">{FLOW.length}</span></h2>
            <ol className="pf-guide-flow">
              {FLOW.map(([, t, d], i) => (
                <li key={t}><span className="pf-guide-n">{String(i + 1).padStart(2, "0")}</span><div><b>{t}</b><p>{d}</p></div></li>
              ))}
            </ol>
          </section>
          <section className="pf-section" aria-labelledby="keys">
            <h2 className="set-h" id="keys">{tx("Keyboard shortcuts · everywhere")}</h2>
            <KeyTable rows={GLOBAL_KEYS} />
          </section>
          <section className="pf-section" aria-labelledby="canvas">
            <h2 className="set-h" id="canvas">{tx("On the takeoff canvas · tools and editing")}</h2>
            <KeyTable rows={CANVAS_KEYS} cols={2} />
          </section>
          <p className="pf-note" style={{ gap: 16 }}>
            <Link to="/" className="ot-link">{tx("← Back to projects")}</Link>
            <Link to="/about" className="ot-link">{tx("About")}{" "}{prod.name}</Link>
          </p>
        </div>
      </div>
    </PageFrame>
  );
}
