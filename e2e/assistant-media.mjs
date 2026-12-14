// Real React/Chromium, simulated speech and permission pickers; no tenant or AI calls.
import assert from "node:assert/strict";
import { existsSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createServer } from "../frontend/node_modules/vite/dist/node/index.js";
import react from "../frontend/node_modules/@vitejs/plugin-react/dist/index.js";
import { chromium } from "../frontend/node_modules/playwright/index.mjs";

const root = fileURLToPath(new URL("../frontend", import.meta.url));
const fixture = `
import React, { useState, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import Composer from '/src/components/assistant/Composer.jsx';
import { useVoice } from '/src/components/assistant/useVoice.js';
import { useScreenShare } from '/src/components/assistant/useScreenShare.js';
import { assistantApi } from '/src/components/assistant/assistantApi.js';
import '/src/styles/tokens.css';
import '/src/components/assistant/assistant.css';
function Probe() {
  window.voice = useVoice({ onFinal: t => window.finals.push(t), onError: t => window.notices.push(t) });
  window.share = useScreenShare({ onError: t => window.notices.push(t) });
  return null;
}
function App() {
  const [props, setProps] = useState({ busy: false, disabled: false });
  const ref = useRef();
  window.setProps = p => setProps(x => ({ ...x, ...p }));
  window.composer = ref;
  return <><Probe /><Composer ref={ref} {...props} placeholder="Ask about your takeoff"
    onSend={t => { window.sends.push(t); return window.acceptSend; }}
    onNotice={t => window.notices.push(t)} onStop={() => {}} /></>;
}
window.sends = []; window.notices = []; window.finals = []; window.acceptSend = true;
window.assistantApi = assistantApi;
window.mount = () => { window.root = createRoot(document.getElementById('root')); window.root.render(<React.StrictMode><App /></React.StrictMode>); };
window.mount();
`;
const server = await createServer({ root, configFile: false, plugins: [react(), {
  name: "assistant-media-fixture",
  resolveId: id => id === "/assistant-media-test.jsx" ? id : null,
  load: id => id === "/assistant-media-test.jsx" ? fixture : null,
  configureServer(vite) {
    vite.middlewares.use(async (req, res, next) => {
      if (req.url !== "/assistant-media-test") return next();
      res.setHeader("Content-Type", "text/html");
      res.end(await vite.transformIndexHtml(req.url, '<html><body><div id="root"></div><script type="module" src="/assistant-media-test.jsx"></script></body></html>'));
    });
  },
}], server: { host: "127.0.0.1", port: 0 }, logLevel: "error" });
let browser;
const errors = [];
let apiCalls = [];
try {
  await server.listen();
  const base = `http://127.0.0.1:${server.httpServer.address().port}`;
  const executablePath = process.env.OTP_CHROMIUM_PATH || ["/usr/bin/chromium", "/usr/bin/google-chrome"].find(existsSync);
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  async function pageFor(serverVoice = false) {
    const page = await browser.newPage();
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/api/**", async route => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/app/activity" || path === "/api/app/modules/analytics") return route.fulfill({ status: 204, body: "" });   // usage analytics, not part of this test
      apiCalls.push(path);
      assert.ok(["/api/transcribe/status", "/api/transcribe", "/api/assistant/stop"].includes(path), `Unexpected request: ${path}`);
      if (path === "/api/transcribe") assert.match(route.request().postData(), /filename="clip\.m4a"/, "recorder MIME determines the upload extension");
      if (path === "/api/transcribe" && page.holdTranscription) { page.transcriptionRoute = route; page.onHeld?.(); return; }
      if (path === "/api/assistant/stop") { page.onStopHeld?.(); return; }
      await route.fulfill({ json: path.endsWith("/status") ? { available: true } : { text: "Room two has LVT-1" } });
    });
    await page.addInitScript(({ serverVoice }) => {
      window.recognitions = []; window.screenRequests = 0; window.micRequests = 0; window.micStops = 0;
      class Recognition {
        constructor() { window.recognitions.push(this); }
        start() { if (window.failRecognition) throw new Error('cannot start'); this.active = true; }
        stop() { this.active = false; if (!window.deferRecognitionEnd) queueMicrotask(() => this.onend?.()); }
        abort() { this.stop(); }
        emit(text, final = true) {
          const result = [{ transcript: text }]; result.isFinal = final;
          this.onresult?.({ resultIndex: 0, results: [result] });
        }
      }
      window.SpeechRecognition = window.webkitSpeechRecognition = serverVoice ? undefined : Recognition;
      navigator.mediaDevices.getDisplayMedia = () => {
        window.screenRequests++;
        return new Promise(resolve => { window.resolveScreen = () => {
          const canvas = document.createElement('canvas'); canvas.width = 800; canvas.height = 600;
          const g = canvas.getContext('2d'); g.fillStyle = '#ffffff'; g.fillRect(0, 0, 800, 600);
          g.fillStyle = '#222222'; g.font = '24px sans-serif'; g.fillText('Maple Clinic — A101', 40, 40);
          window.screenStream = canvas.captureStream(5);
          resolve(window.screenStream);
        }; });
      };
      navigator.mediaDevices.getUserMedia = () => {
        window.micRequests++;
        return new Promise(resolve => { window.resolveMic = () => resolve({ getTracks: () => [{ stop: () => { window.micStops++; } }] }); });
      };
      class Recorder {
        constructor() { if (window.failRecorder) throw new Error('unsupported'); this.state = 'inactive'; this.mimeType = 'audio/mp4'; }
        start() { this.state = 'recording'; }
        stop() { this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['fictional audio'], { type: this.mimeType }) }); queueMicrotask(() => this.onstop?.()); }
      }
      window.MediaRecorder = Recorder;
    }, { serverVoice });
    await page.goto(base + "/assistant-media-test");
    await page.getByRole("textbox", { name: "Message the assistant" }).waitFor();
    return page;
  }
  // Attach, Share screen and Hands-free live in the composer's + menu (decluttered October 26).
  async function plusItem(page, name) {
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await page.getByRole("menuitem", { name, exact: true }).click();
  }
  const speech = await pageFor();
  await speech.clock.install();
  await plusItem(speech, "Hands-free");
  await speech.waitForFunction(() => window.recognitions.some(r => r.active));
  await speech.evaluate(() => window.recognitions.at(-1).emit("Check this floor"));
  await speech.clock.runFor(1000);
  await speech.evaluate(() => window.recognitions.at(-1).emit("before I price it", false));
  await speech.clock.runFor(2000);
  assert.equal(await speech.evaluate(() => window.sends.length), 0, "interim speech cancels an old send timer");
  await speech.evaluate(() => window.recognitions.at(-1).emit("before I price it"));
  await speech.clock.runFor(1400);
  assert.equal(await speech.evaluate(() => window.sends[0].text), "Check this floor before I price it");
  await plusItem(speech, "Hands-free");
  await speech.getByRole("textbox").fill("Existing draft");
  await plusItem(speech, "Hands-free");
  await speech.evaluate(() => window.recognitions.at(-1).emit("keep these words"));
  await plusItem(speech, "Hands-free");
  await speech.clock.runFor(2000);
  assert.equal(await speech.evaluate(() => window.sends.length), 1, "turning off hands-free prevents queued paid turns");
  assert.equal(await speech.getByRole("textbox").inputValue(), "Existing draft keep these words");
  await plusItem(speech, "Hands-free");
  await speech.evaluate(() => { window.recognitions.at(-1).emit("hold this thought"); window.setProps({ disabled: true }); });
  await speech.waitForFunction(() => !window.recognitions.at(-1).active);
  await speech.clock.runFor(2000);
  assert.equal(await speech.evaluate(() => window.sends.length), 1, "offline cancels auto-send");
  assert.match(await speech.getByRole("textbox").inputValue(), /hold this thought/);
  await speech.evaluate(() => window.setProps({ disabled: false }));
  await plusItem(speech, "Hands-free");
  await speech.evaluate(() => { window.acceptSend = false; });
  await speech.getByRole("button", { name: "Send", exact: true }).click();
  assert.match(await speech.getByRole("textbox").inputValue(), /hold this thought/, "a rejected send retains the draft");
  await speech.evaluate(() => { window.failRecognition = true; window.voice.start(); });
  assert.match(await speech.evaluate(() => window.notices.at(-1)), /couldn't start/);

  const pausedSpeech = await pageFor();
  await pausedSpeech.clock.install();
  await plusItem(pausedSpeech, "Hands-free");
  await pausedSpeech.waitForFunction(() => window.recognitions.some(r => r.active));
  await pausedSpeech.evaluate(() => { window.deferRecognitionEnd = true; window.pausedRecognition = window.recognitions.at(-1); window.setProps({ busy: true }); });
  await pausedSpeech.waitForFunction(() => !window.pausedRecognition.active);
  await pausedSpeech.evaluate(() => { window.pausedRecognition.emit('Keep this correction in the draft'); window.setProps({ busy: false }); });
  await pausedSpeech.clock.runFor(2000);
  assert.equal(await pausedSpeech.evaluate(() => window.sends.length), 0, "late final words from a paused session cannot launch another turn");
  assert.equal(await pausedSpeech.getByRole("textbox").inputValue(), "Keep this correction in the draft");

  const screen = await pageFor();
  await plusItem(screen, "Share screen");
  await plusItem(screen, "Share screen");
  assert.equal(await screen.evaluate(() => window.screenRequests), 1, "one picker at a time");
  await screen.getByRole("textbox").fill("Explain this drawing");
  await screen.evaluate(() => window.resolveScreen());
  await screen.waitForFunction(() => document.querySelector('video')?.readyState >= 2);
  const image = await screen.evaluate(() => {
    const c = document.createElement('canvas'); c.width = c.height = 10;
    return Array.from(Uint8Array.from(atob(c.toDataURL('image/png').split(',')[1]), c => c.charCodeAt(0)));
  });
  await screen.locator('input[type=file]').setInputFiles(Array.from({ length: 4 }, (_, i) => ({ name: `shot-${i}.png`, mimeType: 'image/png', buffer: Buffer.from(image) })));
  await screen.waitForFunction(() => document.querySelectorAll('.as-chip').length === 4);
  await screen.getByRole("button", { name: "Send", exact: true }).click();
  assert.equal(await screen.evaluate(() => window.sends.length), 0, "full image slots never silently omit the screen");
  assert.equal(await screen.getByRole("textbox").inputValue(), "Explain this drawing");
  await screen.getByRole("button", { name: "Remove shot-0.png", exact: true }).click();
  await screen.evaluate(() => Object.defineProperty(document.querySelector('video'), 'readyState', { configurable: true, value: 0 }));
  await screen.getByRole("button", { name: "Send", exact: true }).click();
  assert.equal(await screen.evaluate(() => window.sends.length), 0, "missing first frame blocks the request");
  assert.equal(await screen.getByRole("textbox").inputValue(), "Explain this drawing");
  await screen.evaluate(() => { delete document.querySelector('video').readyState; });
  await screen.getByRole("button", { name: "Send", exact: true }).click();
  assert.equal(await screen.evaluate(() => window.sends[0].attachments.length), 4);
  assert.match(await screen.evaluate(() => window.sends[0].attachments.at(-1).name), /^screen-/);
  if (process.env.OTP_E2E_EVIDENCE_DIR) {
    mkdirSync(process.env.OTP_E2E_EVIDENCE_DIR, { recursive: true });
    await screen.screenshot({ path: process.env.OTP_E2E_EVIDENCE_DIR + "/assistant-screen.png" });
  }
  await screen.evaluate(() => window.screenStream.getVideoTracks()[0].dispatchEvent(new Event('ended')));
  await screen.waitForFunction(() => !document.querySelector('video'));
  await screen.evaluate(() => { window.share.start(); window.share.stop(); window.resolveScreen(); });
  await screen.waitForFunction(() => window.screenStream.getTracks().every(t => t.readyState === 'ended'));
  await screen.evaluate(() => { window.share.start(); window.root.unmount(); window.resolveScreen(); });
  await screen.waitForFunction(() => window.screenStream.getTracks().every(t => t.readyState === 'ended'));

  const audio = await pageFor(true);
  await audio.waitForFunction(() => window.voice.mode === 'server');
  await audio.evaluate(() => { window.voice.start(); window.voice.start(); });
  assert.equal(await audio.evaluate(() => window.micRequests), 1, "one microphone permission request at a time");
  await audio.evaluate(() => { window.voice.stop(); window.resolveMic(); });
  await audio.waitForFunction(() => window.micStops === 1);
  await audio.evaluate(() => { window.failRecorder = true; window.voice.start(); window.resolveMic(); });
  await audio.waitForFunction(() => window.micStops === 2);
  assert.match(await audio.evaluate(() => window.notices.at(-1)), /couldn't record/);
  await audio.evaluate(() => { window.failRecorder = false; window.voice.start(); window.resolveMic(); });
  await audio.waitForFunction(() => window.voice.listening);
  await audio.evaluate(() => window.voice.stop());
  await audio.waitForFunction(() => window.finals.length === 1);
  assert.equal(await audio.evaluate(() => window.finals[0]), "Room two has LVT-1");
  audio.holdTranscription = true;
  const held = new Promise(resolve => { audio.onHeld = resolve; });
  await audio.evaluate(() => { window.voice.start(); window.resolveMic(); });
  await audio.waitForFunction(() => window.voice.listening);
  await audio.evaluate(() => window.voice.stop());
  await audio.waitForFunction(() => window.voice.transcribing);
  await held;
  await audio.evaluate(() => window.root.unmount());
  await audio.transcriptionRoute?.fulfill({ json: { text: "late transcript" } }).catch(() => {});
  assert.equal(await audio.evaluate(() => window.finals.length), 1, "unmounted session cannot deliver late words");
  const pending = await pageFor(true);
  await pending.waitForFunction(() => window.voice.mode === 'server');
  await pending.evaluate(() => { window.voice.start(); window.root.unmount(); window.resolveMic(); });
  await pending.waitForFunction(() => window.micStops === 1);
  const deadlines = await pageFor(true);
  await deadlines.waitForFunction(() => window.voice.mode === 'server');
  await deadlines.clock.install();
  await deadlines.evaluate(() => { window.voice.start(); window.resolveMic(); });
  await deadlines.waitForFunction(() => window.voice.listening);
  await deadlines.clock.runFor(120_000);
  await deadlines.waitForFunction(() => window.finals.length === 1);
  assert.match(await deadlines.evaluate(() => window.notices.at(-1)), /two minutes/);
  deadlines.holdTranscription = true;
  const stalled = new Promise(resolve => { deadlines.onHeld = resolve; });
  await deadlines.evaluate(() => {
    window.assistantApi.transcribe(new Blob(['fictional audio'], { type: 'audio/mp4' }), 'clip.m4a')
      .catch(e => { window.transcriptionError = { code: e.code, message: e.message }; });
  });
  await stalled;
  await deadlines.clock.runFor(75_000);
  await deadlines.waitForFunction(() => window.transcriptionError?.code === 'timeout');
  assert.match(await deadlines.evaluate(() => window.transcriptionError.message), /shorter recording/);
  const stopHeld = new Promise(resolve => { deadlines.onStopHeld = resolve; });
  await deadlines.evaluate(() => { window.assistantApi.stop('fictional-turn').then(result => { window.stopResult = result; }); });
  await stopHeld;
  await deadlines.clock.runFor(10_000);
  await deadlines.waitForFunction(() => window.stopResult?.stopped === false);
  assert.deepEqual(errors, []);
  assert.equal(apiCalls.some(p => ['/api/assistant/stream', '/api/assistant/chat'].includes(p)), false, "zero model calls");
  console.log("Assistant media: hands-free timing/drafts/offline, image capacity, capture cleanup, permission races, recorder/recognition failures, MIME, cancelled transcription and recording/transcription/stop deadlines passed; zero AI calls.");
} finally {
  await browser?.close();
  await server.close();
}
