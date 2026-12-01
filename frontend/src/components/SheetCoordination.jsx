// Sheet claims and hard sheet locks on the plans (backend collab/claims.py, lib/sheetLocks.js):
//  • SheetLockControl — the chip beside the sheet name: lock / claim / unlock / hand over, or who holds it.
//  • SheetLockBanner  — the read-only notice on a sheet a teammate holds ("Locked by tester · 12 min · Request access"),
//                       and for the holder, who is asking for it.
//  • SheetBadge       — the compact mark on a tab, a switcher row, a gallery card and a Documents card.
// Files mode (one person): the hook reports enabled: false and every part renders nothing.
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../brand/icons.jsx";
import { toast } from "../lib/toast.js";
import { promptDialog, confirmDialog } from "../lib/dialogs.js";
import { claimable, claimsFor, firstName, heldSeconds, lockFor, lockLine, sheetBadge } from "../lib/sheetLocks.js";
import "../styles/coordination.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const failed = (error) => toast.warn(error?.detail?.message || error?.message || tx("That didn't save. Try again."));

export function SheetBadge({ state, sheetId, compact = false }) {
  const badge = sheetBadge(state, sheetId);
  if (!badge) return null;
  return (
    <span className="cx-badge" data-kind={badge.kind} data-tone={badge.tone} data-compact={compact || undefined} title={badge.title} aria-label={badge.title}>
      <Icon name={badge.kind === "lock" ? "lock" : "flag"} size={11} />
      {!compact && <span className="cx-badge-text">{badge.text}</span>}
    </span>
  );
}

function Menu({ anchor, onClose, children }) {
  const panel = useRef(null);
  const [at, setAt] = useState(null);
  useEffect(() => {
    const r = anchor.current?.getBoundingClientRect();
    if (r) { const w = 280; setAt({ left: Math.max(8, Math.min(r.left, window.innerWidth - w - 8)), top: r.bottom + 6, width: w }); }
    const away = (e) => { if (!panel.current?.contains(e.target) && !anchor.current?.contains(e.target)) onClose(); };
    const esc = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [anchor, onClose]);
  if (!at) return null;
  return createPortal(<div ref={panel} role="menu" className="cx-menu" style={{ left: at.left, top: at.top, width: at.width }}>{children}</div>, document.body);
}

const Item = ({ onClick, children, hint, tone }) => (
  <button type="button" role="menuitem" className="cx-menu-item" data-tone={tone} onClick={onClick}>
    <span>{children}</span>{hint && <small>{hint}</small>}
  </button>
);

// The chip beside the sheet name. `packages` are the project's work packages (any trade from the trade catalog:
// roofing, electrical, HVAC, plumbing, flooring...); the one the person is working (`activeId`) is offered first.
export function SheetLockControl({ locks, sheetId, sheetName = sheetId, packages = [], activeId = "", readOnlySeat = false }) {
  const [open, setOpen] = useState(false);
  const btn = useRef(null);
  if (!locks?.enabled || !sheetId) return null;
  const me = locks.me;
  const lock = lockFor(locks, sheetId);
  const claims = claimsFor(locks, sheetId);
  const myClaims = claims.filter((c) => c.holder_id === me);
  const mine = lock && lock.holder_id === me;
  const close = () => setOpen(false);
  const run = (fn, done) => () => { close(); fn().then(() => done && toast(done, { tone: "positive" })).catch(failed); };
  const requests = mine ? lock.requests || [] : [];
  let face;
  if (lock && !mine) face = <><Icon name="lock" size={13} /><span>{lockLine(lock, me, heldSeconds(lock, Date.now(), locks.fetchedAt))}</span></>;
  else if (mine) face = <><Icon name="lock" size={13} /><span>{tx("Locked · you")}</span>{requests.length > 0 && <b className="cx-count" aria-label={`${requests.length} asking`}>{requests.length}</b>}</>;
  else face = <><Icon name={myClaims.length ? "flag" : "unlock"} size={13} /><span>{myClaims.length ? tx("Claimed") : tx("Lock")}</span></>;
  return (
    <span className="cx-control">
      <button ref={btn} type="button" className="cx-chip" data-state={lock ? (mine ? "mine" : "other") : myClaims.length ? "claimed" : "open"}
        aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}
        title={lock ? (mine ? tx("Only you can change this sheet's takeoff. Unlock or hand it over here.") : tx("{{holder_name}} has this sheet locked — read-only for you", { holder_name: lock.holder_name })) : tx("Lock this sheet while you work on it, or claim it for your trade")}>
        {face}<Icon name="chevronDown" size={10} />
      </button>
      {open && <Menu anchor={btn} onClose={close}>
        {!lock && !readOnlySeat && <>
          <Item onClick={run(() => locks.actions.lock(sheetId), tx("{{sheetName}} is locked to you. Teammates see it read-only.", { sheetName }))} hint={tx("Only you can change its takeoff until you unlock it")}>
            <Icon name="lock" size={13} />{" "}{tx("Lock this sheet")}</Item>
        </>}
        {mine && <>
          {requests.map((r) => (
            <Item key={r.user_id} onClick={run(() => locks.actions.handOver(sheetId, r.user_id), tx("Handed {{sheetName}} to {{name}}.", { sheetName, name: r.name }))} hint={r.note || tx("Asked for this sheet")}>
              <Icon name="arrowRight" size={13} />{" "}{tx("Hand over to")}{" "}{firstName(r.name)}</Item>))}
          <Item onClick={run(() => locks.actions.unlock(sheetId), tx("{{sheetName}} is unlocked.", { sheetName }))}><Icon name="unlock" size={13} />{" "}{tx("Unlock")}</Item>
        </>}
        {lock && !mine && <>
          <Item onClick={run(() => locks.actions.request(sheetId), tx("Asked {{firstName}} for {{sheetName}}.", { firstName: firstName(lock.holder_name), sheetName }))} hint={tx("{{firstName}} is notified and can hand it over", { firstName: firstName(lock.holder_name) })}>
            <Icon name="arrowRight" size={13} />{" "}{tx("Request access")}</Item>
          {locks.can_manage && <Item tone="warn" onClick={async () => {
            close();
            const reason = await promptDialog({ title: tx("Take over {{sheetName}}?", { sheetName }), body: tx("{{holder_name}} is told, and your reason is kept in the project history.", { holder_name: lock.holder_name }),
              label: tx("Reason"), placeholder: tx("e.g. Bid due at 2pm — finishing this sheet"), confirmLabel: tx("Take over") });
            if (reason == null) return;
            locks.actions.takeOver(sheetId, reason).then(() => toast(tx("You hold {{sheetName}} now. {{firstName}} was told why.", { sheetName, firstName: firstName(lock.holder_name) }), { tone: "positive" })).catch(failed);
          }} hint={tx("Managers only — audited")}>{tx("Take over…")}</Item>}
        </>}
        {!readOnlySeat && <>
          {lock && <div className="cx-menu-sep" role="separator" />}
          {claimable(packages, activeId, myClaims).map((p, i) => (
            <Item key={p.id} onClick={run(() => locks.actions.claim(sheetId, p.id, p.label), tx("Claimed {{label}} on {{sheetName}}.", { label: p.label, sheetName }))} hint={i === 0 ? tx("Tells the team; never blocks anyone") : undefined}>
              <Icon name="flag" size={13} /> {" "}<Tx k={"Claim <0/> here"} c={[p.label]} /></Item>))}
          {!myClaims.some((c) => !c.package_id) &&
            <Item onClick={run(() => locks.actions.claim(sheetId, "", ""), tx("Claimed {{sheetName}}.", { sheetName }))} hint={tx("Tells the team; never blocks anyone")}><Icon name="flag" size={13} />{" "}{tx("Claim the whole sheet")}</Item>}
        </>}
        {claims.length > 0 && <div className="cx-menu-sep" role="separator" />}
        {claims.map((c) => (
          <div key={c.id} className="cx-menu-row">
            <Icon name="flag" size={12} />
            <span>{c.holder_id === me ? tx("You") : c.holder_name} · {c.package_label || tx("whole sheet")}</span>
            {(c.holder_id === me || locks.can_manage) && <button type="button" className="cx-link" onClick={run(() => locks.actions.releaseClaim(c.id), tx("Claim released."))}>{tx("Release")}</button>}
          </div>))}
      </Menu>}
    </span>
  );
}

