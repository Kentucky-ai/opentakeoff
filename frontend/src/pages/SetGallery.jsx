// /dev/set — the set foundation gallery (signed-in only; a development page, not linked from the app).
// Every components/set/* piece with realistic construction content, in the light, dark and deep-dark looks, and a
// side-by-side check against the takeoff canvas's own chrome. The look switch is scoped to this page (it never
// changes the user's saved look); ?look=light|graphite|hud picks one for screenshots.
import { useMemo, useState } from "react";
import { getAppearance } from "../lib/workspaceAppearance.js";
import { formatMoney } from "../lib/displayFormat.js";
import { Icon } from "../brand/icons.jsx";
import {
  PageFrame, FrameBar, BarButton, BarRule, TitleBlock, SheetIndex, Inspector, Delta, RevisionCloud, Stamp, DraftingGrid,
  StatusMark, SetupChecklist, SetSheet, GlassBar, GlassButton, GlassRule, readinessTone, daysUntil, countdownWords,
  SetEmpty, EMPTY_DRAWINGS, DateCell, StageStrip, SheetThumb,
} from "../components/set/index.js";
import "./setGallery.css";

const LOOKS = [{ id: "light", label: "Light" }, { id: "graphite", label: "Dark" }, { id: "hud", label: "Deep dark" }];
const money = (v) => formatMoney(v, "USD");
const wholeMoney = (v) => money(v).replace(/\.00$/, "");

const DUE = new Date(2026, 10, 14);
const STAGES = [
  { id: "overview", number: "00", label: "Overview", status: "done" },
  { id: "documents", number: "01", label: "Documents", status: "done" },
  { id: "takeoff", number: "02", label: "Takeoff", status: "progress" },
  { id: "estimate", number: "03", label: "Estimate", status: "needs", count: 2 },
  { id: "proposal", number: "04", label: "Proposal", status: "none" },
];
const UTILITIES = [
  { id: "questions", label: "Questions", status: "needs", count: 3 },
  { id: "purchasing", label: "Purchasing", short: "Pu" },
  { id: "settings", label: "Settings" },
];

// Fictional estimate lines (no vendor prices): flooring for the Set E sample set.
const LINES = [
  { id: "cpt1", code: "09 68 13", item: "CPT-1 carpet tile, 24 × 24", qty: 1940, unit: "SF", rate: 4.85, state: "reviewed" },
  { id: "rb1", code: "09 65 13", item: "RB-1 rubber base, 4 in", qty: 447, unit: "LF", rate: 3.35, state: "needs", delta: 2,
    changes: ["takeoff moved 412 → 447 LF (Addendum 2)", "unit price $3.10 → $3.35"] },
  { id: "cptt1", code: "09 68 13", item: "CPTT-1 carpet tile, walk-off", qty: 354, unit: "SF", rate: 6.4, state: "draft" },
];
const CLOUDED = [
  { id: "lvt2", code: "09 65 19", item: "LVT-2 luxury vinyl tile", qty: 1126, unit: "SF", rate: 5.2, state: "needs", delta: 1,
    changes: ["two rooms added on A101 (Addendum 2)"] },
  { id: "ft1", code: "09 65 13", item: "FT-1 floor transition strip", qty: 6, unit: "EA", rate: 18.5, state: "needs", delta: 1,
    changes: ["count 4 → 6 EA (Addendum 2)"] },
];
const ALL = [...LINES, ...CLOUDED];

const CHECKLIST = [
  { id: "company", label: "Company and region", detail: "US · USD · imperial", done: true, onClick: () => {} },
  { id: "trades", label: "Trades you bid", detail: "Flooring, Painting, Acoustic ceilings", done: true, onClick: () => {} },
  { id: "prices", label: "Replace sample prices", detail: "Flooring starter kit — still marked sample", count: 23, onClick: () => {} },
  { id: "labor", label: "Crew rates and burden", detail: "One blended rate is fine to start", onClick: () => {} },
  { id: "proposal", label: "Proposal terms and logo", onClick: () => {} },
  { id: "team", label: "Invite your team", detail: "Admin · Estimator · Reviewer", onClick: () => {} },
];

