// Teammates' cursors on the plans: smooth (spline-eased between the ~100 ms presence frames, lib/cursorTrack.js),
// only for people on a sheet you have open (the server already sends cursors only to the same sheet), in sheet
// coordinates so they stay on the right spot of the drawing under any zoom or pan. A still cursor fades; the
// name label is in the person's identity colour, and a cursor-chat message rides beside it while it lasts.
import { useEffect, useRef } from "react";
import { colorOf } from "../lib/identityColor.js";
import { createCursorTrack } from "../lib/cursorTrack.js";
import "./presence/presence.css";
import { tx } from "../i18n/index.js";

export default function PresenceCursors({ people, panels, transform }) {
  const tracks = useRef(new Map()), nodes = useRef(new Map()), pushed = useRef(new Map()), frame = useRef(0);
  const view = useRef({ panels, transform });
  view.current = { panels, transform };
  const shown = people.filter((person) => person.cursor && person.where?.page === "canvas" && panels.some((panel) => panel.key === person.where.sheet_id && panel.img?.w));

  // feed each new presence point into that person's track
  useEffect(() => {
    const now = performance.now(), live = new Set();
    for (const person of shown) {
      live.add(person.user_id);
      if (!tracks.current.has(person.user_id)) tracks.current.set(person.user_id, createCursorTrack());
      // only a new presence frame is a new point (a re-render for any other reason is not a move)
      if (pushed.current.get(person.user_id) === person.cursor) continue;
      pushed.current.set(person.user_id, person.cursor);
      tracks.current.get(person.user_id).push(person.cursor, now, person.where.sheet_id);
    }
    for (const key of [...tracks.current.keys()]) if (!live.has(key)) { tracks.current.delete(key); pushed.current.delete(key); }
    kick();
  });   // every render: a new presence packet re-renders this component

  function paint() {
    frame.current = 0;
    const now = performance.now(), { panels: list, transform: tf } = view.current;
    let again = false;
    for (const [uid, node] of nodes.current) {
      const track = tracks.current.get(uid), panel = list.find((p) => p.key === track?.sheet);
      const at = track?.sample(now);
      if (!node || !at || !panel?.img?.w) { if (node) node.style.opacity = "0"; continue; }
      const left = tf.x + (panel.xOffset + at[0] * panel.img.w) * tf.scale, top = tf.y + at[1] * panel.img.h * tf.scale;
      node.style.transform = `translate3d(${left}px, ${top}px, 0)`;
      const chatting = node.dataset.chat === "1";
      node.style.opacity = String(chatting ? 1 : track.opacity(now));
      if (track.moving(now) || (!chatting && track.opacity(now) > 0)) again = true;
    }
    if (again) frame.current = requestAnimationFrame(paint);
  }
  function kick() { if (!frame.current) frame.current = requestAnimationFrame(paint); }
  // zoom/pan: repaint at the new transform at once
  useEffect(() => { kick(); }, [transform.x, transform.y, transform.scale]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { if (frame.current) cancelAnimationFrame(frame.current); }, []);

  return shown.map((person) => {
    const color = colorOf(person);
    return (
      <div key={person.user_id} className="pr-cursor" data-presence-cursor={person.user_id} data-chat={person.chat ? "1" : "0"}
        ref={(el) => { if (el) nodes.current.set(person.user_id, el); else nodes.current.delete(person.user_id); }}
        aria-label={tx("{{name}}'s cursor{{v1}}", { name: person.name, v1: person.chat ? `: ${person.chat}` : "" })} style={{ "--pr-color": color }}>
        <svg width="16" height="20" viewBox="0 0 16 20" aria-hidden="true">
          <path d="M1.5 1.5 L1.5 15.5 L5.6 11.6 L8.6 18.2 L11.6 16.9 L8.7 10.4 L14.2 10.4 Z" fill={color} stroke="#fff" strokeWidth="1.4" strokeLinejoin="round" />
        </svg>
        <span className="pr-cursor-label">{person.name.split(/\s+/)[0]}</span>
        {person.chat && <span className="pr-cursor-chat" role="status">{person.chat}</span>}
      </div>
    );
  });
}
