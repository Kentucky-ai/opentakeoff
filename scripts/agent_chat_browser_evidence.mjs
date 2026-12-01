// Drive the real built UI; backend/provider are bound to an isolated fixture.
// The private configuration contains a fictional session cookie; never export it.
import { readFile, writeFile } from "node:fs/promises";
const { chromium } = await import(process.env.AGENT_EVAL_PLAYWRIGHT_MODULE || "playwright");
const cfg = JSON.parse(await readFile(process.argv[2], "utf8"));
const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", headless: true, args: ["--no-sandbox"] });
let activePage;
try {
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 }, recordVideo: { dir: cfg.output, size: { width: 1920, height: 1080 } } });
  await context.addCookies([{ name: "spline_session", value: cfg.cookie, url: cfg.base }]);
  await context.addInitScript(({ user }) => localStorage.setItem(`otp.assistant.v1:${user}`, JSON.stringify({ open: true, width: 560, details: true })), { user: cfg.user });
  if (cfg.flow === "reload") await context.addInitScript(() => {
    const original = window.fetch.bind(window);
    window.fetch = async (input, init = {}) => {
      const url = String(input);
      if (url.endsWith("/api/assistant/stream") && init.method === "POST")
        sessionStorage.setItem("fixture.chatPosts", String(Number(sessionStorage.getItem("fixture.chatPosts") || 0) + 1));
      const response = await original(input, init);
      if (url.includes("/assistant/runs/") && url.includes("/events")) {
        const page = await response.clone().json();
        sessionStorage.setItem("fixture.replayGets", String(Number(sessionStorage.getItem("fixture.replayGets") || 0) + 1));
        sessionStorage.setItem("fixture.replayEvents", JSON.stringify([...(JSON.parse(sessionStorage.getItem("fixture.replayEvents") || "[]")), ...(page.events || [])]));
      }
      if (!url.endsWith("/api/assistant/stream") || init.method !== "POST") return response;
      const reader = response.body.getReader(), decoder = new TextDecoder(), encoder = new TextEncoder();
      let buffer = "";
      return new Response(new ReadableStream({ async pull(controller) {
        const next = await reader.read();
        if (next.done) { controller.close(); return; }
        buffer += decoder.decode(next.value, { stream: true });
        let at;
        while ((at = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, at + 2); buffer = buffer.slice(at + 2);
          controller.enqueue(encoder.encode(frame));
          if (/"kind"\s*:\s*"done_tool"/.test(frame)) {
            window.__reloadReady = true;
            await new Promise(() => {}); return;
          }
        }
      } }), { status: response.status, headers: response.headers });
    };
  });
  if (cfg.flow === "disconnect") await context.addInitScript(() => {
    const original = window.fetch.bind(window);
    window.__chatPosts = 0; window.__replayGets = 0; window.__keptFrames = []; window.__replayEvents = [];
    window.fetch = async (input, init = {}) => {
      const url = String(input);
      const response = await original(input, init);
      if (url.includes("/assistant/runs/") && url.includes("/events")) {
        window.__replayGets++;
        const page = await response.clone().json(); window.__replayEvents.push(...(page.events || []));
      }
      if (!url.endsWith("/api/assistant/stream") || init.method !== "POST") return response;
      window.__chatPosts++;
      const reader = response.body.getReader(), decoder = new TextDecoder(), encoder = new TextEncoder();
      let buffer = "";
      const body = new ReadableStream({ async pull(controller) {
        const next = await reader.read();
        if (next.done) { controller.close(); return; }
        buffer += decoder.decode(next.value, { stream: true });
        let at;
        while ((at = buffer.indexOf("\n\n")) >= 0) {
          const frame = buffer.slice(0, at + 2); buffer = buffer.slice(at + 2);
          window.__keptFrames.push(frame); controller.enqueue(encoder.encode(frame));
          if (/"kind"\s*:\s*"done_tool"/.test(frame)) {
            controller.close(); await reader.cancel().catch(() => {}); return;
          }
        }
      } });
      return new Response(body, { status: response.status, headers: response.headers });
    };
  });
  const page = await context.newPage();
  activePage = page;
  const requests = { chat_posts: 0, summary_gets: 0, diagnostic_removals: 0 };
  page.on("request", req => {
    if (req.url().endsWith("/api/assistant/stream") && req.method() === "POST") requests.chat_posts++;
    if (req.url().endsWith("/summary") && req.method() === "GET") requests.summary_gets++;
    if (req.url().endsWith("/redact") && req.method() === "POST") requests.diagnostic_removals++;
  });
  // Keep browser resources within the fictional local environment.
  await page.route("**/*", route => new URL(route.request().url()).origin === cfg.base ? route.continue() : route.abort());
  const canvasUrl = `${cfg.base}/projects/${cfg.project}/canvas${cfg.sheet ? `?sheet=${encodeURIComponent(cfg.sheet)}` : ""}`;
  await page.goto(cfg.sheet ? canvasUrl : `${cfg.base}/projects/${cfg.project}`, { waitUntil: "domcontentloaded" });
  if (cfg.sheet) {
    // Empty canvases can hydrate into the gallery after a URL jump. Open the
    // requested sheet through its real View button and require drawing pixels.
    const card = page.locator(`[data-sheetkey=${JSON.stringify(cfg.sheet)}]`);
    await page.waitForFunction(sheet => [...document.querySelectorAll("canvas")].some(c =>
      c.width > 1000 && c.getClientRects().length && c.getBoundingClientRect().width > 100)
      || [...document.querySelectorAll("[data-sheetkey]")].some(c => c.dataset.sheetkey === sheet && c.getClientRects().length), cfg.sheet);
    if (await card.isVisible()) await card.getByRole("button", { name: "View", exact: true }).click();
    await page.waitForFunction(() => [...document.querySelectorAll("canvas")].some(c =>
      c.width > 1000 && c.getClientRects().length && c.getBoundingClientRect().width > 100));
  }
  // Opening the sheet gallery can collapse the dock after preference hydration.
  // Finish the real sheet navigation first, then open chat with its user shortcut.
  await page.locator(".as-panel, .as-launcher").first().waitFor({ state: "attached" });
  if (!(await page.getByRole("textbox", { name: "Message the assistant" }).isVisible())) {
    await page.keyboard.press("Control+j");
  }
  await page.getByRole("textbox", { name: "Message the assistant" }).waitFor();
  await page.getByRole("textbox", { name: "Message the assistant" }).fill(cfg.instruction);
  const pending = page.waitForResponse(r => r.url().endsWith("/api/assistant/stream") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Send", exact: true }).click();
  let response = await pending;
  let text = ["disconnect", "reload"].includes(cfg.flow) ? "" : await response.text();
  let reloadFlow;
  if (cfg.flow === "reload") {
    await page.waitForFunction(() => window.__reloadReady === true);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.getByRole("textbox", { name: "Message the assistant" }).waitFor();
    await page.waitForFunction(() => JSON.parse(sessionStorage.getItem("fixture.replayEvents") || "[]").some(e => e.kind === "final"));
    const replay = await page.evaluate(() => ({ posts: Number(sessionStorage.getItem("fixture.chatPosts")),
      gets: Number(sessionStorage.getItem("fixture.replayGets")), events: JSON.parse(sessionStorage.getItem("fixture.replayEvents") || "[]") }));
    if (replay.posts !== 1 || replay.gets < 1) throw new Error("reload recovery reposted or failed to read saved evidence");
    text = replay.events.map(e => `data: ${JSON.stringify(e)}\n\n`).join("");
    reloadFlow = { post_count: replay.posts, replay_get_count: replay.gets, reloaded_after_first_tool_result: true };
  }
  await page.getByRole("button", { name: "Stop", exact: true }).waitFor({ state: "hidden" });
  let reconnectFlow;
  if (cfg.flow === "disconnect") {
    const replay = await page.evaluate(() => ({ posts: window.__chatPosts, gets: window.__replayGets,
      frames: window.__keptFrames, events: window.__replayEvents }));
    if (replay.posts !== 1 || replay.gets < 1 || !replay.events.some(e => e.kind === "final")) {
      await writeFile(`${cfg.output}/reconnect-failure.json`, JSON.stringify({ ...replay,
        panel_text: await page.locator(".as-panel").innerText() }, null, 2));
      await page.screenshot({ path: `${cfg.output}/reconnect-failure.png`, fullPage: true });
      throw new Error("UI did not recover the saved final through GET-only replay");
    }
    text = replay.frames.join("") + replay.events.map(e => `data: ${JSON.stringify(e)}\n\n`).join("");
    reconnectFlow = { post_count: replay.posts, replay_get_count: replay.gets, lost_after_first_tool_result: true };
  }
  let approvalFlow;
  let evidenceFlow;
  if (cfg.flow === "evidence") {
    await page.getByText("Saved execution evidence", { exact: true }).click();
    await page.getByRole("button", { name: "Remove diagnostic content", exact: true }).waitFor();
    await page.screenshot({ path: `${cfg.output}/execution-evidence.png`, fullPage: true });
    await page.getByRole("button", { name: "Remove diagnostic content", exact: true }).click();
    const removedReply = page.waitForResponse(r => r.url().endsWith("/redact") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Confirm removal", exact: true }).click();
    const removed = await (await removedReply).json();
    if (!removed.diagnostic_content_removed) throw new Error("signed-in removal did not redact the diagnostic journal");
    await page.getByText(/Diagnostic content removed\./).waitFor();
    await page.screenshot({ path: `${cfg.output}/execution-evidence-removed.png`, fullPage: true });
    if (requests.chat_posts !== 1 || requests.diagnostic_removals !== 1 || requests.summary_gets < 1)
      throw new Error("evidence review/removal duplicated the planner request or did not use real routes");
    evidenceFlow = { ...requests, signed_in_removal: true, diagnostic_content_removed: true,
      verification: removed.verification, automatic_execution_resume: removed.automatic_execution_resume };
  }
  if (cfg.flow === "approval") {
    await page.getByRole("button", { name: "Approve change", exact: true }).waitFor();
    await page.screenshot({ path: `${cfg.output}/approval-pending.png`, fullPage: true });
    const initialText = text;
    const decisionReply = page.waitForResponse(r => r.url().endsWith("/decision") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Approve change", exact: true }).click();
    const decision = await (await decisionReply).json();
    if (decision.state !== "approved") throw new Error("real user decision did not approve the request");
    await page.screenshot({ path: `${cfg.output}/approval-approved.png`, fullPage: true });
    const continued = page.waitForResponse(r => r.url().endsWith("/api/assistant/stream") && r.request().method() === "POST");
    await page.getByRole("button", { name: "Continue approved request", exact: true }).click();
    response = await continued;
    text = await response.text();
    await page.getByRole("button", { name: "Stop", exact: true }).waitFor({ state: "hidden" });
    approvalFlow = { initial_text: initialText, decision_state: decision.state,
      approved_action: decision.action, continued_through_ui: true };
  }
  await page.screenshot({ path: `${cfg.output}/chat.png`, fullPage: true });
  const chatText = await page.locator(".as-panel").innerText();
  if (!cfg.sheet) await page.goto(canvasUrl, { waitUntil: "domcontentloaded" });
  await page.screenshot({ path: `${cfg.output}/canvas.png`, fullPage: true });
  const video = page.video();
  await context.close();
  await video.saveAs(`${cfg.output}/chat-flow.webm`);
  await writeFile(cfg.result, JSON.stringify({ status_code: response.status(), headers: { "content-type": response.headers()["content-type"] },
    text, browser_panel_text: chatText, screenshots: ["chat.png", "canvas.png"], video: "chat-flow.webm",
    approval_flow: approvalFlow, reconnect_flow: reconnectFlow, reload_flow: reloadFlow, evidence_flow: evidenceFlow }, null, 2));
} catch (error) {
  if (activePage && !activePage.isClosed()) {
    await activePage.screenshot({ path: `${cfg.output}/browser-failure.png`, fullPage: true }).catch(() => {});
    await writeFile(`${cfg.output}/browser-failure.json`, JSON.stringify({
      error: String(error), page_text: await activePage.locator("body").innerText(),
      state: await activePage.evaluate(() => ({
        sheets: [...document.querySelectorAll("[data-sheetkey]")].map(el => el.dataset.sheetkey),
        canvases: [...document.querySelectorAll("canvas")].map(el => ({width:el.width,height:el.height})),
      })),
    }, null, 2));
  }
  throw error;
} finally {
  await browser.close();
}
