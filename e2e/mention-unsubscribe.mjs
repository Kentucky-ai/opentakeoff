// Mention-email preference and one-click unsubscribe, end to end in a real browser.
// A loopback SMTP sink (never real mail) captures what the server sends; the unsubscribe link is
// followed in a signed-out browser context exactly as a recipient would from their inbox.
import assert from "node:assert/strict";
import fs from "node:fs";
import net from "node:net";
const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw new Error("Use a disposable local tenant.");
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"));
const smtpPort = Number(process.env.E2E_SMTP_PORT || 2525);
const evidence = process.env.OTP_E2E_EVIDENCE_DIR;
if (evidence) fs.mkdirSync(evidence, { recursive: true });

// ── loopback SMTP sink ──
const mails = [];
const sink = net.createServer((sock) => {
  let buf = "", data = null, rcpt = [];
  sock.write("220 sink\r\n");
  sock.on("data", (chunk) => {
    buf += chunk.toString("utf8");
    for (;;) {
      if (data !== null) {
        const end = buf.indexOf("\r\n.\r\n");
        if (end < 0) return;
        mails.push({ to: rcpt.join(","), raw: data + buf.slice(0, end) });
        buf = buf.slice(end + 5); data = null; rcpt = []; sock.write("250 ok\r\n");
        continue;
      }
      const nl = buf.indexOf("\r\n");
      if (nl < 0) return;
      const line = buf.slice(0, nl); buf = buf.slice(nl + 2);
      const verb = line.split(" ")[0].toUpperCase();
      if (verb === "DATA") { data = ""; sock.write("354 go\r\n"); }
      else if (verb === "QUIT") { sock.end("221 bye\r\n"); return; }
      else { if (verb === "RCPT") rcpt.push(line.slice(8).replace(/[<>]/g, "")); sock.write("250 ok\r\n"); }
    }
  });
  sock.on("error", () => {});
});
await new Promise((resolve, reject) => sink.once("error", reject).listen(smtpPort, "127.0.0.1", resolve));