const SETUP_STEPS = [
  { id: "company", number: "G-001", label: "Company", status: "done" },
  { id: "trades", number: "G-002", label: "Trades", status: "progress" },
  { id: "cost", number: "G-003", label: "Cost data", status: "none" },
  { id: "import", number: "G-004", label: "Import", status: "none" },
  { id: "labor", number: "G-006", label: "Labor", status: "needs", count: 1 },
  { id: "markups", number: "G-007", label: "Markups & tax", status: "none" },
];

function LineStatus({ line }) {
  if (line.state === "reviewed") return <Stamp kind="reviewed" size="sm" />;
  if (line.state === "needs") return <span className="set-cell-flex"><StatusMark status="needs" decorative />Needs review</span>;
  return <span className="set-cell-flex" style={{ color: "var(--ink-muted)" }}><StatusMark status="progress" decorative />Draft</span>;
}

function LineRows({ lines, selected, toggle, open, active }) {
  return lines.map((l) => (
    <tr key={l.id} aria-selected={selected.has(l.id)} data-active={active === l.id ? "" : undefined}
      onClick={() => open(l.id)} style={{ cursor: "pointer" }}>
      <td data-check="">
        <input type="checkbox" checked={selected.has(l.id)} onChange={() => toggle(l.id)} onClick={(e) => e.stopPropagation()}
          aria-label={`Select ${l.item}`} />
      </td>
      <td data-code="">{l.code}</td>
      <td><button type="button" className="setg-linkish" title={l.item} onClick={(e) => { e.stopPropagation(); open(l.id); }}>{l.item}</button></td>
      <td data-num=""><span className="set-cell-flex">{l.delta && <Delta count={l.delta} changes={l.changes} size="sm" />}{l.qty.toLocaleString()}</span></td>
      <td data-code="">{l.unit}</td>
      <td data-num="">{money(l.rate)}</td>
      <td data-num="">{money(l.qty * l.rate)}</td>
      <td><LineStatus line={l} /></td>
    </tr>
  ));
}

function Cols() {
  return (
    <colgroup>
      <col style={{ width: 36 }} /><col style={{ width: 90 }} /><col /><col style={{ width: 100 }} />
      <col style={{ width: 48 }} /><col style={{ width: 84 }} /><col style={{ width: 104 }} /><col style={{ width: 136 }} />
    </colgroup>
  );
}

function EstimateDemo({ open, active }) {
  const [selected, setSelected] = useState(() => new Set(["rb1", "lvt2"]));
  const toggle = (id) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const subtotal = ALL.reduce((a, l) => a + l.qty * l.rate, 0);
  return (
    <div className="set-table-wrap">
      <table className="set-table" data-fixed="">
        <Cols />
        <thead>
          <tr><th data-check=""><span className="set-sr">Select</span></th><th>Code</th><th>Item</th><th data-num="">Quantity</th><th>Unit</th>
            <th data-num="">Unit cost</th><th data-num="">Total</th><th>Status</th></tr>
        </thead>
        <tbody>
          <tr data-group=""><td colSpan={8}>Flooring · resilient and carpet<span className="set-group-sum">{money(subtotal)}</span></td></tr>
          <LineRows lines={LINES} selected={selected} toggle={toggle} open={open} active={active} />
        </tbody>
      </table>
      <div className="setg-cloud-gap">
        <RevisionCloud delta={2} label="Addendum 2" changes={["LVT-2 two rooms added on A101", "FT-1 count 4 → 6 EA"]} since="the last review">
          <table className="set-table" data-fixed="">
            <Cols />
            <tbody><LineRows lines={CLOUDED} selected={selected} toggle={toggle} open={open} active={active} /></tbody>
          </table>
        </RevisionCloud>
      </div>
      {selected.size > 0 && (
        <GlassBar label="Selected lines" floating>
          <span className="set-glass-count">{selected.size} selected</span>
          <GlassRule />
          <GlassButton primary>Mark reviewed</GlassButton>
          <GlassButton>Reassign</GlassButton>
          <GlassButton>Set waste</GlassButton>
          <GlassRule />
          <GlassButton onClick={() => setSelected(new Set())} aria-label="Clear selection"><Icon name="close" size={15} /></GlassButton>
        </GlassBar>
      )}
    </div>
  );
}

function Section({ n, title, children, note }) {
  return (
    <section className="setg-section" aria-labelledby={`setg-${n}`}>
      <h2 className="set-h" id={`setg-${n}`}><span className="set-h-n">{n}</span>{title}</h2>
      {note && <p className="setg-note">{note}</p>}
      {children}
    </section>
  );
}

