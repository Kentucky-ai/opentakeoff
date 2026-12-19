import React, { useEffect, useRef, useState } from "react";
import { tx } from "../i18n/index.js";
import { matchBox } from "../lib/sweepThumb.js";
import {
  toggleMatch,
  questionState,
  plainSweepReason,
  answerQuestion,
  reopenQuestion,
  matchTag,
} from "../lib/sweepReview.js";

// Only render the two selected crops. A new cursor cancels stale PDF work.
// PDF pixels retain actual shading, text and line weights, including white masks.
function Crop({ loadPage, sheet, at, rect, rotation, caption }) {
  const ref = useRef(null);
  const [state, setState] = useState("loading");
  const [x, y] = at;
  useEffect(() => {
    let dead = false,
      task;
    setState("loading");
    const timer = setTimeout(async () => {
      try {
        const { page, scale } = await loadPage(sheet);
        if (dead) return;
        const box = matchBox([x, y], rect, 0.56, rotation);
        const k = 320 / box.w;
        const cv = document.createElement("canvas");
        cv.width = cv.height = 320;
        task = page.render({
          canvasContext: cv.getContext("2d"),
          viewport: page.getViewport({ scale }),
          transform: [k, 0, 0, k, -box.x0 * k, -box.y0 * k],
        });
        await task.promise;
        if (dead) return;
        ref.current.getContext("2d").drawImage(cv, 0, 0);
        setState("ready");
      } catch {
        if (!dead) setState("error");
      }
    }, 70);
    return () => {
      dead = true;
      clearTimeout(timer);
      task?.cancel();
    };
  }, [sheet, x, y, rect, rotation, loadPage]);
  return (
    <figure className="sw-crop">
      <figcaption>{caption}</figcaption>
      <div>
        <canvas
          width="320"
          height="320"
          ref={ref}
          style={{ visibility: state === "ready" ? "visible" : "hidden" }}
        />
        {state !== "ready" && (
          <span role="status">{state === "error" ? tx("Preview unavailable") : tx("Loading…")}</span>
        )}
      </div>
    </figure>
  );
}

export function SweepCompare({ seed, sheet, item, caption, loadPage }) {
  if (!item || !seed.seedRect || !loadPage) return null;
  return (
    <div className="sw-compare" data-sweep-compare>
      <Crop
        loadPage={loadPage}
        sheet={seed.key}
        rect={seed.seedRect}
        at={seed.seed.center}
        rotation={0}
        caption={tx("Example")}
      />
      <Crop
        loadPage={loadPage}
        key={JSON.stringify([sheet,item.at])}
        sheet={sheet}
        rect={seed.seedRect}
        at={item.at}
        rotation={item.transform?.rotation_deg ?? item.rotation ?? 0}
        caption={caption}
      />
    </div>
  );
}