const unfold = (raw) => raw.replace(/\r\n[ \t]+/g, " ");
const header = (raw, name) => new RegExp(`^${name}: (.*)$`, "im").exec(unfold(raw.split("\r\n\r\n")[0]))?.[1];
// Count only this run's mail. The same server also served earlier scripts, whose mentions had no sink to reach and are
// retried (30 s, 60 s, ...) until one listens; on a slow runner one of those lands here and is not this test's mail.
const decoded = (m) => unfold(m.raw).replace(/=\r\n/g, "");
const mailsTo = (addr) => mails.filter((m) => m.to.includes(addr) && (!pid || decoded(m).includes(pid)));
const waitFor = async (fn, what, ms = 15000) => {
  const t0 = Date.now();
  while (Date.now() - t0 < ms) { const v = await fn(); if (v) return v; await new Promise((r) => setTimeout(r, 150)); }
  throw new Error("timed out waiting for " + what);
};
const quiet = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const ctx = {};
const errors = [];
const json = async (context, method, path, data) => {
  const r = await context.request[method](base + path, data ? { data } : {});
  assert.equal(r.status(), 200, `${method} ${path}: ${await r.text()}`);
  return r.json();
};
let pid;
try {
  // seats by order in bootstrap: dana (manager), robin, olive (owner), vic, eve
  const [dana, , olive, vic] = seats;
  for (const [key, seat] of [["dana", dana], ["olive", olive], ["vic", vic]]) {
    ctx[key] = await browser.newContext({ viewport: { width: 900, height: 700 } });
    await ctx[key].addInitScript(() => localStorage.setItem("spline_tour_seen", "1"));
    await json(ctx[key], "post", "/api/login", { name: seat.email, password: seat.password, accept_terms: true });
  }
  pid = (await json(ctx.dana, "post", "/api/projects", { name: "Maple Clinic" })).id;
  const vicMe = await json(ctx.vic, "get", "/api/me");
  await json(ctx.dana, "post", `/api/projects/${pid}/members`, { user_id: vicMe.user_id, role: "reviewer" });
  // Adding Vic is itself a bell entry ("Dana added you to Maple Clinic as a reviewer"); clear the bell so the counts
  // below are this run's mentions only.
  await json(ctx.vic, "post", "/api/notifications/read-all");
  const mentionVic = (text) => json(ctx.dana, "post", `/api/projects/${pid}/comments`, {
    body: `${text} @<${vicMe.user_id}>.`, anchor: { kind: "project_meta", entity_id: "root" } });

  // 1. the toggle: default on, one click each way, saved immediately, persists across reload
  const page = await ctx.vic.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base + "/settings#account");
  const toggle = page.getByRole("switch", { name: "Email me when I'm mentioned" });
  await toggle.waitFor();
  assert.equal(await toggle.isChecked(), true, "default is ON");
  if (evidence) await page.locator('section[aria-labelledby="set-notify"]').screenshot({ path: `${evidence}/profile-toggle-on.png` });
  const saved = page.waitForResponse((r) => r.url().endsWith("/api/me/prefs") && r.request().method() === "POST");
  await toggle.click();
  assert.equal((await saved).status(), 200);
  assert.equal(await toggle.isChecked(), false);
  assert.equal((await json(ctx.vic, "get", "/api/me/mention-email")).mention_email, false);
  await page.reload();
  await toggle.waitFor();
  assert.equal(await toggle.isChecked(), false, "off survives reload");
  if (evidence) await page.locator('section[aria-labelledby="set-notify"]').screenshot({ path: `${evidence}/profile-toggle-off.png` });

  // 2. off => a mention reaches the bell but sends no mail
  await mentionVic("First note");
  await waitFor(async () => (await json(ctx.vic, "get", "/api/notifications")).unread === 1, "bell");
  await quiet(2500);
  assert.equal(mailsTo(vic.email).length, 0, "no mail while toggled off");

  // 3. back on => the next mention emails, with RFC 8058 headers and a body link
  await toggle.click();
  await waitFor(async () => (await json(ctx.vic, "get", "/api/me/mention-email")).mention_email === true, "toggle on");
  await mentionVic("Second note");
  const mail = await waitFor(() => mailsTo(vic.email)[0], "mention email");
  assert.equal(mailsTo(vic.email).length, 1, "only the mention made while ON is mailed");
  const lu = header(mail.raw, "List-Unsubscribe");
  assert.match(lu, /^<http:\/\/127\.0\.0\.1:\d+\/api\/email\/unsubscribe\?t=[^>\s]+>$/);
  assert.equal(header(mail.raw, "List-Unsubscribe-Post"), "List-Unsubscribe=One-Click");
  const link = lu.slice(1, -1);
  assert.ok(unfold(mail.raw).includes(link), "the same link is visible in the body");
  assert.ok(!decodeURIComponent(link).includes(vic.email), "token does not reveal the address");

  // 4. follow the link signed out (no cookies, as from an inbox)
  const anon = await browser.newContext({ viewport: { width: 520, height: 360 } });
  const apage = await anon.newPage();
  await apage.goto(link);
  await apage.getByText("You won't get mention emails").waitFor();
  assert.equal((await json(ctx.vic, "get", "/api/me/mention-email")).mention_email, false);
  if (evidence) await apage.screenshot({ path: `${evidence}/unsubscribe-page.png` });
  await mentionVic("Third note");
  await waitFor(async () => (await json(ctx.vic, "get", "/api/notifications")).unread === 3, "third bell");
  await quiet(2500);
  if (mailsTo(vic.email).length !== 1) console.log("DIAG mails", JSON.stringify(mails.map((m) => ({ to: m.to, id: /^Message-ID: (.*)$/im.exec(m.raw)?.[1], t: decoded(m).slice(-420) })), null, 1));
  assert.equal(mailsTo(vic.email).length, 1, "no more mail after unsubscribing");

  // 5. one-click POST from a mail provider: foreign Origin, no cookie, no page; idempotent
  const post = await anon.request.post(link, { headers: { origin: "https://mail.provider.example", "content-type": "application/x-www-form-urlencoded" }, data: "List-Unsubscribe=One-Click" });
  assert.equal(post.status(), 200);
  assert.equal((await post.text()), "");
  // a forged / foreign token changes nothing and looks like any dead link
  const bad = await anon.request.get(base + "/api/email/unsubscribe?t=forged");
  assert.match(await bad.text(), /no longer valid/);

  // 6. re-subscribe from the page: one click
  await apage.getByRole("button", { name: "Turn back on" }).click();
  await apage.getByText("Mention emails are back on").waitFor();
  if (evidence) await apage.screenshot({ path: `${evidence}/resubscribed-page.png` });
  assert.equal((await json(ctx.vic, "get", "/api/me/mention-email")).mention_email, true);
  await mentionVic("Fourth note");
  await waitFor(() => mailsTo(vic.email).length === 2, "mail after resubscribe");

  // 7. the read-only owner seat can flip its own switch too (and a read-only write elsewhere is still refused)
  const opage = await ctx.olive.newPage();
  await opage.goto(base + "/settings#account");
  const otoggle = opage.getByRole("switch", { name: "Email me when I'm mentioned" });
  await otoggle.waitFor();
  const before = (await json(ctx.olive, "get", "/api/me/mention-email")).mention_email;   // seats persist across reruns
  await otoggle.click();
  await waitFor(async () => (await json(ctx.olive, "get", "/api/me/mention-email")).mention_email === !before, "owner toggle");
  assert.equal((await ctx.olive.request.post(base + "/api/projects", { data: { name: "x" } })).status(), 403);
  // and flipping the owner did not move anyone else
  assert.equal((await json(ctx.vic, "get", "/api/me/mention-email")).mention_email, true);

  await json(ctx.olive, "post", "/api/me/prefs", { mention_email: before });
  assert.deepEqual(errors, []);
  console.log("Mention email: toggle, RFC 8058 headers, signed-out unsubscribe, one-click POST, resubscribe and owner seat passed.");
} finally {
  // seats persist across reruns: leave Vic's mention email at its default (on) even when a step above failed
  await ctx.vic?.request.post(base + "/api/me/prefs", { data: { mention_email: true } }).catch(() => {});
  if (pid) await ctx.dana?.request.delete(base + `/api/projects/${pid}`).catch(() => {});
  await Promise.all(Object.values(ctx).map((c) => c.close().catch(() => {})));
  await browser.close();
  sink.close();
}