function CanvasCheck() {
  // The canvas's own chrome, rebuilt from the same tokens, beside the set components.
  return (
    <div className="setg-pair">
      <figure className="setg-fig">
        <div className="setg-stage">
          <FrameBar lead={<BarButton data-icon="" aria-label="Back"><Icon name="chevronLeft" size={18} /></BarButton>}
            title="Set E" sub="Saved"
            actions={<><BarButton><Icon name="list" size={16} />Estimate</BarButton><button type="button" className="ot-btn ot-btn-primary ot-btn-sm">Keep 76</button></>} />
          <div className="setg-stage-sheet">
            <GlassBar label="Canvas tools (sample)" className="setg-tools">
              <GlassButton aria-pressed="true" aria-label="Select"><Icon name="select" size={18} /></GlassButton>
              <GlassButton aria-label="Area"><Icon name="area" size={18} /></GlassButton>
              <GlassButton aria-label="Linear"><Icon name="linear" size={18} /></GlassButton>
              <GlassButton aria-label="Count"><Icon name="count" size={18} /></GlassButton>
              <GlassRule />
              <GlassButton aria-label="Undo"><Icon name="undo" size={18} /></GlassButton>
            </GlassBar>
            <GlassBar label="Suggestions (sample)" className="setg-legend">
              <span className="set-glass-count">Suggested · 76</span>
              <GlassButton aria-pressed="true">Show only suggestions</GlassButton>
              <GlassButton primary>Review</GlassButton>
            </GlassBar>
          </div>
        </div>
        <figcaption>The takeoff canvas: graphite bar, charcoal glass, teal pressed face.</figcaption>
      </figure>
      <figure className="setg-fig">
        <div className="setg-page">
          <TitleBlock density="compact" label="Project summary (sample)" cells={[
            { label: "Bid total", value: wholeMoney(186420) },
            { label: "Readiness", value: "7 / 11", tone: "needs" },
          ]} />
          <div className="setg-page-row">
            <SheetIndex label="Stages (sample)" items={STAGES.slice(2, 5)} current="estimate" collapsible={false} />
            <div className="setg-page-side">
              <GlassBar label="Review (sample)">
                <GlassButton aria-pressed="true">Changed <span className="set-glass-kbd">2</span></GlassButton>
                <GlassButton primary>Review</GlassButton>
              </GlassBar>
              <div className="setg-inline">RB-1 rubber base <Delta count={2} changes="takeoff moved 412 → 447 LF" /> <Stamp kind="reviewed" size="sm" /></div>
            </div>
          </div>
        </div>
        <figcaption>The set on any page: same bar, same glass, same teal — plus rules, marks and deltas.</figcaption>
      </figure>
    </div>
  );
}

function LookPane({ look, label }) {
  return (
    <div className="premium-workspace setg-look" data-workspace-look={look}>
      <FrameBar title="Set E" sub={label} actions={<BarButton aria-pressed="true">Estimate</BarButton>} />
      <TitleBlock density="compact" label={`${label} sample`} cells={[
        { label: "Bid due", value: "Nov 14", note: "in 14 days" },
        { label: "Readiness", value: "7 / 11", tone: "needs" },
      ]} />
      <div className="setg-look-body">
        <SheetIndex label={`${label} stages`} items={STAGES.slice(1, 5)} current="estimate" collapsible={false} />
        <div className="setg-look-side">
          <div className="setg-look-col">
            <div className="setg-inline"><StatusMark status="none" /><StatusMark status="progress" /><StatusMark status="done" /><StatusMark status="needs" count={3} /></div>
            <div className="setg-inline">RB-1 rubber base <Delta count={2} changes="price changed" /></div>
            <div className="setg-inline"><Stamp kind="approved" size="sm" /><Stamp kind="sent" size="sm" /></div>
            <GlassBar label={`${label} glass`}><GlassButton aria-pressed="true">Takeoff</GlassButton><GlassButton>Schedules</GlassButton><GlassButton primary>Review</GlassButton></GlassBar>
          </div>
          <DraftingGrid className="setg-look-grid" framed><span>Proposal preview</span></DraftingGrid>
        </div>
      </div>
    </div>
  );
}

