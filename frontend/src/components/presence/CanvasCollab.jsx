// Awareness on the plans (stream A, 2026-11-01). The owner's asks: see who is on the set and which sheet each
// person is on; follow a teammate's view — and the person followed is ALWAYS told who is watching; "bring everyone
// to me" as an invitation each viewer answers; a stable colour per teammate; and a quick cursor-chat line.
// The canvas keeps its own `following` state (it already drives the view); this file adds everything around it.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../../api.js";
import { toast } from "../../lib/toast.js";
import { colorOf } from "../../lib/identityColor.js";
import { followCheck, followNotice, followStopMessage, followersOf, rosterGroups, spotlightInvites } from "../../lib/roster.js";
import { Avatar, AvatarStack } from "./Avatar.jsx";
import "./presence.css";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const nonce = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
const LEFT_GRACE_MS = 8000;   // a leader reloading or reconnecting is not "left"
const typing = (el) => el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);

/**
 * Follow, followers, spotlight, cursor chat and the follow preference for the canvas.
 * @param presence  useProjectPresence() result
 */
export function useCanvasCollab({ presence, selfId, enabled, following, setFollowing }) {
  const { everyone, people, sessionId, setAwareness, republish } = presence;
  const meta = useRef({ epoch: 0, via: null, confirmed: false });
  const [allowFollow, setAllowFollowState] = useState(true);
  const [presenting, setPresenting] = useState(null);
  const [dismissed, setDismissed] = useState(() => new Set());
  const [reset, setReset] = useState(0);
  const [chat, setChatState] = useState("");
  const chatTimer = useRef(null);

  useEffect(() => {
    if (!enabled) return undefined;
    let live = true;
    api.getPresencePrefs().then((prefs) => { if (live && prefs) setAllowFollowState(prefs.allow_follow !== false); }).catch(() => {});
    return () => { live = false; };
  }, [enabled]);

  const startFollow = useCallback((uid, via = null) => {
    const lead = everyone.filter((row) => row.user_id === uid);
    const name = lead[0]?.name || people.find((p) => p.user_id === uid)?.name || "They";
    if (lead.length && lead.every((row) => row.follow_ok === false)) { toast(followStopMessage("opted_out", name), { tone: "info", key: "follow" }); return false; }
    meta.current = { epoch: Math.max(0, ...lead.map((row) => Number(row.followers_reset) || 0)), via, confirmed: false };
    setFollowing(uid);
    return true;
  }, [everyone, people, setFollowing]);

  // publish whom you follow (never silent), and stop — with the reason — when the follow can no longer hold
  useEffect(() => {
    if (!enabled) return;
    setAwareness(following ? { following, follow_epoch: meta.current.epoch } : { following: null, follow_epoch: null });
    if (!following) meta.current = { epoch: 0, via: null, confirmed: false };
  }, [following, enabled, setAwareness]);
  const [graceTick, setGraceTick] = useState(0);
  const absentSince = useRef(null);
  useEffect(() => {
    if (!enabled || !following) { absentSince.current = null; return undefined; }
    const verdict = followCheck({ target: following, ...meta.current, everyone, selfId, sessionId });
    // a leader who reloads or reconnects is gone for a moment: wait a few seconds before calling it "left"
    if (verdict.stop && verdict.reason === "left") {
      const now = Date.now();
      if (absentSince.current == null) absentSince.current = now;
      if (now - absentSince.current < LEFT_GRACE_MS) {
        const timer = setTimeout(() => setGraceTick((n) => n + 1), LEFT_GRACE_MS - (now - absentSince.current) + 50);
        return () => clearTimeout(timer);
      }
    } else absentSince.current = null;
    if (verdict.stop) {
      const name = everyone.find((row) => row.user_id === following)?.name || people.find((p) => p.user_id === following)?.name || "They";
      setFollowing(null);
      const words = followStopMessage(verdict.reason, name);
      if (words) toast(words, { tone: "info", key: "follow" });
    } else meta.current.confirmed = verdict.confirmed;
  }, [everyone, following, enabled, selfId, sessionId, people, setFollowing, graceTick]);

  const followers = useMemo(() => followersOf(everyone, selfId), [everyone, selfId]);
  const stopEveryone = useCallback(() => {
    const next = reset + 1;
    setReset(next);
    setAwareness({ followers_reset: next });
    toast(tx("Nobody is following you now. They can follow again — you'll see it."), { tone: "info", key: "followers" });
  }, [reset, setAwareness]);

  const startSpotlight = useCallback(() => {
    if (!allowFollow) { toast(tx("Turn on “Allow teammates to follow me” to present."), { tone: "info", key: "spotlight" }); return; }
    const id = nonce();
    setPresenting(id);
    setAwareness({ spotlight: id });
    toast(tx("Everyone on the set is invited to follow you. Each person chooses."), { tone: "positive", key: "spotlight" });
  }, [allowFollow, setAwareness]);
  const stopSpotlight = useCallback(() => { setPresenting(null); setAwareness({ spotlight: null }); }, [setAwareness]);

  const invites = useMemo(() => spotlightInvites(people, { selfId, following, dismissed }), [people, selfId, following, dismissed]);
  const acceptInvite = useCallback((row) => { startFollow(row.user_id, row.spotlight); }, [startFollow]);
  const declineInvite = useCallback((row) => setDismissed((set) => new Set([...set, row.spotlight])), []);

  const setAllowFollow = useCallback(async (value) => {
    setAllowFollowState(value);
    try {
      const saved = await api.setPresencePrefs(value);
      setAllowFollowState(saved?.allow_follow !== false);
      if (!value) { setPresenting(null); setAwareness({ spotlight: null }); }
      republish?.();
      toast(value ? tx("Teammates can follow your view again — you'll always see who is.") : tx("Nobody can follow your view now."), { tone: "info", key: "allow-follow" });
    } catch (error) {
      setAllowFollowState(!value);
      toast(error?.message || tx("That didn't save. Try again."), { tone: "danger", key: "allow-follow" });
    }
  }, [setAwareness, republish]);

  // cursor chat: ephemeral; clears itself a few seconds after the last keystroke
  const setChat = useCallback((text, { linger = 6000 } = {}) => {
    const value = String(text || "").slice(0, 80);
    setChatState(value);
    setAwareness({ chat: value.trim() || null });
    clearTimeout(chatTimer.current);
    if (value.trim()) chatTimer.current = setTimeout(() => { setChatState(""); setAwareness({ chat: null }); }, linger);
  }, [setAwareness]);
  useEffect(() => () => clearTimeout(chatTimer.current), []);

  return { startFollow, followers, stopEveryone, presenting, startSpotlight, stopSpotlight, invites, acceptInvite, declineInvite,
    allowFollow, setAllowFollow, chat, setChat, meta };
}

