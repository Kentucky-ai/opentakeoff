// The end of a plan-set reading is announced (UX audit #47: completion was silent): a toast with "Open the plans" and
// a bell entry (lib/localNotices.js), once per project and pass, only when this tab SAW the pass running (a project
// opened after it finished is not announced again). Also keeps the samples the ETA is computed from.
import { useEffect, useRef, useState } from "react";
import { toast } from "./toast.js";
import { pushLocalNotice } from "./localNotices.js";
import { etaSeconds, planIndexStatus, steadyEta } from "./planIndexStatus.js";
import { tx } from "../i18n/index.js";

const announced = new Map();   // projectId -> the pass already announced (every mount shares it)
const watching = new Map();    // projectId -> true while a pass is seen running in this tab

// The announcement for a finished pass, or null. Pure (node-tested).
// Said in the app's language (live test 2026-12-15: "Drawings read" stayed English with the app in Spanish).
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
export function completionNotice(status, { projectName = "", wasBusy = false } = {}) {
  if (!wasBusy || !status || status.busy) return null;
  const name = projectName ? cap(projectName) : "";
  if (status.warning) return { tone: "warn", text: name ? tx("{{name}}: drawings read, but some pages could not be read. Re-read them from the Docs tab.", { name })
    : tx("Drawings read, but some pages could not be read. Re-read them from the Docs tab.") };
  if (status.noSchedules) return { tone: "info", text: name ? tx("{{name}}: drawings read · no schedules found.", { name }) : tx("Drawings read · no schedules found.") };
  if (status.ready) return { tone: "positive", text: name ? tx("{{name}}: drawings ready · {{message}}", { name, message: status.message }) : tx("Drawings ready · {{message}}", { message: status.message }) };
  return null;
}

// quietToast: the end still goes to the bell, but no toast — the person is already looking at the sheets (Documents)
export function usePlanIndexProgress(projectId, index, { projectName = "", announce = true, openHref = "", onOpen = null, quietToast = false } = {}) {
  const samples = useRef([]);
  const shown = useRef(null);   // the time left last shown ({ sec, at }): it only counts down (steadyEta)
  const [eta, setEta] = useState(null);
  // the Plan Indexer's time spent reading (shown instead of a guessed time left) and its bar's high-water mark, so an
  // inner stage restarting its count never moves the bar backwards
  const since = useRef(null);
  const peak = useRef(0);
  const [, tick] = useState(0);
  const raw = planIndexStatus(index);
  const status = raw?.indexer && Number.isFinite(raw.overall) ? { ...raw, overall: Math.max(raw.overall, peak.current) } : raw;
  if (raw?.indexer && Number.isFinite(raw.overall)) peak.current = status.overall;
  if (raw?.busy && since.current == null) since.current = Number(index?.started_at) > 0 ? Math.min(Date.now(), index.started_at * 1000) : Date.now();
  if (!raw?.busy) { since.current = null; peak.current = 0; }
  const elapsed = since.current != null ? (Date.now() - since.current) / 1000 : null;
  const busy = !!status?.busy;
  const overall = status?.overall;
  const finishing = !!status?.finishing;
  useEffect(() => {
    if (!projectId || !status) return;
    if (busy) {
      watching.set(projectId, true);
      if (Number.isFinite(overall)) {
        const last = samples.current[samples.current.length - 1];
        // the server went back a stage (a pass restarted): the rate starts over, but the time already shown stands, so a
        // restart never makes the time left jump up (live 2026-10-31: "about a minute" became "about 16 minutes")
        if (last && overall < last.overall) samples.current = [];
        samples.current = [...samples.current.slice(-40), { at: Date.now(), overall }];
        // a stage finishing what it read has no honest time left to show
        const next = finishing ? null : steadyEta(shown.current, etaSeconds(samples.current));
        if (next) shown.current = next;
        setEta(next ? next.sec : null);
      }
      return;
    }
    samples.current = [];
    shown.current = null;
    setEta(null);
    const wasBusy = watching.get(projectId);
    watching.delete(projectId);
    if (!announce || !wasBusy) return;
    const pass = `${index?.pages_total || 0}:${index?.graph?.tables ?? ""}:${(index?.files || []).map((f) => f.sha256).join(",")}`;
    if (announced.get(projectId) === pass) return;
    announced.set(projectId, pass);
    const note = completionNotice(status, { projectName, wasBusy });
    if (!note) return;
    if (!quietToast) toast(note.text, { tone: note.tone, key: `plan-index:${projectId}`, ms: 9000,
      action: onOpen || openHref ? { label: tx("Open the plans"), onClick: () => (onOpen ? onOpen() : window.location.assign(openHref)) } : null });
    pushLocalNotice({ key: `plan-index:${projectId}:${pass}`, title: note.text, href: openHref || `/projects/${projectId}` });
  }, [projectId, busy, overall, finishing, index?.state]);  // eslint-disable-line react-hooks/exhaustive-deps
  // While progress stands still the time left still counts down, and goes away when it runs out (never frozen).
  useEffect(() => {
    if (!busy) return undefined;
    const t = setInterval(() => {
      if (!shown.current) return;
      const next = steadyEta(shown.current, null);
      shown.current = next || { sec: 0, at: Date.now() };
      setEta(next ? next.sec : null);
    }, 10000);
    return () => clearInterval(t);
  }, [busy]);
  // the elapsed time ticks each second while the Plan Indexer reads
  const indexer = !!status?.indexer;
  useEffect(() => {
    if (!busy || !indexer) return undefined;
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [busy, indexer]);
  return { status, eta, elapsed };
}