function InspectorTabs(line) {
  if (!line) return [];
  return [
    { id: "details", label: "Details", content: (
      <>
        <dl className="set-fields">
          <dt>Code</dt><dd data-num="">{line.code}</dd>
          <dt>Trade</dt><dd>Flooring</dd>
          <dt>Quantity</dt><dd data-num="">{line.delta && <Delta count={line.delta} changes={line.changes} size="sm" />}{line.qty.toLocaleString()} {line.unit}</dd>
          <dt>Waste</dt><dd data-num="">5 %</dd>
          <dt>Unit cost</dt><dd data-num="">{money(line.rate)}</dd>
          <dt>Labor</dt><dd data-num="">0.025 hr/{line.unit}</dd>
          <dt>Total</dt><dd data-num=""><b>{money(line.qty * line.rate)}</b></dd>
        </dl>
        <p className="setg-note">Overrides stay on the estimate line; the takeoff is never changed from here.</p>
      </>
    ) },
    { id: "source", label: "Source", content: (
      <div className="setg-source">
        <DraftingGrid framed className="setg-source-well"><span className="setg-mono">A101</span><span>Floor plan · rooms 104–112</span></DraftingGrid>
        <a className="ot-link" href="#source">Open on sheet A101 <Icon name="arrowRight" size={14} /></a>
      </div>
    ) },
    { id: "history", label: "History", count: 3, content: (
      <ol className="setg-history">
        <li><Delta count={2} changes={line.changes || "changed"} size="sm" /><div><b>Oct 30</b> Takeoff moved 412 → 447 LF<span>Addendum 2 · A101</span></div></li>
        <li><Stamp kind="reviewed" size="sm" date="Oct 28" by="DE" /><div><b>Oct 28</b> Reviewed<span>Dana Estimator</span></div></li>
        <li><StatusMark status="progress" /><div><b>Oct 26</b> Drafted from the takeoff<span>Suggested, kept by DE</span></div></li>
      </ol>
    ) },
    { id: "used", label: "Used in", count: 2, content: (
      <dl className="set-fields">
        <dt>Proposal</dt><dd>Resilient flooring</dd>
        <dt>Alternate</dt><dd>Alt 1 · upgrade base to 6 in</dd>
      </dl>
    ) },
  ];
}

// Art direction (2026-10-31): the type scale, the spacing rhythm, the designed states, the skeleton and the empty-state
// pattern — the tokens every page uses (styles/set.css, "Art direction").
const TYPE_SCALE = [
  ["set-t-display", "Display", "28 / 32 · 600 · page title only", "Set E"],
  ["set-t-title", "Title", "20 / 26 · 600", "Estimate"],
  ["set-t-heading", "Heading", "16 / 22 · 600", "Markups and tax"],
  ["set-t-body", "Body", "14 / 20 · 400", "Every trade you bid, measured on the real drawings."],
  ["set-t-secondary", "Secondary", "13 / 18 · 400", "Nov 14 · in 14 days"],
  ["set-t-label", "Label", "12 / 16 · 500", "Bid due"],
];
const SPACES = [["1", 4], ["2", 8], ["3", 12], ["4", 16], ["5", 24], ["6", 32], ["7", 40]];
const EMPTY_COPY = {
  plan: ["No projects yet", "Drop a plan set to start one.", "Choose plan files"],
  sheet: ["No documents yet", "Upload the plan set and the specs.", "Upload documents"],
  inbox: ["No mail yet", "Connect your mailbox to receive bid invites and RFI replies.", "Connect my mailbox"],
  search: ["Nothing matches", "Try fewer words, or clear the filters.", "Clear filters"],
  bids: ["No open bids", "A bid starts as a project with a due date.", "New project"],
  team: ["No one assigned", "Projects show here by estimator.", "Assign an estimator"],
  done: ["All reviewed", "Every line has been reviewed.", "Open the proposal"],
  error: ["The estimate didn't load", "The server didn't answer in time.", "Try again"],
};