/** The top-bar people control on the plans: avatars, and the roster grouped by sheet. */
export function CanvasRoster({ people, selfId, sheetKey, sheetName, following, onFollow, onJump, collab, children, connected = true }) {
  const [open, setOpen] = useState(false);
  const btn = useRef(null), pop = useRef(null);
  const [at, setAt] = useState(null);
  const others = useMemo(() => people.filter((p) => p.user_id !== selfId), [people, selfId]);
  const groups = useMemo(() => rosterGroups(others, { selfId, selfSheet: sheetKey, sheetName }), [others, selfId, sheetKey, sheetName]);
  useLayoutEffect(() => {
    if (!open || !btn.current) return;
    const r = btn.current.getBoundingClientRect(), w = Math.min(360, window.innerWidth - 32);
    setAt({ left: Math.max(16, Math.min(r.right - w, window.innerWidth - w - 16)), top: r.bottom + 6 });
  }, [open]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!pop.current?.contains(e.target) && !btn.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false); btn.current?.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc, true);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc, true); };
  }, [open]);
  const count = new Set(others.map((p) => p.user_id)).size;
  return (
    <>
      <button ref={btn} type="button" className="pr-roster-btn" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen((v) => !v)}
        data-presence-roster title={count ? tx("Who is on the set, and which sheet each person is on") : connected === false ? tx("Live updates are not connected, so teammates are not shown right now") : tx("Nobody else is here — the roster and follow settings")}>
        {count ? <AvatarStack people={dedupe(others)} max={3} size={22} label={tx("{{countN}} {{v1}} on the set", { countN: count, v1: count === 1 ? tx("teammate") : tx("teammates") })} />
          : <span className="pr-avatar" style={{ width: 22, height: 22, background: "var(--paper-shadow)", color: "var(--ink-soft)", fontSize: 12 }} aria-hidden="true">0</span>}
        <span className="pr-count">{count ? `${count} here` : connected === false ? tx("Not connected") : tx("Just you")}</span>
      </button>
      {open && at && createPortal(
        <div ref={pop} role="dialog" aria-label={tx("People on this set")} className="pr-roster-pop cv-popover" data-presence-roster-pop
          style={{ position: "fixed", left: at.left, top: at.top, zIndex: 120 }}>
          <div className="pr-roster-head"><b>{tx("On this set")}</b><span>{count ? tx("{{countN}} {{v1}} besides you", { countN: count, v1: count === 1 ? tx("teammate") : tx("teammates") }) : tx("Nobody else right now")}</span></div>
          {!groups.length && <p className="pr-empty">{tx("When teammates open these plans, you'll see which sheet each is on and can follow their view.")}</p>}
          {groups.map((group) => (
            <section key={group.key} className="pr-group" aria-label={group.label}>
              <div className="pr-group-head">
                <span>{group.label}</span>
                {group.mine ? <span className="pr-here">{tx("Your sheet")}</span>
                  : group.sheetId ? <button type="button" className="pr-link" onClick={() => { setOpen(false); onJump(group.sheetId); }}>{tx("Go to sheet")}</button> : null}
              </div>
              {group.people.map((person) => {
                const canFollow = !!group.sheetId && person.actor_kind !== "agent";
                const blocked = person.follow_ok === false;
                return (
                  <div key={person.user_id} className="pr-row" data-roster-person={person.user_id}>
                    <Avatar person={person} size={28} idle={person.idle} ring={following === person.user_id} title="" />
                    <span style={{ minWidth: 0 }}>
                      {group.sheetId
                        ? <button type="button" className="pr-row-name" onClick={() => { setOpen(false); onJump(group.sheetId); }} title={tx("Go to {{v1}}'s sheet", { v1: person.name.split(/\s+/)[0] })}>{person.name}</button>
                        : <span className="pr-row-name" style={{ cursor: "default" }}>{person.name}</span>}
                      <span className="pr-row-doing" data-idle={person.idle || undefined}>{person.idle ? tx("Away{{v1}}", { v1: person.doing ? ` · ${person.doing}` : "" }) : person.doing || tx("Looking around")}</span>
                    </span>
                    {canFollow && (blocked
                      ? <span className="pr-lens-count" title={tx("{{v1}} has turned off following", { v1: person.name.split(/\s+/)[0] })}>{tx("Not followable")}</span>
                      : <button type="button" className="pr-link" aria-pressed={following === person.user_id}
                          onClick={() => { setOpen(false); onFollow(following === person.user_id ? null : person.user_id); }}>
                          {following === person.user_id ? tx("Stop") : tx("Follow")}</button>)}
                  </div>
                );
              })}
            </section>
          ))}
          {children && <section className="pr-group" aria-label={tx("Show who drew what")}>
            <div className="pr-group-head"><span>{tx("Show who drew what")}</span></div>
            {children}
          </section>}
          <div className="pr-roster-foot">
            <label className="pr-switch">
              <input type="checkbox" checked={collab.allowFollow} onChange={(e) => collab.setAllowFollow(e.target.checked)} data-allow-follow />
              <span><Tx k={"Allow teammates to follow me<0>Whoever follows you is always shown to you.</0>"} c={[<small />]} /></span>
            </label>
            {collab.followers.length > 0 && <button type="button" className="ot-btn ot-btn-sm" onClick={collab.stopEveryone}>{tx("Stop everyone following me")}</button>}
            {collab.presenting
              ? <button type="button" className="ot-btn ot-btn-sm" onClick={collab.stopSpotlight}>{tx("Stop presenting")}</button>
              : <button type="button" className="ot-btn ot-btn-sm" disabled={!count || !collab.allowFollow} onClick={() => { setOpen(false); collab.startSpotlight(); }}
                  title={!count ? tx("Nobody else is on the set") : !collab.allowFollow ? tx("Allow following to present") : tx("Invite everyone on the set to follow your view; each person chooses")}>
                  {tx("Bring everyone to me")}</button>}
          </div>
        </div>, document.body)}
    </>
  );
}