function Inspector({ row, seed, loadPage, update }) {
  const s = row.review;
  const [kind, setKind] = useState(row.pending || !s.matches.length ? "withheld" : "matches");
  const firstOpen = s.withheld.findIndex(
    (_, i) => questionState(s, i) === "open" && (s.recount || !s.counted.withheld.includes(i)),
  );
  const [cursor, setCursor] = useState(kind === "withheld" ? Math.max(0, firstOpen) : 0);
  const list = s[kind],
    i = Math.min(cursor, list.length - 1),
    m = list[i];
  const q = kind === "withheld";
  const st = q ? questionState(s, i) : null;
  const excluded = s.removedMatches?.includes(i);
  const counted = !s.recount && s.counted?.[kind]?.includes(i);
  const off = !q && s.excludedTags?.includes(matchTag(s, i));
  function answer(verdict) {
    const next = answerQuestion({ ...s, qIndex: i }, verdict);
    update(next);
    let index = next.qIndex;
    for (let j = 0; j < list.length; j++) {
      if (questionState(next, index) === "open" && (s.recount || !s.counted.withheld.includes(index))) {
        setCursor(index);
        return;
      }
      index = (index + 1) % list.length;
    }
    setCursor(i);
  }
  function navigate(e) {
    if (!list.length || (e.key !== "ArrowRight" && e.key !== "ArrowLeft")) return;
    e.preventDefault();
    e.stopPropagation();
    setCursor((i + list.length + (e.key === "ArrowRight" ? 1 : -1)) % list.length);
  }
  return (
    <section className="sw-inspector" data-sweep-inspector tabIndex={0} onKeyDown={navigate}>
      <strong>{row.label}</strong>
      <div className="sw-line">
        {["matches", "withheld"].map((k) => (
          <button
            key={k}
            type="button"
            aria-pressed={k === kind}
            disabled={!s[k].length}
            onClick={() => {
              setKind(k);
              setCursor(k === "withheld" ? Math.max(0, firstOpen) : 0);
            }}
          >
            {k === "matches" ? tx("Matches") : tx("To review")} · {s[k].length}
          </button>
        ))}
      </div>
      {m && (
        <>
          <SweepCompare
            seed={seed}
            item={m}
            sheet={row.key}
            caption={q ? tx("To review") : tx("Match")}
            loadPage={loadPage}
          />
          <div className="sw-line">
            <button
              aria-label={tx("Previous placement")}
              onClick={() => setCursor((i + list.length - 1) % list.length)}
            >
              ←
            </button>
            <span style={{ flex: 1, textAlign: "center" }}>
              {i + 1} / {list.length}
            </span>
            <button aria-label={tx("Next placement")} onClick={() => setCursor((i + 1) % list.length)}>
              →
            </button>
          </div>
          {q && <span>{plainSweepReason(m.reason)}</span>}
          {counted ? (
            <span>{tx("Already counted")}</span>
          ) : off ? (
            <span>{tx("Tag excluded")}</span>
          ) : q ? (
            st === "open" ? (
              <div className="sw-line">
                <button data-set-accept onClick={() => answer("accepted")}>
                  {tx("Include")}
                </button>
                <button onClick={() => answer("dismissed")}>{tx("Dismiss")}</button>
              </div>
            ) : (
              <button onClick={() => update(reopenQuestion(s, i))}>
                {st === "accepted" ? tx("Included · reopen") : tx("Dismissed · reopen")}
              </button>
            )
          ) : (
            <button data-set-toggle onClick={() => update(toggleMatch(s, i))}>
              {excluded ? tx("Count it again") : tx("Leave this one out")}
            </button>
          )}
          {!row.checked && <b>{tx("This sheet is unchecked")}</b>}
        </>
      )}
    </section>
  );
}

