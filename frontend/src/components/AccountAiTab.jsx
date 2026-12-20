// Settings › Account & AI (the first tab): who is signed in to Kentucky AI and the company, Sign out, "No key needed",
// the AI model (from the company's Marketplace LLMs), connecting your own AI agent through MCP, and the optional note on
// using Kentucky AI from other software. Tokens never reach this page; the app asks for no provider key of its own.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import Notice from "./Notice.jsx";
import SettingsCard from "./SettingsCard.jsx";
import UsageSetting from "./UsageSetting.jsx";
import { ANALYTICS_ALWAYS, ANALYTICS_ASK, useAnalyticsCapture, useDesktopUsage } from "../lib/desktopUsage.js";
import { openExternal, signOut, startSignIn, useAccount } from "../lib/account.js";
import { companyRole, signedInAs } from "../lib/signedInAs.js";
import { openPortal } from "../lib/portal.js";
import { useKentuckyExtensions } from "../hooks/useKentuckyExtensions.js";
import { useHostedWorkspace } from "../lib/hostedWorkspace.js";
import { freeLeft, useBilling } from "../lib/billing.js";
import { priceStep, questionUsd } from "../lib/modelPrice.js";
import { AI_KINDS, cardState, freeRuleWords, smallMoney } from "../lib/stacks.js";
import { AddCardButton } from "./AddCardCard.jsx";
import "../styles/account.css";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// a Settings card whose head folds its body (components/SettingsCard.jsx)
const Section = SettingsCard;

function AccountCard({ isAdmin, teams }) {
  const view = useKentuckyExtensions();
  const hosted = useHostedWorkspace();   // the Teams section: a hosted workspace's only (lib/hostedWorkspace.js)
  const a = useAccount();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [retry, setRetry] = useState(null);   // "signin" | "create" when sign-in was unavailable
  const inside = a.state === "signed_in" || a.state === "offline";
  const p = a.profile || {};
  const go = async (intent) => {
    setErr(""); setRetry(null);
    try { await startSignIn(intent); } catch (e) { setErr(e.message); setRetry(e.retryIntent || null); }
  };
  return (
    <Section id="aa-account" title={tx("Kentucky AI account")}
      sub={inside ? tx("Your company's Kentucky AI extensions and models work here with no API key.") : tx("Sign in to use what your company added on Kentucky AI. Everything else works without an account.")}>
      {inside ? (<>
        <dl className="aa-kv" data-testid="aa-who">
          <dt>{tx("Signed in as")}</dt><dd>{signedInAs(p)}</dd>
          <dt>{tx("Company")}</dt><dd>{p.company || "—"}</dd>
          <dt>{tx("Role")}</dt><dd>{companyRole(p.role)}{p.can_add_paid ? " " + tx("· can add paid features") : p.owner_name ? " " + tx("· {{owner_name}} adds paid features", { owner_name: p.owner_name }) : ""}</dd>
          <dt>{tx("API key")}</dt><dd><Tx k={"<0>No key needed</0> — the app uses your sign-in, refreshed automatically, stored encrypted on this computer."} c={[<b />]} /></dd>
        </dl>
        {a.state === "offline" && <Notice tone="warn">{tx("Kentucky AI can't be reached right now. You keep working on your last known account; it reconnects on its own.")}</Notice>}
        <div className="aa-row" style={{ marginTop: 12 }}>
          <button type="button" className="ot-btn" disabled={busy} onClick={async () => { setBusy(true); try { await signOut(); } catch (e) { setErr(e.message); } setBusy(false); }}>{tx("Sign out")}</button>
        </div>
      </>) : (<>
        {a.state === "not_allowed" && <Notice tone="warn"><b>{tx("Your account can't use this app yet.")}</b> {a.message}</Notice>}
        {a.reason === "session_ended" && <Notice tone="info">{a.message || tx("Your sign-in ended.")}{a.last_name ? " " + tx("Sign in again as {{last_name}}.", { last_name: a.last_name }) : ""}</Notice>}
        <div className="aa-row">
          <button type="button" className="ot-btn ot-btn-primary" onClick={() => go("signin")}>{tx("Sign in with Kentucky AI")}</button>
          <button type="button" className="ot-btn" onClick={() => go("create")}>{tx("Create an account")}</button>
        </div>
      </>)}
      {hosted && view.features?.teams && teams}
      {err && <Notice tone={retry ? "warn" : "danger"} onClose={() => { setErr(""); setRetry(null); }}>{err}
        {retry && <> <button type="button" className="ot-btn ot-btn-sm" onClick={() => go(retry)}>{tx("Retry")}</button></>}</Notice>}
    </Section>
  );
}

