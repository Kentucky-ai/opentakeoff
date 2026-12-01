// The readiness drawer (redesign v2 §4): the checks a bid passes before it goes to a client, opened from the title
// block's Readiness cell. A check ticks only when the project's own data says so (lib/projectWorkspace.js
// readinessChecks, over the server's client-document gate). You step through the open ones — "Show me" lands on the
// exact block that fixes it, and the drawer stays open beside the page (wide screens) so the next one is one click.
// Blocking items keep a client document from going out; the others are checked and acknowledged when sending.
import { useEffect, useMemo, useState } from "react";
import { Inspector, StatusMark } from "../../components/set/index.js";
import { applicable, openChecks, readinessSummary } from "../../lib/projectWorkspace.js";
import { plural } from "../../lib/vocabulary.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function ReadinessDrawer({ open, onClose, checks, loading, error, onRefresh, onGo, sent = false }) {
  const sum = useMemo(() => readinessSummary(checks || []), [checks]);
  const openItems = openChecks(checks);
  // checks that pass vacuously until the estimate has lines: listed apart, never counted (lib/projectWorkspace.js)
  const notYet = (checks || []).filter((c) => c.na);
  const [at, setAt] = useState(null);
  useEffect(() => { if (open) setAt(sum.next?.id || null); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const idx = openItems.findIndex((c) => c.id === at);
  const step = (d) => {
    if (!openItems.length) return;
    const next = openItems[(Math.max(0, idx) + d + openItems.length) % openItems.length];
    setAt(next.id);
    onGo(next);
  };
  // J / K step through the open checks while the drawer has focus
  const onKey = (e) => {
    if (e.target.matches?.("input, textarea, select")) return;
    if (e.key === "j" || e.key === "J") { e.preventDefault(); step(1); }
    if (e.key === "k" || e.key === "K") { e.preventDefault(); step(-1); }
  };
  const pct = sum.total ? sum.done / sum.total : 0;
  const head = sent ? "The bid went out. This is what it was checked against."
    : sum.blocking ? `${plural(sum.blocking, "item")} block${sum.blocking === 1 ? "s" : ""} a client bid; ${plural(sum.warnings, "other")} to check.`
    : sum.warnings ? `Nothing blocks the bid. ${plural(sum.warnings, "item")} to check and acknowledge when you send.`
    : "Every check passes. The proposal can go out.";
  return (
    <Inspector open={open} onClose={onClose} placement="fixed" eyebrow={tx("Readiness")} title={tx("{{done}} of {{total}} checks pass", { done: sum.done, total: sum.total })}
      subtitle={head} className="pw-readiness"
      footer={<>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onRefresh} disabled={loading}>{loading ? tx("Checking…") : tx("Check again")}</button>
        <span className="pw-spacer" />
        <button type="button" className="ot-btn ot-btn-sm" disabled={!openItems.length} onClick={() => step(-1)} aria-label={tx("Previous open item")} title={tx("Previous (K)")}>‹</button>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!openItems.length} onClick={() => step(1)} title={tx("Next open item (J)")}>
          {idx < 0 ? tx("Show me the first") : tx("Next open item")}</button>
      </>}>
      <div onKeyDown={onKey}>
        <svg className="pw-rd-rule" height="7" role="progressbar" aria-valuemin={0} aria-valuemax={sum.total} aria-valuenow={sum.done} aria-label={tx("{{done}} of {{total}} checks pass", { done: sum.done, total: sum.total })}>
          <line className="set-check-base" x1="0" y1="5.5" x2="100%" y2="5.5" />
          {Array.from({ length: sum.total + 1 }, (_, i) => {
            const x = `${sum.total ? (i / sum.total) * 100 : 0}%`;
            return <line key={i} className="set-check-tick" data-on={i <= sum.done ? "" : undefined} x1={x} y1="1" x2={x} y2="5.5" />;
          })}
          <line className="set-check-ink" x1="0" y1="5.5" x2="100%" y2="5.5" pathLength="100" strokeDasharray="100 100" strokeDashoffset={100 - pct * 100} />
        </svg>
        {error && <p className="pw-rd-err" role="alert"><Tx k={"The server check did not load (<0/>). Client documents stay internal drafts until it does."} c={[error]} /></p>}
        {/* each row: the mark, then the title on its own line across the drawer's width, its detail, its severity and the
            action under them — a long action beside the title wrapped it to three lines (e2e round 3) */}
        <ol className="pw-rd-list">
          {applicable(checks).map((c) => {
            const current = c.id === at;
            return (
              <li key={c.id} className="pw-rd-item" data-done={c.done ? "" : undefined} data-current={current ? "" : undefined} data-blocking={c.blocking ? "" : undefined}>
                <StatusMark status={c.done ? "done" : c.blocking ? "needs" : "none"} label={c.label} />
                <div className="pw-rd-text">
                  <span className="pw-rd-label">{c.label}{!c.done && c.count ? <span className="pw-rd-n">{c.count}</span> : null}</span>
                  {!c.done && c.detail && <span className="pw-rd-detail">{c.detail}</span>}
                  {!c.done && <span className="pw-rd-sev">{c.blocking ? tx("Blocks a client bid") : tx("Check before sending")}</span>}
                  {!c.done && <span className="pw-rd-act"><button type="button" className="ot-btn ot-btn-sm" onClick={() => { setAt(c.id); onGo(c); }}
                    aria-label={`${c.action}: ${c.label}`}>{c.action}</button></span>}
                </div>
              </li>
            );
          })}
        </ol>
        {notYet.length > 0 && <section className="pw-rd-na" aria-labelledby="pw-rd-na-h">
          <h3 id="pw-rd-na-h" className="pw-rd-na-h">{tx("Not yet applicable ·")}{" "}{notYet.length}</h3>
          <p className="pw-rd-na-why">{tx("These pass with nothing to judge until the estimate has lines, so they are not counted yet.")}</p>
          <ul className="pw-rd-list">
            {notYet.map((c) => <li key={c.id} className="pw-rd-item" data-na="">
              <StatusMark status="none" label={tx("{{label}}: not yet applicable", { label: c.label })} />
              <div className="pw-rd-text"><span className="pw-rd-label">{c.label}</span>{c.detail && <span className="pw-rd-detail">{c.detail}</span>}</div>
            </li>)}
          </ul>
        </section>}
        <p className="pw-rd-keys">{tx("J / K step through the open items.")}</p>
      </div>
    </Inspector>
  );
}