export default function SweepSetReview({
  batch,
  plan,
  seed,
  setSeed,
  setBatch,
  loadPage,
  target,
  onKeep,
  onBack,
  onDiscard,
  discard,
  armed,
  canKeep,
  tag,
}) {
  const [active, setActive] = useState(null);
  const [filter, setFilter] = useState("");
  const [pending, setPending] = useState(false);
  const rows = plan.rows.filter(
    (r) => (!pending || (r.eligible && r.pending)) && r.label.toLowerCase().includes(filter.trim().toLowerCase()),
  );
  const shown = new Set(rows.map((r) => r.key));
  const focused = rows.find((r) => r.key === active);
  const hidden = plan.rows.filter((r) => r.checked && !shown.has(r.key)).length;
  const failed = plan.rows.filter((r) => r.error).length;
  const edit = (key, patch) =>
    setBatch((prev) =>
      prev?.rows ? { ...prev, rows: prev.rows.map((r) => (r.key === key ? { ...r, ...patch } : r)) } : prev,
    );
  const select = (checked) =>
    setBatch((prev) => ({
      ...prev,
      rows: prev.rows.map((r) =>
        shown.has(r.key)
          ? {
              ...r,
              checked: checked && !!((r.source && seed.seedCounted) || r.matches.length || r.withheld.length),
            }
          : r,
      ),
    }));
  return (
    <div className="sw-set" role="region" aria-label={tx("Count on all sheets")} data-sweep-all-review>
      <header className="sw-line">
        <strong>{batch.legend ? tx("Count from legend") : tx("All sheets")}</strong>
        <span>
          {plan.selected} / {plan.rows.length} {tx("selected")}
        </span>
        {!!failed && (
          <span>
            {failed} {tx("not searched")}
          </span>
        )}
        <span role="status">
          {plan.count} {tx("to keep")} · {plan.skipped} {tx("already counted")} · {plan.open} {tx("to check")}
        </span>
      </header>
      <div className="sw-main">
        <div className="sw-list">
          <div className="sw-line">
            <input
              type="search"
              placeholder={tx("Find a sheet")}
              aria-label={tx("Find a sheet")}
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            <button aria-pressed={pending} onClick={() => setPending(!pending)}>
              {tx("To check")}
            </button>
            <button onClick={() => select(true)}>{tx("Select visible")}</button>
            <button onClick={() => select(false)}>{tx("Clear visible")}</button>
          </div>
          {!!hidden && <small>{tx("{{n}} selected sheets outside the filter still count.", { n: hidden })}</small>}
          <div className="sw-rows" role="group" aria-label={tx("Sheets")}>
            {!rows.length && <p>{tx("No sheets match this filter")}</p>}
            {rows.map((r) => (
              <div
                key={r.key}
                data-sweep-sheet={r.key}
                className="sw-row"
                aria-current={r === focused || undefined}
              >
                <input
                  type="checkbox"
                  checked={!!r.checked}
                  disabled={
                    !r.eligible || !(r.matches.length || r.withheld.length || (r.source && seed.seedCounted))
                  }
                  aria-label={r.label}
                  onChange={() => edit(r.key, { checked: !r.checked })}
                />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <b>{r.label}</b>
                  {r.source ? (batch.legend ? tx(" (legend)") : tx(" (seed)")) : ""} —{" "}
                  {r.error ? tx("not searched") : tx("{{n}} matches", { n: r.matches.length })}
                  {r.eligible && !!r.pending && (
                    <span>
                      {" "}
                      · {r.pending} {tx("held")}
                    </span>
                  )}
                  {r.eligible && !!r.duplicates && (
                    <span>
                      {" "}
                      · {r.duplicates} {tx("already counted")}
                    </span>
                  )}
                  {r.source && r.eligible && seed.recount && (
                    <small>{tx("Counting existing markers again")}</small>
                  )}
                  {!!r.keep.excluded && r.eligible && (
                    <small>{tx("{{n}} left out", { n: r.keep.excluded })}</small>
                  )}
                  {r.note && <small>{r.note}</small>}
                  {(r.complete === false || r.candidates?.dropped > 0) && <small>{tx("Partial search")}</small>}
                  {!!r.suppressed && <small>{tx("{{n}} look-alikes hidden", { n: r.suppressed })}</small>}
                </div>
                {r.eligible && !!(r.matches.length || r.withheld.length) && (
                  <button aria-pressed={r === focused} onClick={() => setActive(r === focused ? null : r.key)}>
                    {tx("Review")}
                  </button>
                )}
                <strong>{r.checked ? r.n : "—"}</strong>
              </div>
            ))}
          </div>
        </div>
        {focused && (
          <Inspector
            key={focused.key}
            row={focused}
            seed={seed}
            loadPage={loadPage}
            update={(next) => {
              const { accepted, dismissed, removedMatches, qIndex } = next;
              const patch = { accepted, dismissed, removedMatches, qIndex };
              if (focused.source) setSeed((s) => ({ ...s, ...patch }));
              else edit(focused.key, patch);
            }}
          />
        )}
      </div>
      <footer className="sw-line">
        {target}
        <button data-set-keep disabled={!plan.count || !canKeep} onClick={onKeep}>
          {tx("Keep")} {plan.count}
          {tag ? tx(" as {{tag}}", { tag }) : ""}
        </button>
        <button onClick={onBack}>{tx("Back")}</button>
        <button onClick={onDiscard}>{discard}</button>
        {armed && <span role="alert">{tx("Press Esc again to dismiss this review")}</span>}
      </footer>
    </div>
  );
}