// Every in-app AI task (the Assistant, reading drawings, extraction) runs through Kentucky AI, billed to the company: the
// signed-in account. The app asks for no key; the one setting is which of
// the company's Marketplace LLMs to use.
function AiModel({ isAdmin }) {
  const a = useAccount();
  const view = useKentuckyExtensions();
  const [s, setS] = useState(null);
  const [models, setModels] = useState([]);
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({});
  useEffect(() => {
    api.assistantProviderStatus().then((v) => { setS(v); setModel(v.kentucky?.model || v.model || ""); })
      .catch((e) => setMsg({ tone: "danger", text: e.message }));
  }, [a.state, view.signed_in]);
  useEffect(() => {
    api.marketplace().then((m) => setModels((m.models || []).filter((x) => x.kind === "llm" || x.kind === "chat"))).catch(() => {});
  }, [a.state, view.signed_in]);
  const on = !!s?.configured;
  const billing = useBilling();
  const [confirm, setConfirm] = useState(null);   // a pricier model picked: { from, to, times } until Switch or Keep
  const current = s?.kentucky?.model || s?.model || "";
  const save = async (sure = false) => {
    const step = sure ? null : priceStep(models, current, model);
    if (step) { setConfirm(step); return; }
    setConfirm(null);
    setBusy(true); setMsg({});
    try { const v = await api.assistantProviderConfigure({ provider: "kentucky", model }); setS(v); setMsg({ tone: "positive", text: tx("Saved. Every AI task uses this model.") }); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setBusy(false);
  };
  const ids = [...new Set([model, ...models.map((x) => x.id)].filter(Boolean))];
  return (
    <Section id="aa-assistant" title="AI" sub={tx("The Assistant, reading drawings and extraction all run on Kentucky AI, billed to your company.")}>
      {!s ? <p className="ot-help">…</p> : !on ? (
        <p data-testid="aa-current" style={{ margin: 0 }}><b>{tx("Sign in to Kentucky AI to use AI features.")}</b></p>
      ) : (<>
        {cardState(billing, AI_KINDS) === "needs_card"
          ? <p data-testid="aa-current" data-state="needs_card" style={{ margin: "0 0 10px", display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span><Tx k={"Added — needs a card: <0>Kentucky AI</0>"} c={[<b />]} />{s.model ? <> · <code>{s.model}</code></> : null}</span>
              <AddCardButton className="ot-btn ot-btn-sm ot-btn-primary" /></p>
          : <p data-testid="aa-current" data-state={cardState(billing, AI_KINDS)} style={{ margin: "0 0 10px" }}><Tx k={"On: <0>Kentucky AI</0>"} c={[<b />]} />{s.model ? <> · <code>{s.model}</code></> : null}
              {/* no card, free questions or AI takeoff runs left: it runs now; the same free line as the canvas's pill */}
              {cardState(billing, AI_KINDS) === "free" && <span className="ot-help" style={{ display: "block", marginTop: 4 }} data-testid="aa-free-rule">{freeRuleWords(billing, AI_KINDS)}</span>}</p>}
        <div className="aa-row">
          <select className="ot-input" aria-label={tx("Kentucky AI model")} value={model} onChange={(e) => { setModel(e.target.value); setConfirm(null); }} disabled={!isAdmin}>
            {ids.map((id) => { const m = models.find((x) => x.id === id); const q = smallMoney(questionUsd(m));
              return <option key={id} value={id}>{m?.name || id}{q ? ` · ${tx("about {{price}} a question", { price: q })}` : ""}</option>; })}
          </select>
          <button type="button" className="ot-btn ot-btn-primary" disabled={busy || !isAdmin || !model || model === current} onClick={() => save()}>{tx("Use this model")}</button>
        </div>
        {confirm && confirm.to.id === model && (
          <div className="pf-locked is-compact" role="alertdialog" aria-labelledby="aa-price-step" data-testid="aa-price-step" style={{ marginTop: 10 }}>
            <div className="pf-locked-head"><h2 id="aa-price-step">{tx("{{to}} costs about {{times}}× {{from}}", { to: confirm.to.name, times: confirm.times, from: confirm.from.name })}</h2></div>
            <p>{tx("Every AI task in the app (the Assistant, reading drawings, extraction) would use it, billed to your company: {{to}} per 1M tokens against {{from}} now.", { to: confirm.toPrice, from: confirm.fromPrice })}</p>
            {freeLeft(billing, "questions") > 0 && <p className="pf-locked-note">{tx("Your free Assistant questions are answered by the free model either way.")}</p>}
            <div className="pf-locked-actions">
              <button type="button" className="ot-btn" onClick={() => { setConfirm(null); setModel(current); }}>{tx("Keep {{from}}", { from: confirm.from.name })}</button>
              <button type="button" className="ot-btn ot-btn-primary" data-testid="aa-price-sure" onClick={() => save(true)}>{tx("Switch to {{to}}", { to: confirm.to.name })}</button>
            </div>
          </div>)}
        <p className="ot-help" style={{ margin: "6px 0 0" }}>{tx("The models come from your company's Marketplace.")}{!isAdmin ? " " + tx("Only an admin changes it.") : ""}</p>
      </>)}
      <Notice tone={msg.tone || "info"} onClose={() => setMsg({})}>{msg.text}</Notice>
    </Section>
  );
}

// A person's own AI subscription is not an app setting: they connect their own agent to the opentakeoff MCP server.
// Connect mints this install's agent token (backend mcp_api.py). In the local app it goes straight into the file the
// MCP server reads (~/.opentakeoff/mcp.json), so the install command carries no secret; a hosted install shows the
// token once to paste into the agent's config.
function Copy({ text, label }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className="ot-btn" onClick={async () => { try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* select and copy by hand */ } }}>
      {done ? tx("Copied") : label || tx("Copy")}
    </button>
  );
}

function Snippet({ title, text, testid }) {
  return (
    <div className="aa-snippet" data-testid={testid}>
      <div className="aa-row" style={{ justifyContent: "space-between" }}><b>{title}</b><Copy text={text} /></div>
      <pre className="aa-pre" style={{ whiteSpace: "pre-wrap", wordBreak: "break-all", margin: "4px 0 0" }}><code>{text}</code></pre>
    </div>
  );
}

// What each one-click card says about Claude Desktop (backend claude_desktop.status: connected / outdated / not_connected).
function desktopLine(d) {
  if (!d) return { tone: "muted", text: tx("Checking…") };
  if (d.refused) return { tone: "muted", text: tx("Available in the OpenTakeoff desktop app.") };
  if (!d.available) return { tone: "muted", text: tx("This copy of OpenTakeoff has no built-in connector. Use the setup under Advanced.") };
  if (d.state === "connected") return { tone: "positive", text: tx("Connected to Claude Desktop") };
  if (!d.installed) return { tone: "muted", text: tx("Claude Desktop isn't installed on this computer.") };
  if (d.state === "outdated") return { tone: "warning", text: tx("Claude Desktop has an older OpenTakeoff connection. Update it to use the one in this app.") };
  return { tone: "muted", text: tx("Not connected yet") };
}

function Status({ tone, children, testid }) {
  return <p className="aa-status" data-tone={tone} data-testid={testid}><span className="aa-status-dot" aria-hidden="true" />{children}</p>;
}

function ConnectCard({ id, title, what, status, foot, children }) {
  return (
    <div className="aa-connect-card" data-testid={id} role="group" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`}>{title}</h3>
      <p className="aa-connect-what">{what}</p>
      {status}
      {children}
      <div className="aa-card-foot">{foot}</div>
    </div>
  );
}

// A copy button that first makes sure this install has an agent token (local app: Connect writes it to mcp.json).
function CopyStep({ text, label, before, testid, primary }) {
  const [done, setDone] = useState(false);
  return (
    <button type="button" className={primary ? "ot-btn ot-btn-primary" : "ot-btn"} data-testid={testid} disabled={!text} onClick={async () => {
      try { if (before) await before(); await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch { /* the Advanced section shows the text to copy by hand */ }
    }}>{done ? tx("Copied") : label}</button>
  );
}

function ClaudeDesktopCard({ local, connectedNow }) {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({});
  const load = () => api.claudeDesktopStatus().then(setD).catch((e) => setD(e.status === 403 || e.status === 404 ? { refused: true } : { available: false, error: e.message }));
  useEffect(() => {
    if (!local) { setD({ refused: true }); return undefined; }
    load();
    // the install happens in Claude Desktop: look again when the person comes back to this window
    const again = () => { if (document.visibilityState !== "hidden") load(); };
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [local]);   // eslint-disable-line react-hooks/exhaustive-deps
  const go = async (method) => {
    setBusy(true); setMsg({});
    try {
      const r = await api.claudeDesktopConnect(method);
      if (r.status) setD(r.status);
      connectedNow();
      if (r.method === "config") setMsg({ tone: "positive", text: r.changed ? tx("Done. Quit Claude Desktop and open it again to finish. Your previous settings were saved next to the file.") : tx("Already set up. If you don't see OpenTakeoff in Claude Desktop, quit it and open it again.") });
      else if (r.opened) setMsg({ tone: "info", text: tx("Claude Desktop is asking to install OpenTakeoff. Click Install there, then start a new chat.") });
      else setMsg({ tone: "warning", text: tx("Claude Desktop didn't open the installer. Add OpenTakeoff to Claude Desktop's settings file instead."), retry: true });
    } catch (e) {
      if (e.detail?.code === "claude_desktop_missing") setD((old) => ({ ...(old || {}), installed: false }));
      setMsg({ tone: "danger", text: e.message });
    }
    setBusy(false);
  };
  const line = desktopLine(d);
  const usable = d && !d.refused && d.available;
  const download = d?.download_url || "https://claude.ai/download";
  return (
    <ConnectCard id="aa-claude-desktop" title={tx("Claude Desktop")} what={tx("Use your Claude subscription in Claude Desktop.")}
      status={<Status tone={line.tone} testid="aa-claude-desktop-state">{line.text}</Status>}
      foot={usable && (d.installed === false && d.state !== "connected"
        ? <><button type="button" className="ot-btn ot-btn-primary" onClick={() => openExternal(download)}>{tx("Download Claude Desktop")}</button>
            <button type="button" className="aa-linkbtn" disabled={busy} onClick={load}>{tx("Check again")}</button></>
        : <><button type="button" className={d.state === "connected" ? "ot-btn" : "ot-btn ot-btn-primary"} disabled={busy} data-testid="aa-claude-desktop-connect" onClick={() => go("auto")}>
              {d.state === "connected" ? tx("Connect again") : d.state === "outdated" ? tx("Update connection") : tx("Connect Claude Desktop")}</button>
            <button type="button" className="aa-linkbtn" disabled={busy} onClick={() => go("config")}>{tx("Use the settings file instead")}</button></>)}>
      <Notice tone={msg.tone || "info"} onClose={() => setMsg({})}>{msg.text}</Notice>
    </ConnectCard>
  );
}

function ChatGptCard({ codex, before }) {
  const [steps, setSteps] = useState(false);
  return (
    <ConnectCard id="aa-chatgpt" title={tx("ChatGPT")} what={tx("Use your ChatGPT plan through Codex.")}
      status={<Status tone="muted">{tx("Codex comes with ChatGPT plans")}</Status>}
      foot={<><CopyStep text={codex} label={tx("Copy Codex setup")} before={before} testid="aa-chatgpt-copy" primary />
        <button type="button" className="aa-linkbtn" aria-expanded={steps} onClick={() => setSteps((v) => !v)}>{steps ? tx("Hide the steps") : tx("How to set it up")}</button></>}>
      {steps && (
        <ol className="aa-steps" data-testid="aa-chatgpt-steps">
          <li>{tx("Install Codex (the app, the command line or the editor extension) and sign in with your ChatGPT account.")}</li>
          <li><Tx k={"Paste the copied setup at the end of Codex's settings file, <0>~/.codex/config.toml</0>."} c={[<code />]} /></li>
          <li>{tx("Restart Codex and ask it to list your OpenTakeoff projects.")}</li>
          <li className="aa-steps-note">{tx("The ChatGPT app itself only connects to online services, not to apps on your computer.")}</li>
        </ol>)}
    </ConnectCard>
  );
}

function ClaudeCodeCard({ command, before }) {
  const [show, setShow] = useState(false);
  return (
    <ConnectCard id="aa-claude-code" title={tx("Claude Code")} what={tx("Use Claude Code in your terminal.")}
      status={<Status tone="muted">{tx("For command-line users")}</Status>}
      foot={<><CopyStep text={command} label={tx("Copy command")} before={before} testid="aa-claude-code-copy" primary />
        <button type="button" className="aa-linkbtn" aria-expanded={show} onClick={() => setShow((v) => !v)}>{show ? tx("Hide the command") : tx("Show the command")}</button></>}>
      {show && <pre className="aa-cmd" data-testid="aa-claude-code-cmd">{command}</pre>}
    </ConnectCard>
  );
}

export function OwnAgent() {
  const [s, setS] = useState(null);
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({});
  useEffect(() => { api.mcpConnection().then(setS).catch((e) => setMsg({ tone: "danger", text: e.message })); }, []);
  const run = async (fn, ok) => {
    setBusy(true); setMsg({});
    try { const v = await fn(); setS((old) => ({ ...old, ...v })); setToken(v.token || ""); if (ok) setMsg({ tone: "positive", text: ok }); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setBusy(false);
  };
  // the one-click cards: in the local app a copy or install first connects (the server reads the token from mcp.json)
  const ensure = async () => { if (s?.local && !s.connected) { const v = await api.mcpConnect(); setS((old) => ({ ...old, ...v })); } };
  const install = s?.install;
  const mine = install?.bundled || install;   // the copy inside this app when there is one
  const json = (cfg) => JSON.stringify(cfg, null, 2);
  return (
    <Section id="aa-agent" title={tx("Connect your own AI agent")} sub={tx("Optional. Use your own Claude or ChatGPT subscription to work on your plans.")}>
      <div data-testid="aa-own-agent" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <p className="ot-help" style={{ margin: 0 }}>{tx("Your AI assistant can read your plans, draft takeoffs and work on estimates here. What it draws lands as pencil for you to review, and estimate changes wait for your approval. We charge nothing for your AI subscription.")}</p>
        <div className="aa-connect">
          <ClaudeDesktopCard local={!!s?.local} connectedNow={() => setS((old) => old && ({ ...old, connected: true }))} />
          <ChatGptCard codex={mine?.codex || ""} before={ensure} />
          <ClaudeCodeCard command={mine?.claude_code || ""} before={ensure} />
        </div>
        <details className="aa-advanced" data-testid="aa-agent-advanced" open={s && !s.local ? true : undefined}>
          <summary>{tx("Advanced")}</summary>
          <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 10 }}>
            <p className="ot-help" style={{ margin: 0 }}><Tx k={"Your own AI agent can read your plans, draft takeoffs and work on estimates here through the <0>opentakeoff</0> MCP server. It runs on your own AI subscription, and we charge nothing for that LLM. What it draws lands as pencil for you to review, and estimate changes wait for your approval here. Kentucky AI vision models and the Plan Indexer are billed per use to your company, as in the app."} c={[<b />]} /></p>
            {s && (
              <div className="aa-row">
                {s.connected
                  ? <><span data-testid="aa-agent-state">{tx("Connected")}{s.created ? ` since ${new Date(s.created).toLocaleDateString(appLocale())}` : ""}.</span>
                    <button type="button" className="ot-btn" disabled={busy} onClick={() => run(api.mcpConnect, tx("A new token replaced the old one."))}>{tx("Replace token")}</button>
                    <button type="button" className="ot-btn" disabled={busy} onClick={() => run(api.mcpDisconnect, tx("Disconnected. Your agent can no longer reach this app."))}>{tx("Disconnect")}</button></>
                  : <button type="button" className="ot-btn ot-btn-primary" disabled={busy} data-testid="aa-agent-connect"
                      onClick={() => run(api.mcpConnect, s.local ? tx("Connected. Now add the server to your agent with one of the commands below.") : tx("Connected. Copy the token now: it is shown only once."))}>
                      {tx("Connect your own AI agent")}</button>}
              </div>
            )}
            {token && !s?.local && (
              <div className="aa-snippet" data-testid="aa-agent-token">
                <div className="aa-row" style={{ justifyContent: "space-between" }}><b>{tx("Agent token (shown once)")}</b><Copy text={token} /></div>
                <p className="ot-help" style={{ margin: 0 }}>{tx("Put it in your agent's config as OPENTAKEOFF_AGENT_TOKEN. Treat it like a password.")}</p>
              </div>
            )}
            {s?.connected && s.local && <p className="ot-help" style={{ margin: 0 }}><Tx k={"The server finds this app and its token on its own (in <0/>): nothing to paste."} c={[s.discovery_file || "~/.opentakeoff/mcp.json"]} /></p>}
            {install && s?.connected && (<>
              {install.bundled ? (<>
                {/* the copy inside this app has the premium tools and updates with the app: every format runs it */}
                <p className="ot-help" style={{ margin: 0 }}>{tx("These run the copy of the server inside this app: it updates with the app and needs no download.")}</p>
                <Snippet title={tx("Claude Code")} text={install.bundled.claude_code} testid="aa-agent-bundled" />
                <Snippet title={tx("Codex (~/.codex/config.toml)")} text={install.bundled.codex} testid="aa-agent-bundled-codex" />
                <Snippet title={tx("Cursor, Claude Desktop and other MCP clients (JSON config)")} text={json(install.bundled.json_config)} testid="aa-agent-bundled-json" />
                <details data-testid="aa-agent-npm">
                  <summary className="ot-help">{tx("Or use the open-source version from npm (without this app's premium tools)")}</summary>
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 8 }}>
                    <Snippet title={tx("Claude Code, open-source version from npm")} text={install.claude_code} testid="aa-agent-claude-code" />
                    <Snippet title={tx("Codex, open-source version from npm")} text={install.codex} />
                    <Snippet title={tx("JSON config, open-source version from npm")} text={json(install.json_config)} />
                  </div>
                </details>
              </>) : (<>
                <Snippet title={tx("Claude Code")} text={install.claude_code} testid="aa-agent-claude-code" />
                <Snippet title={tx("Codex (~/.codex/config.toml)")} text={install.codex} />
                <Snippet title={tx("Cursor, Claude Desktop and other MCP clients (JSON config)")} text={json(install.json_config)} />
              </>)}
              <p className="ot-help" style={{ margin: 0 }}>{tx("--scope user adds the server for every folder, not only the one you run the command in.")}</p>
              <p className="ot-help" style={{ margin: 0 }}><Tx k={"Claude Desktop can also install the published <0>opentakeoff-mcp bundle</0> (the open-source version)."} c={[<a href={install.claude_desktop_bundle} onClick={(e) => { e.preventDefault(); openExternal(install.claude_desktop_bundle); }} />]} /></p>
            </>)}
            <Notice tone={msg.tone || "info"} onClose={() => setMsg({})}>{msg.text}</Notice>
          </div>
        </details>
      </div>
    </Section>
  );
}

function OtherSoftware() {
  const a = useAccount();
  return (
    <Section id="aa-other" title={tx("Use Kentucky AI from other software")} sub={tx("Optional. OpenTakeoff itself never needs a key.")}>
      <p className="ot-help" style={{ margin: 0 }}><Tx k={"For your own scripts or other tools, make an API key on Kentucky AI under <0>API keys</0>. Calls with it are billed to your company, like the app's."} c={[<a href="/marketplace?next=/ka/api-keys/" onClick={(e) => { e.preventDefault(); openPortal("/ka/api-keys/"); }} />]} /></p>
    </Section>
  );
}

function Privacy() {
  const [usage, change] = useDesktopUsage();
  // product analytics of the signed-in account (Kentucky AI build only): "always" (the account's terms) or "ask" (EU/EEA, UK,
  // Switzerland: the switch is the consent, so only where the switch is); null when there are none (lib/desktopUsage.js)
  const capture = useAnalyticsCapture();
  const note = capture === "always" ? ANALYTICS_ALWAYS : capture === "ask" && usage.available ? ANALYTICS_ASK : "";
  if (!usage.available && !note) return null;   // nothing to send here
  return (
    <Section id="aa-privacy" title={tx("What OpenTakeoff sends")} sub={tx("Your plans and projects stay on this computer.")}>
      <UsageSetting usage={usage} change={change} />
      {note && <p className="ot-help" style={{ margin: "10px 0 0" }} data-testid="analytics-terms">{note}</p>}
    </Section>
  );
}

export default function AccountAiTab({ isAdmin, teams }) {
  const a = useAccount();
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 20 }} data-testid="account-ai">
      {/* everything runs through the signed-in account; a server that can't sign in has no Kentucky AI features */}
      {!a.loaded ? null : a.available ? <AccountCard isAdmin={isAdmin} teams={teams} />
        : <Section id="aa-account" title={tx("Kentucky AI account")} sub={tx("This copy can't sign in to Kentucky AI, so paid features and AI are off here. Everything else works.")} />}
      <AiModel isAdmin={isAdmin} />
      <OwnAgent />
      <OtherSoftware />
      <Privacy />
    </div>
  );
}