// Over the plan: the read-only notice for a sheet someone else holds, or the holder's "Dana is asking".
export function SheetLockBanner({ locks, sheetId, sheetName = sheetId }) {
  if (!locks?.enabled || !sheetId) return null;
  const lock = lockFor(locks, sheetId);
  if (!lock) return null;
  const me = locks.me;
  if (lock.holder_id === me) {
    const asking = lock.requests || [];
    if (!asking.length) return null;
    const r = asking[0];   // first come, first asked: the queue is in request order
    return (
      <div className="cx-banner" data-tone="ask" role="status">
        <Icon name="lock" size={14} />
        <span><b>{r.name}</b>{" "}{tx("is asking for")}{" "}{sheetName}{r.note ? <> — “{r.note}”</> : ""}.{asking.length > 1 ? " " + tx("Then {{map2}}.", { map2: asking.slice(1).map((x) => firstName(x.name)).join(", ") }) : ""}</span>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => locks.actions.handOver(sheetId, r.user_id).then(() => toast(tx("Handed {{sheetName}} to {{name}}.", { sheetName, name: r.name }), { tone: "positive" })).catch(failed)}>{tx("Hand over to")}{" "}{firstName(r.name)}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={async () => {
          if (await confirmDialog({ title: tx("Unlock {{sheetName}}?", { sheetName }), body: tx("Anyone on the project can edit it again."), confirmLabel: tx("Unlock") })) locks.actions.unlock(sheetId).catch(failed);
        }}>{tx("Unlock for everyone")}</button>
      </div>
    );
  }
  const asked = (lock.requests || []).some((r) => r.user_id === me);
  // taken over from me: say who and why right here, not only in the bell (three-user run 2026-11-01)
  const takenFromMe = lock.taken_over?.from_id && lock.taken_over.from_id === me ? lock.taken_over : null;
  return (
    <div className="cx-banner" data-tone="locked" role="status" data-sheet-locked data-taken-over={takenFromMe ? "" : undefined}>
      <Icon name="lock" size={14} />
      {takenFromMe
        ? <span><b>{firstName(lock.holder_name)} {" "}<Tx k={"took <0/> over from you"} c={[sheetName]} /></b>{takenFromMe.reason ? <> — “{takenFromMe.reason}”</> : ""}{tx(". Your work is kept; you can look, zoom and measure, and editing is off until it is yours again.")}</span>
        : <span><b>{lockLine(lock, me, heldSeconds(lock, Date.now(), locks.fetchedAt))}</b>{" "}{tx("— you can look, zoom and measure; editing is off on this sheet.")}</span>}
      {asked ? <span className="cx-muted"><Tx k={"Asked · <0/> has been told"} c={[firstName(lock.holder_name)]} /></span>
        : <button type="button" className="ot-btn ot-btn-sm" onClick={() => locks.actions.request(sheetId).then(() => toast(tx("Asked {{firstName}} for {{sheetName}}.", { firstName: firstName(lock.holder_name), sheetName }), { tone: "positive" })).catch(failed)}>{tx("Request access")}</button>}
    </div>
  );
}