function dedupe(people) {
  const seen = new Map();
  for (const p of people) seen.set(p.user_id, p);
  return [...seen.values()];
}

/** Over the plans: the follow frame + chip, the "viewing your screen" notice, spotlight invitations, cursor chat. */
export function CanvasCollabLayer({ collab, people, following, onStopFollow, containerRef, enabled, selfColor, lens = null, lensPerson = null, onLens }) {
  const leader = following ? people.find((p) => p.user_id === following) : null;
  const [chatAt, setChatAt] = useState(null);
  const pointer = useRef(null);
  const input = useRef(null);

  // remember the pointer over the plans (the chat box opens beside it)
  useEffect(() => {
    const el = containerRef.current;
    if (!el || !enabled) return undefined;
    const move = (e) => { const r = el.getBoundingClientRect(); pointer.current = { x: e.clientX - r.left, y: e.clientY - r.top }; };
    el.addEventListener("pointermove", move, { passive: true });
    return () => el.removeEventListener("pointermove", move);
  }, [containerRef, enabled]);
  // "/" on the plans opens cursor chat; Esc closes it
  useEffect(() => {
    if (!enabled) return undefined;
    const key = (e) => {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || typing(e.target) || chatAt) return;
      const el = containerRef.current;
      if (!el || !el.offsetParent) return;
      e.preventDefault();
      const r = el.getBoundingClientRect(), p = pointer.current || { x: r.width / 2, y: r.height / 2 };
      setChatAt({ x: Math.min(Math.max(8, p.x + 14), r.width - 260), y: Math.min(Math.max(8, p.y + 40), r.height - 44) });
      setTimeout(() => input.current?.focus(), 0);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [enabled, containerRef, chatAt]);

  const closeChat = (keep) => { setChatAt(null); if (!keep) collab.setChat(""); else if (collab.chat.trim()) collab.setChat(collab.chat, { linger: 5000 }); containerRef.current?.focus?.(); };
  const followerNotice = followNotice(collab.followers);

  if (!enabled) return null;
  return (
    <>
      {leader && <div className="pr-frame" style={{ "--pr-color": colorOf(leader) }} aria-hidden="true" data-follow-frame />}
      <div className="pr-notices" data-canvas-notices="">
        {leader && (
          <div className="pr-chip" data-tone="follow" role="status" style={{ "--pr-color": colorOf(leader) }} data-follow-chip>
            <Avatar person={leader} size={24} title="" />
            <span className="pr-chip-text"><Tx k={"Following <0/> · <1>Esc</1> to stop"} c={[leader.name.split(/\s+/)[0], <kbd />]} /></span>
            <button type="button" className="pr-chip-btn" onClick={onStopFollow}>{tx("Stop")}</button>
          </div>
        )}
        {/* one notice for the person being watched: who is viewing their screen (and, while presenting, that they are) */}
        {(collab.followers.length > 0 || collab.presenting) && (
          <div className="pr-chip" role="status" aria-live="polite" data-followers-notice data-presenting={collab.presenting ? "" : undefined} style={{ "--pr-color": selfColor }}>
            {collab.followers.length > 0 ? <AvatarStack people={collab.followers} max={3} size={24} label={followerNotice} /> : <span className="pr-dot" aria-hidden="true" />}
            <span className="pr-chip-text">{collab.presenting
              ? tx("Presenting · {{v1}}", { v1: collab.followers.length ? followerNotice : tx("waiting for teammates to join") })
              : followerNotice}</span>
            {collab.presenting
              ? <button type="button" className="pr-chip-btn" onClick={collab.stopSpotlight}>{tx("Stop presenting")}</button>
              : <button type="button" className="pr-chip-btn" onClick={collab.stopEveryone}>{tx("Stop everyone following me")}</button>}
          </div>
        )}
        {lens && (
          <div className="pr-chip" role="status" data-lens-chip style={{ "--pr-color": lensPerson ? colorOf(lensPerson) : "var(--ink-muted)" }}>
            <span className="pr-dot" aria-hidden="true" />
            <span className="pr-chip-text">{lens.who == null ? tx("Work outlined in each author's colour")
              : lensPerson?.kind === "user" ? tx("Showing only {{v1}}'s work", { v1: lensPerson.name.split(/\s+/)[0] }) : lensPerson?.kind === "agent" ? tx("Showing only AI drafts") : tx("Showing only earlier work")}</span>
            <button type="button" className="pr-chip-btn" onClick={() => onLens(null)}>{lens.who == null ? tx("Turn off") : tx("Show everyone's")}</button>
          </div>
        )}
        {!leader && collab.invites.map((row) => (
          <div key={row.user_id} className="pr-invite" role="alertdialog" aria-label={tx("{{name}} invites you to follow", { name: row.name })} style={{ "--pr-color": colorOf(row) }} data-spotlight-invite>
            <Avatar person={row} size={32} title="" />
            <span><b>{row.name.split(/\s+/)[0]}{" "}{tx("is presenting")}</b><p>{row.where?.label ? tx("On {{label}}.", { label: row.where.label }) + " " : ""}{tx("Follow their view? You can stop any time.")}</p></span>
            <div className="pr-invite-actions">
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => collab.declineInvite(row)}>{tx("Not now")}</button>
              <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => collab.acceptInvite(row)}>{tx("Follow")}{" "}{row.name.split(/\s+/)[0]}</button>
            </div>
          </div>
        ))}
        {/* the canvas's "Since you left" strip (components/ChangeTints.jsx) joins the stack here, last: one top-centre
            column where every notice sits in flow under the one before, so nothing covers another's buttons */}
        <div className="pr-notice-slot" data-canvas-notice-slot="" />
      </div>
      {chatAt && (
        <div className="pr-chat-input" style={{ left: chatAt.x, top: chatAt.y, "--pr-color": selfColor }} data-cursor-chat>
          <input ref={input} value={collab.chat} maxLength={80} placeholder={tx("Say something…")} aria-label={tx("Cursor chat: a short message beside your cursor, not saved")}
            onChange={(e) => collab.setChat(e.target.value, { linger: 15000 })}
            onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter") { e.preventDefault(); closeChat(true); } if (e.key === "Escape") { e.preventDefault(); closeChat(false); } }}
            onBlur={() => closeChat(true)} />
          <span aria-hidden="true">{collab.chat ? "Enter" : tx("Not saved")}</span>
        </div>
      )}
      {!chatAt && collab.chat && <span className="ot-sr" role="status">{tx("Your cursor says:")}{" "}{collab.chat}</span>}
    </>
  );
}
