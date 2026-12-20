// ⌘K command palette — jump to anything a person names, keyboard-first: pages and stages, the open project's sheets,
// estimate lines and conditions, library items and conditions, projects and actions (lib/paletteSearch.js). Grouped
// (Actions, Projects, Account); ↑↓ move, ↵ runs, Esc closes.
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Icon } from "../brand/icons.jsx";
import { openFeedback } from "./FeedbackWidget.jsx";
import { setAppearance, getAppearance } from "../lib/workspaceAppearance.js";
import { getAssistantContext } from "../lib/assistantContext.js";
import { mergePaletteRows, paletteResults } from "../lib/paletteSearch.js";
import { platformShortcut } from "../lib/canvasFeedback.js";
import { marketplaceOpenNow } from "../lib/marketplace.js";
import { useHostedWorkspace } from "../lib/hostedWorkspace.js";
import { tx } from "../i18n/index.js";

/** The rows, each id once (the first wins): a row's id is its React key, and a repeated key leaves stale rows behind. */
export function uniqueById(rows) {
  const seen = new Set();
  return rows.filter((r) => (seen.has(r.id) ? false : (seen.add(r.id), true)));
}

export default function CommandPalette({ open, onClose, onOpenGuide }) {
  const nav = useNavigate();
  const loc = useLocation();
  const { isManager, signedIn, logout } = useAuth();
  const hosted = useHostedWorkspace();
  const [q, setQ] = useState("");
  const [projects, setProjects] = useState([]);
  const [found, setFound] = useState({});   // what the search reads: the library, and the open project's sheets, lines and scope
  const [sel, setSel] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const projectId = (/^\/projects\/([^/]+)/.exec(loc.pathname) || [])[1];
  const inProject = projectId && projectId !== "new" && projectId !== "start" ? decodeURIComponent(projectId) : "";

  useEffect(() => {
    if (!open) return;
    setQ(""); setSel(0);
    let live = true;
    // Everything a person names, read once per opening (each part on its own; one that fails leaves the others).
    const take = (k, pick) => (r) => { if (live) setFound((f) => ({ ...f, [k]: pick(r) })); };
    setFound({});
    api.listProjects().then((ps) => {
      if (!live) return;
      setProjects(ps || []);
      // outside a project, the most recently changed one stands in: its stages and sheets are found too (G3)
      const recent = inProject ? null : [...(ps || [])].sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")))[0];
      if (recent) {
        setFound((f) => ({ ...f, recent: { id: recent.id, name: recent.name } }));
        api.planIndex(recent.id, true).then(take("sheets", (r) => r?.sheets || [])).catch(() => {});
      }
    }).catch(() => {});
    api.costbook().then(take("items", (r) => r?.items || [])).catch(() => {});
    api.libraryConditions().then(take("conditions", (r) => r?.conditions || [])).catch(() => {});
    if (inProject) {
      api.planIndex(inProject, true).then(take("sheets", (r) => r?.sheets || [])).catch(() => {});
      api.pricedEstimate(inProject, false, { optional: true }).then(take("lines", (r) => r?.lines || [])).catch(() => {});
      // a project with nothing measured has no model yet: asking for it is a 404 the browser logs, so ask only when there is one
      api.getProject(inProject).then((p) => (p?.has_model ? api.getModel(inProject) : null)).then(take("scope", (r) => r?.scope_items || [])).catch(() => {});
    }
    const t = setTimeout(() => inputRef.current?.focus(), 0);
    return () => { live = false; clearTimeout(t); };
  }, [open, inProject]);

  const commands = useMemo(() => {
    const cmds = [
      { id: "new", group: tx("Actions"), icon: "plus", label: tx("New project"), hint: tx("A blank canvas: drop the plans"), run: () => nav("/projects/start") },
      { id: "projects", group: tx("Actions"), icon: "folder", label: tx("Projects"), hint: tx("All projects"), run: () => nav("/") },
      { id: "library", group: tx("Actions"), icon: "library", label: tx("Library"), hint: tx("Products, templates, bid sheets"), run: () => nav("/library") },
    ];
    // on a takeoff canvas: search every sheet's text (the canvas owns the dialog)
    if (/^\/projects\/[^/]+\/canvas/.test(loc.pathname)) {
      cmds.unshift({ id: "find", group: tx("Actions"), icon: "search", label: tx("Find in drawings"), hint: platformShortcut(tx("A tag, room or note on every sheet · ⌘F")), run: () => window.dispatchEvent(new Event("otp:plan-search-open")) });
      // Focus: the same action as the canvas's F and corner button (hide the chrome, zoom to the selection — OpenTakeoff #678)
      cmds.push({ id: "canvas-focus", group: tx("Actions"), icon: "focus", label: tx("Focus mode"), hint: tx("Hide the chrome and zoom to the selection · F"), run: () => window.dispatchEvent(new Event("otp:canvas-focus")) });
      cmds.push({ id: "canvas-keys", group: tx("Actions"), icon: "keyboard", label: tx("Keyboard shortcuts"), hint: tx("Over the drawing · ?"), run: () => window.dispatchEvent(new Event("otp:canvas-shortcuts")) });
      if (getAssistantContext()?.planView) cmds.unshift({ id: "assistant", group: tx("Actions"), icon: "robot", label: tx("Open the assistant"), hint: tx("Ask about the open plans"), run: () => window.dispatchEvent(new Event("spline:ask-open")) });
    }
    // Team overview: a hosted workspace's only (lib/hostedWorkspace.js); the desktop app has no Team
    if (isManager && hosted) cmds.push({ id: "team", group: tx("Actions"), icon: "team", label: tx("Team overview"), hint: tx("Every active project by estimator"), run: () => nav("/dashboard") });
    if (!q.trim()) for (const p of projects) {
      const owner = p.owner || (p.bid && p.bid.claimed_by) || "";
      cmds.push({ id: `p:${p.id}`, group: tx("Projects"), icon: "document", label: p.name, hint: [p.gc, owner].filter(Boolean).join(" · "), run: () => nav(`/projects/${p.id}`) });
    }
    cmds.push({ id: "my", group: tx("Account"), icon: "user", label: tx("My settings"), hint: tx("Password, theme, my waste default"), run: () => nav("/library#account") });
    if (isManager) cmds.push({ id: "company", group: tx("Account"), icon: "building", label: tx("Company settings"), hint: tx("Company details and logo"), run: () => nav("/library#company") });
    cmds.push({ id: "ai", group: tx("Account"), icon: "key", label: tx("AI & data"), hint: tx("What Kentucky AI reads, and backups"), run: () => nav("/library#ai") });
    cmds.push({ id: "account-ai", group: tx("Account"), icon: "sparkle", label: tx("Account & AI"), hint: tx("Your Kentucky AI account, the AI model and your own AI agent"), run: () => nav("/library#account-ai") });
    if (marketplaceOpenNow()) cmds.push({ id: "marketplace", group: tx("Account"), icon: "product", label: tx("Marketplace"), hint: tx("Kentucky AI extensions and models"), run: () => nav("/marketplace") });
    // every look the workspace has, by name
    const look = getAppearance();
    for (const [v, label, icon] of [["light", "Light", "sun"], ["graphite", "Dark", "moon"], ["hud", "Deep dark", "moon"]]) {
      if (v !== look) cmds.push({ id: `look:${v}`, group: tx("Account"), icon, label: tx("Switch to the {{label}} look", { label }), hint: "theme", run: () => setAppearance(v) });
    }
    cmds.push({ id: "guide", group: tx("Account"), icon: "help", label: tx("User guide & shortcuts"), hint: "?", href: "/guide", run: () => nav("/guide") });
    // its own id: two rows keyed "guide" made React keep stale copies, and "User guide & shortcuts" showed four times (retest G8)
    if (onOpenGuide) cmds.push({ id: "setup-guide", group: tx("Account"), icon: "sparkle", label: tx("Setup guide"), run: onOpenGuide });
    if (signedIn) cmds.push({ id: "feedback", group: tx("Account"), icon: "feedback", label: tx("Send feedback"), hint: tx("A bug, an idea or a question"), run: () => openFeedback() });
    if (signedIn) cmds.push({ id: "signout", group: tx("Account"), icon: "logout", label: tx("Sign out"), run: () => logout() });
    if (!q.trim()) return uniqueById(cmds);
    // a query searches everything a person names (lib/paletteSearch.js): pages and stages, sheets, estimate lines,
    // conditions, library items and projects — then the actions whose words match
    const here = inProject ? projects.find((p) => p.id === inProject) || { id: inProject, name: "this project" } : null;
    const hits = paletteResults(q, { ...found, project: here, projects, admin: isManager, hosted })
      .map((r) => ({ ...r, run: () => nav(r.href) }));
    return uniqueById(mergePaletteRows(hits, cmds, q));
  }, [projects, found, inProject, q, isManager, signedIn, nav, logout, onOpenGuide, loc.pathname, open]);

  useEffect(() => { if (sel >= commands.length) setSel(0); }, [commands.length, sel]);
  useEffect(() => {
    listRef.current?.querySelector(`[data-idx="${sel}"]`)?.scrollIntoView({ block: "nearest" });
  }, [sel]);

  if (!open) return null;

  function onKey(e) {
    if (e.key === "Escape") { e.preventDefault(); onClose(); return; }
    if (e.key === "ArrowDown" || (e.ctrlKey && e.key === "j")) { e.preventDefault(); setSel((s) => Math.min(s + 1, commands.length - 1)); return; }
    if (e.key === "ArrowUp" || (e.ctrlKey && e.key === "k")) { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); return; }
    if (e.key === "Enter") {
      e.preventDefault();
      const c = commands[sel];
      if (c) { onClose(); c.run(); }
    }
  }

  let lastGroup = null;
  return (
    <div className="ot-overlay" style={{ alignItems: "flex-start", paddingTop: "12vh", zIndex: 220 }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="ot-dialog" role="dialog" aria-modal="true" aria-label={tx("Command palette")} style={{ width: "min(600px, 100%)", overflow: "hidden", display: "flex", flexDirection: "column" }}>
        <div style={{ borderBottom: "1px solid var(--ink-faint)", padding: "4px 16px", display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ color: "var(--ink-muted)", display: "inline-flex" }}><Icon name="search" size={18} /></span>
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onKey}
            placeholder={inProject ? tx("Search sheets, lines, items, pages and projects…") : tx("Search pages, items, conditions and projects…")}
            aria-label={tx("Search everything")}
            role="combobox" aria-expanded="true" aria-controls="ot-palette-list"
            aria-activedescendant={commands[sel] ? `ot-cmd-${sel}` : undefined}
            style={{ flex: 1, minHeight: 50, border: "none", outline: "none", background: "transparent", font: "15px var(--f-body)", color: "var(--ink)" }}
          />
          <span className="ot-kbd">{tx("Esc")}</span>
        </div>

        <div ref={listRef} id="ot-palette-list" role="listbox" aria-label={tx("Results")} style={{ maxHeight: 380, overflowY: "auto", padding: 6 }}>
          {commands.length === 0 && (
            <div style={{ padding: "28px 16px", textAlign: "center", font: "13.5px var(--f-body)", color: "var(--ink-muted)" }}>{tx("No results for “")}{q}”.</div>
          )}
          {commands.map((c, i) => {
            const head = c.group !== lastGroup ? c.group : null;
            lastGroup = c.group;
            return (
              <div key={c.id}>
                {head && <div className="ot-menu-label" style={{ paddingTop: i ? 12 : 6 }}>{head}</div>}
                <button
                  type="button"
                  id={`ot-cmd-${i}`}
                  data-idx={i}
                  role="option"
                  aria-selected={i === sel}
                  tabIndex={-1}
                  className="ot-menu-item"
                  onClick={() => { onClose(); c.run(); }}
                  onMouseMove={() => sel !== i && setSel(i)}
                  style={{ background: i === sel ? "var(--paper-shadow)" : undefined, minHeight: 40 }}
                >
                  <Icon name={c.icon} size={17} />
                  <span style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", fontWeight: 500 }}>{c.label}</span>
                  {c.hint && <span className="ot-menu-hint" style={{ maxWidth: 240, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{c.hint}</span>}
                  {i === sel && <Icon name="arrowRight" size={15} />}
                </button>
              </div>
            );
          })}
        </div>

        <div style={{ borderTop: "1px solid var(--ink-faint)", padding: "9px 16px", display: "flex", gap: 16, font: "12px var(--f-body)", color: "var(--ink-muted)", background: "var(--paper-bright)" }}>
          <span><span className="ot-kbd">↑</span> <span className="ot-kbd">↓</span>{" "}{tx("to move")}</span>
          <span><span className="ot-kbd">↵</span>{" "}{tx("to open")}</span>
          <span style={{ marginLeft: "auto" }}><span className="ot-kbd">{platformShortcut("⌘K")}</span>{" "}{tx("anywhere")}</span>
        </div>
      </div>
    </div>
  );
}
