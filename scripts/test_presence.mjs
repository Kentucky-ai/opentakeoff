import assert from "node:assert/strict";
import {
  createPresence,
  peers,
  presenceColor,
} from "../frontend/src/lib/presence.js";
let time = 0,
  statusHandler;
const scheduled = [],
  sent = [];
const sync = {
  online: true,
  mode: "ws",
  publishPresence: (body, options) => {
    sent.push({ body, options });
  },
  subscribe: (_kind, handler) => {
    statusHandler = handler;
    return () => {
      statusHandler = null;
    };
  },
};
const sender = createPresence(sync, {
  uuid: () => "session-1",
  now: () => time,
  timer: (fn, delay) => {
    const item = { fn, at: time + delay };
    scheduled.push(item);
    return item;
  },
  cancel: (item) => {
    if (item) item.cancelled = true;
  },
});
function advance(to) {
  time = to;
  for (const item of scheduled.filter(
    (item) => !item.cancelled && !item.used && item.at <= time,
  )) {
    item.used = true;
    item.fn();
  }
}
sender.update({
  where: { page: "canvas", sheet_id: "A101" },
  cursor: [0.1, 0.2],
});
assert.equal(sent.length, 1);
assert.equal(sent[0].body.session_id, "session-1");
for (let index = 0; index < 20; index++) {
  time = 50 + index;
  sender.update({
    where: { page: "canvas", sheet_id: "A101" },
    cursor: [index / 20, 0.2],
  });
}
assert.equal(sent.length, 1);
advance(100);
assert.equal(sent.length, 2);
assert.equal(sent[1].body.cursor[0], 0.95);
for (let index = 0; index < 20; index++)
  statusHandler({ online: true, mode: "ws" });
assert.equal(
  sent.length,
  2,
  "durable operation status must not create presence echoes",
);
advance(10000);
assert.equal(sent.length, 3, "ten-second heartbeat");
statusHandler({ online: false, mode: "ws" });
advance(10200);
statusHandler({ online: true, mode: "sse" });
assert.equal(sent.length, 4, "reconnect republishes the latest location");
sender.stop();
assert.equal(sent.at(-1).options.leave, true);
assert.equal(statusHandler, null);
advance(30000);
assert.equal(sent.length, 5, "cleanup cancels all scheduled sends");
const person = { user_id: "dana", name: "Dana", where: { page: "canvas" } };
assert.deepEqual(
  peers(
    [
      person,
      { ...person, where: { page: "estimate" } },
      { ...person, user_id: "robin" },
    ],
    "robin",
  ),
  [{ ...person, where: { page: "estimate" } }],
);
assert.equal(presenceColor("dana"), presenceColor("dana"));
assert.notEqual(presenceColor("dana"), presenceColor("robin"));
console.log(
  "Presence: latest-only 100ms throttle, heartbeat, reconnect, no durable-status echo, cleanup, account deduplication and colors passed",
);