function ArtDirection() {
  return (
    <div className="setg-art">
      <div className="setg-type">
        {TYPE_SCALE.map(([cls, name, spec, sample]) => (
          <div key={cls} className="setg-type-row">
            <span className="set-t-label">{name}<span className="set-t-secondary"> · {spec}</span></span>
            <span className={cls}>{sample}</span>
          </div>
        ))}
        <div className="setg-type-row">
          <span className="set-t-label">Numeric<span className="set-t-secondary"> · body face, tabular figures; mono 13 / 18 for codes and quantities in tables</span></span>
          <span className="set-t-heading set-t-num">$9,409.00 · 1,940 SF <span className="set-t-code" style={{ color: "var(--ink-muted)" }}>09 65 13 · A101</span></span>
        </div>
      </div>

      <div className="setg-spaces" aria-label="Spacing scale">
        {SPACES.map(([n, px]) => (
          <div key={n} className="setg-space"><i style={{ width: px, height: px }} /><span className="set-t-secondary">--set-s-{n} · {px}</span></div>
        ))}
        <span className="set-t-secondary">Gutters 32 / 24 (≤ 1100) / 16 (phone) · sections 40 · related 8–12</span>
      </div>

      <div className="setg-states" aria-label="States">
        <span className="set-t-label">States</span>
        <div className="setg-inline">
          <button type="button" className="ot-btn ot-btn-primary">Send proposal</button>
          <button type="button" className="ot-btn" data-demo="hover">Hover</button>
          <button type="button" className="ot-btn" data-demo="pressed">Pressed</button>
          <button type="button" className="ot-btn" data-demo="focus">Focus</button>
          <span title="Nothing to send: 3 lines still need a price"><button type="button" className="ot-btn" disabled>Disabled — says why on hover</button></span>
        </div>
      </div>

      <div aria-label="List parts" className="setg-states">
        <span className="set-t-label">List parts — date cell · cover sheet · stage strip (00 Overview → 04 Proposal) · one action</span>
        <div className="setg-inline" style={{ gap: 32, alignItems: "center" }}>
          <DateCell date={new Date(2026, 10, 4)} urgency="in 4 days" tone="needs" />
          <DateCell date={new Date(2026, 9, 30)} urgency="1 day late" tone="error" />
          <SheetThumb />
          <StageStrip marks={[["Overview", "done"], ["Documents", "done"], ["Takeoff", "progress"], ["Estimate", "needs"], ["Proposal", "none"]].map(([label, status]) => ({ id: label, label, status }))} current="Estimate" />
          <StageStrip marks={["Overview", "Documents", "Takeoff", "Estimate", "Proposal"].map((label) => ({ id: label, label, status: "done" }))} end={<Stamp kind="won" size="sm">Won</Stamp>} />
          <button type="button" className="ot-btn ot-btn-sm">Price 2 lines</button>
        </div>
      </div>

      <div aria-label="Skeleton">
        <span className="set-t-label">Skeleton — in the final layout</span>
        <div className="set-table-wrap" style={{ marginTop: 8 }} aria-busy="true">
          <table className="set-table" data-fixed=""><thead><tr><th style={{ width: "20%" }}>Due</th><th>Bid</th><th style={{ width: "16%" }} data-num="">Total</th></tr></thead>
            <tbody className="set-enter">{[70, 55, 62].map((w, i) => (
              <tr key={i}><td><span className="set-skel" style={{ width: "60%" }} /></td><td><span className="set-skel" style={{ width: `${w}%` }} /></td><td data-num=""><span className="set-skel" style={{ width: "50%" }} /></td></tr>
            ))}</tbody>
          </table>
        </div>
      </div>

      <div className="setg-empties" aria-label="Empty states">
        {EMPTY_DRAWINGS.map((d) => {
          const [title, body, action] = EMPTY_COPY[d] || ["Nothing here", "", "Continue"];
          return <SetEmpty key={d} drawing={d} size="inline" framed tone={d === "error" ? "error" : undefined} title={title} body={body}
            action={<button type="button" className={`ot-btn${d === "error" ? "" : " ot-btn-primary"} ot-btn-sm`}>{action}</button>} />;
        })}
      </div>
    </div>
  );
}

