import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import { fetchSse } from "../lib/liveSync.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { useAuth } from "../auth.jsx";
import { localNotices, onLocalNotices, readAllLocalNotices, readLocalNotice } from "../lib/localNotices.js";
import { formatDay } from "../lib/displayFormat.js";

// "Oct 31 · 5:38 PM" (today: "Today · 5:38 PM"), never the raw "10/31/2026, 5:38:45 PM"
export function noticeWhen(iso, now = new Date()) {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return "";
  const time = d.toLocaleTimeString(appLocale(), { hour: "numeric", minute: "2-digit" });
  const day = d.toDateString() === now.toDateString() ? tx("Today") : d.getFullYear() === now.getFullYear()
    ? d.toLocaleDateString(appLocale(), { month: "short", day: "numeric" }) : formatDay(d.toISOString());
  return `${day} · ${time}`;
}
import { noticeTitle, prefRows, SNOOZES } from "../lib/notificationRules.js";
import { focusPopup } from "../lib/popupFocus.js";
import "./NotificationBell.css";
import { tx, appLocale } from "../i18n/index.js";

export default function NotificationBell() {
  const { user } = useAuth();
  const uid = user?.user_id || user?.name;
  const nav = useNavigate();
  const [state, setState] = useState({ notifications: [], unread: 0 });
  // this browser's own entries (lib/localNotices.js: "drawings ready"), merged ahead of the server's
  const [local, setLocal] = useState(localNotices);
  useEffect(() => onLocalNotices(setLocal), []);
  const [open, setOpen] = useState(false),
    [error, setError] = useState("");
  const ref = useRef(null), panelRef = useRef(null);
  useEffect(() => {
    setState({ notifications: [], unread: 0 });
    setOpen(false);
    setError("");
    if (!uid) return;
    let off = false,
      stream,
      retry,
      poll,
      generation = 0;
    const load = async () => {
      const token = generation;
      try {
        const data = await api.notifications();
        if (!off && token === generation) setState(data);
        return data;
      } catch {
        /* Keep the last delivered state during a reconnect. */
        return null;
      }
    };
    const connect = async () => {
      if (off) return;
      stream = await fetchSse("/api/notifications/live", {
        open() {},
        message(data) {
          if (off) return;
          generation++;
          if (data.error) {
            setState({ notifications: [], unread: 0 });
            return;
          }
          setState(data);
        },
        close(err) {
          if (off) return;
          // 404: this workspace has no collaboration storage (a Single plan), so there is no
          // live feed to wait for; asking again every 5 s would only fill the logs.
          if (err?.status === 401 || err?.status === 403 || err?.status === 404) {
            setState({ notifications: [], unread: 0 });
            return;
          }
          retry = setTimeout(connect, 5000);
        },
      });
      if (off) stream.close();
    };
    // The live feed exists only with collaboration storage: the listing says live:false otherwise, and asking for
    // /live there would only answer 404 (UX audit #47). The 15 s poll covers both.
    load().then((data) => { if (!off && data?.live !== false) connect(); });
    poll = pollWhileVisible(load, 15000);
    return () => {
      off = true;
      clearTimeout(retry);
      poll();
      stream?.close();
    };
  }, [uid]);
  useEffect(() => {
    if (!open) return;
    const outside = (e) => {
      if (!ref.current?.contains(e.target) && !panelRef.current?.contains(e.target)) setOpen(false);
    };
    const key = (e) => {
      if (e.key === "Escape") { setOpen(false); if (panelRef.current?.contains(document.activeElement)) ref.current?.querySelector("button")?.focus(); }
    };
    // the panel takes focus as it opens (W23): portalled to the end of the page, Tab reached it last
    focusPopup(() => panelRef.current);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", key);
    };
  }, [open]);
  // reading one marks it read where it lives (this browser, or the server) and updates the count at once
  const markRead = async (item) => {
    if (item.read_at) return;
    if (item.kind === "local") { readLocalNotice(item.id); return; }
    await api.readNotification(item.id);
    setState((s) => ({ ...s, unread: Math.max(0, (s.unread || 0) - 1),
      notifications: s.notifications.map((n) => (n.id === item.id ? { ...n, read_at: new Date().toISOString() } : n)) }));
  };
  const visit = async (item) => {
    try {
      await markRead(item);
      setError("");
      setOpen(false);
      if (item.ref?.href) nav(item.ref.href);
    } catch (e) {
      setError(e.message);
    }
  };
  const markAll = async () => {
    readAllLocalNotices();
    try {
      if (state.notifications.some((x) => !x.read_at)) await api.readAllNotifications();
      setState((s) => ({ ...s, unread: 0, notifications: s.notifications.map((n) => (n.read_at || n.snoozed_until ? n : { ...n, read_at: new Date().toISOString() })) }));
      setError("");
    } catch (e) { setError(e.message); }
  };
  // snooze: hidden until then; new activity on the same event wakes it early (server rule)
  const [menu, setMenu] = useState(null);
  const snooze = async (item, minutes) => {
    setMenu(null);
    try {
      const r = await api.snoozeNotification(item.id, minutes);
      setState((s) => ({ ...s, unread: Math.max(0, (s.unread || 0) - (item.read_at || item.snoozed_until ? 0 : 1)),
        notifications: s.notifications.map((n) => (n.id === item.id ? { ...n, snoozed_until: r.snoozed_until } : n)) }));
    } catch (e) { setError(e.message); }
  };
  // per-person preferences: which of the five kinds reach the bell, and which also email
  const [prefs, setPrefs] = useState(null);
  const openPrefs = async () => {
    if (prefs) { setPrefs(null); return; }
    try { setPrefs(await api.notificationPrefs()); } catch (e) { setError(e.message); }
  };
  const setPref = async (kind, key, value) => {
    try { setPrefs(await api.setNotificationPrefs({ [kind]: { [key]: value } })); } catch (e) { setError(e.message); }
  };
  const items = [...local, ...state.notifications];
  const unread = state.unread + local.filter((n) => !n.read_at).length;
  // `open` is where the panel goes: fixed under the bell, so a scrolling bar (the canvas top bar
  // clips anything absolute) or the window edge never cuts it off
  return (
    <div className="ot-notification-bell" ref={ref}>
      <button
        type="button"
        className="ot-icon-btn"
        aria-label={tx("Notifications ({{unread}} unread)", { unread })}
        aria-expanded={!!open}
        aria-controls="otp-notifications"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          // under the bell, but never past the window's left edge (a phone's bell is not at the far right)
          const w = Math.min(380, window.innerWidth - 16);
          setOpen(open ? false : { top: r.bottom + 6, right: Math.max(8, Math.min(window.innerWidth - r.right, window.innerWidth - w - 8)) });
        }}
      >
        <svg
          width="19"
          height="19"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.6"
          aria-hidden="true"
        >
          <path d="M5 17h14l-2-3V9a5 5 0 0 0-10 0v5l-2 3Zm5 3h4" />
        </svg>
        {unread > 0 && (
          <span className="ot-notification-count">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </button>
      {/* portalled to the page: inside the graphite bar it took the bar's light ink and mono voice */}
      {open && createPortal(
        <section
          ref={panelRef}
          id="otp-notifications"
          tabIndex={-1}
          className="ot-notification-panel"
          aria-label={tx("Notifications")}
          style={{ position: "fixed", top: open.top, right: open.right }}
        >
          {/* one calm list (fix round H1, e2e round 3: all bold Space Mono, a raw timestamp, no way in and no way to
              clear the count): each entry is a link to where it happened, with a quiet mark-read; Mark all read clears the bell */}
          <div className="ot-notification-head">
            <h2>{tx("Notifications")}</h2>
            <span className="ot-notification-acts">
              {unread > 0 && <button type="button" className="ot-notification-all" onClick={markAll}>{tx("Mark all read")}</button>}
              {state.live !== false && <button type="button" className="ot-notification-all" aria-expanded={!!prefs} onClick={openPrefs}>{prefs ? tx("Done") : tx("Settings")}</button>}
            </span>
          </div>
          {prefs && <div className="ot-notification-prefs" role="group" aria-label={tx("What notifies you")}>
            <p>{tx("Only these reach you. Nothing notifies you about your own work or what you are looking at.")}</p>
            <table><thead><tr><th scope="col">{tx("Kind")}</th><th scope="col">{tx("Bell")}</th><th scope="col">{tx("Email")}</th></tr></thead>
              <tbody>{prefRows(prefs).map((r) => <tr key={r.kind}><th scope="row">{r.label}<small>{r.detail}</small></th>
                <td><input type="checkbox" aria-label={tx("{{label}} in the bell", { label: r.label })} checked={r.on} onChange={(e) => setPref(r.kind, "on", e.target.checked)} /></td>
                <td><input type="checkbox" aria-label={tx("{{label}} by email", { label: r.label })} checked={r.email} disabled={!r.on} onChange={(e) => setPref(r.kind, "email", e.target.checked)} /></td></tr>)}</tbody></table>
          </div>}
          {error && <p className="ot-notification-err" role="alert">{error}</p>}
          {!items.length && <p className="ot-notification-empty">{tx("No notifications yet.")}</p>}
          <ul className="ot-notification-list">
            {items.map((item) => (
              <li key={item.id} className="ot-notification-item" data-unread={!item.read_at && !item.snoozed_until} data-snoozed={item.snoozed_until ? "" : undefined} data-kind={item.kind}>
                <button type="button" className="ot-notification-open" onClick={() => visit(item)} title={item.ref?.href ? tx("Open") : undefined}>
                  <span className="ot-notification-title">
                    {noticeTitle(item)}{item.count > 1 && <span className="ot-notification-n" aria-label={`${item.count} times`}>×{item.count}</span>}
                  </span>
                  <span className="ot-notification-when">{item.snoozed_until ? tx("Snoozed until {{noticeWhen}}", { noticeWhen: noticeWhen(item.snoozed_until) }) : noticeWhen(item.updated_at || item.created_at)}{item.ref?.href ? <span className="ot-notification-go">{" "}{tx("· Open")}</span> : null}</span>
                </button>
                {item.kind !== "local" && item.kind !== "job_alert" && (item.snoozed_until
                  ? <button type="button" className="ot-notification-snooze" onClick={() => snooze(item, 0)} title={tx("Show it again now")}>{tx("Wake")}</button>
                  : !item.read_at && <span className="ot-notification-snz">
                    <button type="button" className="ot-notification-snooze" aria-haspopup="menu" aria-expanded={menu === item.id} onClick={() => setMenu(menu === item.id ? null : item.id)} title={tx("Snooze")}>{tx("Snooze")}</button>
                    {menu === item.id && <span role="menu" className="ot-notification-menu">{SNOOZES.map((o) => <button key={o.minutes} type="button" role="menuitem" onClick={() => snooze(item, o.minutes)}>{o.label}</button>)}</span>}
                  </span>)}
                {!item.read_at && <button type="button" className="ot-notification-read" aria-label={tx("Mark read")} title={tx("Mark read")}
                  onClick={() => markRead(item).catch((e) => setError(e.message))}><span aria-hidden="true" /></button>}
              </li>
            ))}
          </ul>
        </section>, document.body
      )}
    </div>
  );
}