export default function SetGallery() {
  const initialLook = useMemo(() => {
    const q = new URLSearchParams(window.location.search).get("look");
    return LOOKS.some((l) => l.id === q) ? q : getAppearance();
  }, []);
  const [look, setLook] = useState(initialLook);
  const [stage, setStage] = useState("estimate");
  const [lineId, setLineId] = useState("rb1");
  const [checklistOpen, setChecklistOpen] = useState(true);
  const [trades, setTrades] = useState(() => new Set(["Flooring", "Painting", "Acoustic ceilings"]));
  const line = ALL.find((l) => l.id === lineId);
  const days = daysUntil(DUE);

  const bar = (
    <FrameBar
      lead={<a className="set-bar-btn" data-icon="" href="/" aria-label="Back to projects"><Icon name="chevronLeft" size={18} /></a>}
      title="Set E" sub="Set foundation · design gallery"
      actions={<>
        <BarButton aria-pressed={!!line} onClick={() => setLineId(line ? null : "rb1")}><Icon name="sidebar" size={16} />Inspector</BarButton>
        <BarRule />
        <button type="button" className="ot-btn ot-btn-primary ot-btn-sm">Send proposal</button>
      </>}>
      <div className="set-bar-group" role="radiogroup" aria-label="Look">
        {LOOKS.map((l) => (
          <button key={l.id} type="button" role="radio" aria-checked={look === l.id} className="set-bar-btn" onClick={() => setLook(l.id)}>{l.label}</button>
        ))}
      </div>
    </FrameBar>
  );

  return (
    <div className="premium-workspace setg-root" data-workspace-look={look}>
      <PageFrame scroll="page" bar={bar} mainLabel="Set components"
        titleBlock={{
          label: "Bid summary",
          cells: [
            { label: "Project", value: "Set E", note: "Bid 2026-114", lead: true },
            { label: "Client / GC", value: "County Facilities", note: "via Kessler Bros." },
            { label: "Bid due", value: "Nov 14", note: countdownWords(days) || "in 14 days", title: "Friday, November 14 · 2:00 pm" },
            { label: "Bid total", value: wholeMoney(186420) },
            { label: "Readiness", value: "7 / 11", note: "4 open", tone: readinessTone(7, 11), onClick: () => setChecklistOpen(true), title: "Open the readiness checks" },
            { label: "Stage", value: "03 Estimate", status: "needs" },
          ],
          actions: <><button type="button" className="ot-btn ot-btn-sm">Bid sheet</button><button type="button" className="ot-btn ot-btn-primary ot-btn-sm">Review 2 changes</button></>,
        }}
        index={<SheetIndex label="Project" heading="Project" items={STAGES} secondary={UTILITIES} current={stage} onSelect={setStage} />}
        inspector={
          <Inspector placement="inline" open={!!line} onClose={() => setLineId(null)} eyebrow="Estimate line"
            title={line?.item} subtitle={line ? `${line.code} · Flooring · ${line.qty.toLocaleString()} ${line.unit}` : ""}
            tabs={InspectorTabs(line)}
            footer={<><button type="button" className="ot-btn ot-btn-sm">Open on sheet</button><button type="button" className="ot-btn ot-btn-primary ot-btn-sm">Mark reviewed</button></>} />
        }>
        <div className="setg-main">
          <Section n="01" title="Estimate — table, deltas, revision cloud, bulk bar"
            note="Rows are 40 px on hairlines with 14 px cells; codes, quantities and money in a dense table in mono (title-block numbers stay in the body face). △ shows what changed since review; Addendum 2's lines sit in a revision cloud. Select rows for the glass bulk bar; click a line for the inspector.">
            <EstimateDemo open={setLineId} active={lineId} />
          </Section>

          <Section n="02" title="Title block — any page"
            note="The same ruled header on a list page. Cells wrap onto ruled rows on narrow screens.">
            <TitleBlock label="Bids summary" cells={[
              { label: "Bids", value: "Open bids", lead: true, note: "All trades" },
              { label: "Due this week", value: "3", tone: "needs", note: "1 tomorrow" },
              { label: "In progress", value: "12" },
              { label: "Pipeline", value: wholeMoney(1243800) },
              { label: "Win rate", value: "31 %", note: "last 90 days" },
            ]} actions={<button type="button" className="ot-btn ot-btn-sm"><Icon name="plus" size={15} />New bid</button>} />
          </Section>

          <Section n="03" title="Status marks, deltas and stamps">
            <div className="setg-specimens">
              <div className="setg-spec">
                <span className="set-label">Status marks</span>
                <ul className="setg-marks">
                  <li><StatusMark status="none" decorative />Not started</li>
                  <li><StatusMark status="progress" decorative />In progress</li>
                  <li><StatusMark status="done" decorative />Done</li>
                  <li><StatusMark status="needs" count={3} decorative />Needs you</li>
                </ul>
              </div>
              <div className="setg-spec">
                <span className="set-label">Deltas</span>
                <div className="setg-inline">
                  <Delta count={1} changes="unit price $3.10 → $3.35" />
                  <Delta count={2} changes={["takeoff moved 412 → 447 LF", "unit price changed"]} />
                  <Delta count={14} changes="14 lines changed by Addendum 3" since="sent" />
                  <Delta count={2} size="sm" changes="price changed" onClick={() => setLineId("rb1")} />
                </div>
                <span className="setg-hint">Hover or focus for what changed.</span>
              </div>
              <div className="setg-spec setg-spec-wide">
                <span className="set-label">Stamps — final states only</span>
                <div className="setg-inline setg-stamps">
                  <Stamp kind="reviewed" date="Oct 31" by="DE" />
                  <Stamp kind="sent" date="Nov 12" />
                  <Stamp kind="won" date="Dec 02" />
                  <Stamp kind="lost" date="Dec 02">Lost · price</Stamp>
                  <Stamp kind="approved" />
                  <Stamp kind="reviewed" size="sm" />
                </div>
              </div>
            </div>
          </Section>

          <Section n="04" title="Setup checklist and the drafting grid">
            <div className="setg-two">
              {checklistOpen ? (
                <SetupChecklist title="Finish setting up" items={CHECKLIST} onDismiss={() => setChecklistOpen(false)} />
              ) : (
                <button type="button" className="ot-btn" onClick={() => setChecklistOpen(true)}>Show the setup checklist</button>
              )}
              <DraftingGrid className="setg-empty" framed>
                <span className="set-label">Purchasing</span>
                <p className="setg-empty-title">No quotes requested yet</p>
                <p className="setg-empty-body">Send an RFQ for any line and compare quotes side by side before you price it.</p>
                <button type="button" className="ot-btn ot-btn-sm"><Icon name="rfq" size={15} />Request a quote</button>
              </DraftingGrid>
            </div>
          </Section>

          <Section n="05" title="Setup sheet — onboarding layout">
            <div className="setg-sheet-frame">
              <SetSheet steps={SETUP_STEPS} current="trades" onSelect={() => {}} indexLabel="Setup" number="G-002" title="Trades you bid"
                lead="Pick every trade you bid. Each one brings its own measures, starter conditions and the schedules it reads."
                footer={<><button type="button" className="ot-btn ot-btn-ghost">Back</button><button type="button" className="ot-btn ot-btn-ghost">Skip for now</button><button type="button" className="ot-btn ot-btn-primary">Continue</button></>}
                preview={
                  <div className="setg-preview">
                    {[...trades].map((t) => (
                      <div key={t} className="setg-preview-trade">
                        <b>{t}</b>
                        <span>{t === "Flooring" ? "Area · Linear · Count — finish schedule" : t === "Painting" ? "Area · Linear — room finish schedule" : "Area · Count — reflected ceiling plan"}</span>
                      </div>
                    ))}
                    {!trades.size && <span className="setg-hint">Pick a trade to see what it sets up.</span>}
                  </div>
                }>
                <fieldset className="setg-choices">
                  <legend className="set-sr">Trades</legend>
                  {["Flooring", "Painting", "Acoustic ceilings", "Drywall", "Concrete", "Roofing"].map((t) => (
                    <label key={t} className="setg-choice">
                      <input type="checkbox" checked={trades.has(t)} onChange={() => setTrades((s) => { const n = new Set(s); n.has(t) ? n.delete(t) : n.add(t); return n; })} />
                      <span>{t}</span>
                    </label>
                  ))}
                </fieldset>
              </SetSheet>
            </div>
          </Section>

          <Section n="06" title="With the canvas — same product"
            note="Left: the canvas's chrome. Right: the set on an ordinary page. Same graphite, same glass, same teal.">
            <CanvasCheck />
          </Section>

          <Section n="07" title="Art direction — type, spacing, states, skeleton, empty states"
            note="One type scale (Display → Label, numbers in tabular figures), a 4 / 8 px rhythm, designed focus / hover / pressed / disabled states, skeletons in the final layout, and one empty-state pattern: a fine line drawing, one sentence, one action.">
            <ArtDirection />
          </Section>

          <Section n="08" title="Looks — light, dark, deep dark">
            <div className="setg-looks">
              {LOOKS.map((l) => <LookPane key={l.id} look={l.id} label={l.label} />)}
            </div>
          </Section>
        </div>
      </PageFrame>
    </div>
  );
}
