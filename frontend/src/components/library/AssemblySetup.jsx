// Library → "Build your assemblies" (backend/library_setup.py). Tick the assemblies the company prices (its trades first),
// then Kentucky AI builds each from the company's OWN items: prices always from the list, quantities from the recipe's
// rules and the company's defaults (an AI quantity only where no rule converts the unit, marked a draft). The parts the
// AI picked are shown to confirm; a confirmed part is remembered for every later build. The AI here is free on the
// person's Kentucky AI account (owner 2026-12-10: no card, nothing to switch on); signed out, the one button signs in.
import { useEffect, useMemo, useState } from "react";
import { api } from "../../api.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { toast } from "../../lib/toast.js";
import Notice from "../Notice.jsx";
import { paidFeatureOf } from "../PaidFeatureLocked.jsx";
import { startSignIn } from "../../lib/account.js";
import { TableSkeleton } from "./parts.jsx";
import { tx, appLocale } from "../../i18n/index.js";

const MAX_BUILD = 40;
const rid = (a) => a.recipe || a.name;               // an assembly from an old estimate has a name, not a recipe
const num = (n) => Number(n || 0).toLocaleString(appLocale());
const qty = (n) => (n == null ? "" : Number(n).toLocaleString(appLocale(), { maximumFractionDigits: 4 }));
const SOURCE = () => ({ history: tx("From your old bids"), remembered: tx("Confirmed before"), rule: tx("Matched by rule"), rules: tx("Matched by name"), ai: tx("AI picked") });
// a part is settled ("high") when the engine's checks passed; older answers without that field count AI picks, draft
// quantities and empty parts as ones to look at
const confidence = (c) => c.confidence || (!c.item_id || c.source === "ai" || c.qty_source === "ai_draft" ? "check" : "high");
const checkReason = (c, unit) => c.check_reason
  || (c.expected && c.expected.min != null ? tx("Expected {{min}}–{{max}} {{u}} per {{unit}}", { min: qty(c.expected.min), max: qty(c.expected.max), u: c.expected.unit || c.unit || "", unit }) : "")
  || (!c.item_id ? tx("No item on your list fits this part") : c.qty_source === "ai_draft" ? tx("The quantity is the AI's estimate") : c.source === "ai" ? tx("The AI picked this item") : "");

export default function AssemblySetup({ book, currency = "USD", onClose, onSaved, onGo }) {
  const money = (v) => formatMoney(v, currency);
  const [setup, setSetup] = useState(null);
  const [err, setErr] = useState("");
  const [ticked, setTicked] = useState(() => new Set());
  const [fromEst, setFromEst] = useState(() => new Set());   // names of the old estimates' assemblies to build (all, at first)
  const [showAll, setShowAll] = useState(false);
  const [stage, setStage] = useState("tick");          // tick | building | check | saving | saved
  const [answers, setAnswers] = useState({});        // param key -> the company's answer (how it builds), asked once
  const [signedOut, setSignedOut] = useState(false);   // the build needs the (free) Kentucky AI sign-in
  const [waiting, setWaiting] = useState(false);       // asked to build while signed out: it starts once signed in
  const [result, setResult] = useState(null);         // the build answer
  const [picks, setPicks] = useState({});              // `${recipe}|${part}` -> item id the person chose (null: no item)
  const [extras, setExtras] = useState({});            // `${recipe}|${item}` -> true when a suggested extra is added
  const [saved, setSaved] = useState(null);
  const [started, setStarted] = useState(0);
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    let live = true;
    api.librarySetup().then((s) => { if (live) { setSetup(s); setTicked(new Set(s.picked || [])); setFromEst(new Set((s.from_estimates || []).map((e) => e.name))); setSignedOut(s?.ai?.signed_in === false); } })
      .catch((e) => { if (live) setErr(e.message || tx("The setup could not load.")); });
    return () => { live = false; };
  }, []);
  // back from signing in (the browser hands focus back): look again, keeping what is ticked
  useEffect(() => {
    if (!signedOut) return undefined;
    const again = () => api.librarySetup().then((s) => { if (s?.ai?.signed_in) setSignedOut(false); }).catch(() => {});
    window.addEventListener("focus", again);
    const t = setInterval(again, 3000);
    return () => { window.removeEventListener("focus", again); clearInterval(t); };
  }, [signedOut]);
  useEffect(() => {
    if (stage !== "building") return undefined;
    const t = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 500);
    return () => clearInterval(t);
  }, [stage, started]);

  const mine = useMemo(() => new Set((setup?.trades || []).map((t) => String(t).toLowerCase())), [setup]);
  const groups = useMemo(() => {
    const by = new Map();
    for (const a of setup?.assemblies || []) {
      const key = a.trade || "general";
      if (!by.has(key)) by.set(key, { trade: key, label: a.trade_label || key, items: [], mine: mine.has(String(key).toLowerCase()) });
      by.get(key).items.push(a);
    }
    return [...by.values()].sort((x, y) => (y.mine - x.mine) || x.label.localeCompare(y.label));
  }, [setup, mine]);
  const shown = mine.size && !showAll ? groups.filter((g) => g.mine || g.items.some((a) => ticked.has(a.id))) : groups;
  const items = useMemo(() => [...(book?.items || [])].sort((a, b) => String(a.name).localeCompare(String(b.name))), [book]);
  const itemById = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);

  const flip = (id) => setTicked((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const flipEst = (name) => setFromEst((s) => { const n = new Set(s); n.has(name) ? n.delete(name) : n.add(name); return n; });
  const [own, setOwn] = useState([]);                  // assemblies the person named ("Rough opening 3-0 x 6-0", per EA)
  const [ownName, setOwnName] = useState("");
  const [ownPer, setOwnPer] = useState("count");
  const estimates = [...(setup?.from_estimates || []), ...own];
  const addOwn = (e) => {
    e.preventDefault();
    const name = ownName.trim();
    if (!name || estimates.some((x) => x.name.toLowerCase() === name.toLowerCase())) return;
    setOwn((o) => [...o, { name, measure: ownPer, per: { area: "SF", linear: "LF", count: "EA", volume: "CY" }[ownPer], parts: [] }]);
    setFromEst((s) => new Set([...s, name])); setOwnName("");
  };
  const n = ticked.size + fromEst.size;
  // "How you build": every setting the ticked assemblies use (stud spacing, layers, heights, thickness...), asked once
  // across all of them and kept as the company's defaults. These are what settle the quantity rates: no recipe or model
  // can know a company's habit, only the company can.
  const asks = useMemo(() => {
    const by = new Map();
    for (const a of setup?.assemblies || []) {
      if (!ticked.has(a.id)) continue;
      for (const p of a.params || []) {
        const cur = by.get(p.key) || { ...p, uses: [] };
        cur.uses.push(a.name); by.set(p.key, cur);
      }
    }
    return [...by.values()].sort((x, y) => y.uses.length - x.uses.length || String(x.label).localeCompare(String(y.label)));
  }, [setup, ticked]);
  const answer = (p) => (p.key in answers ? answers[p.key] : p.value ?? p.default ?? "");
  useEffect(() => { if (waiting && !signedOut && n) build(); }, [waiting, signedOut]); // eslint-disable-line react-hooks/exhaustive-deps

  async function build() {
    if (!n) return;
    if (signedOut) { setWaiting(true); startSignIn("signin").catch(() => {}); return; }
    setWaiting(false);
    setErr(""); setStage("building"); setStarted(Date.now()); setElapsed(0);
    try {
      const changed = Object.fromEntries(asks.filter((p) => p.key in answers && answers[p.key] !== "" && Number.isFinite(Number(answers[p.key])))
        .map((p) => [p.key, Number(answers[p.key])]));
      await api.librarySetupPut({ assemblies: [...ticked], ...(Object.keys(changed).length ? { defaults: { ...(setup?.defaults || {}), ...changed } } : {}) });
      const specs = [...estimates.filter((e) => fromEst.has(e.name)).map((e) => ({ name: e.name, measure: e.measure })),
        ...[...ticked].map((recipe) => ({ recipe }))];
      const r = await api.librarySetupBuild(specs.slice(0, MAX_BUILD));
      setResult(r); setPicks({}); setExtras({}); setStage("check");
    } catch (e) {
      const lock = paidFeatureOf(e);
      if (lock && lock.signed_in === false) setSignedOut(true); else setErr(lock?.message ||e.message || tx("The build stopped. Try again."));
      setStage("tick");
    }
  }

  const built = (result?.assemblies || []).filter((a) => !a.error);
  // "We use two layers", "add a coat hook", "1 tube per 12 ft": the person finishes an assembly in their own words; the
  // AI turns it into edits on the company's own items and what they said is priced as theirs
  const replace = (old, next) => setResult((r) => ({ ...r, assemblies: (r?.assemblies || []).map((x) => (x === old ? { ...next, recipe: old.recipe } : x)) }));
  const failed = (result?.assemblies || []).filter((a) => a.error);
  const recipeName = (id) => groups.flatMap((g) => g.items).find((a) => a.id === id)?.name || id;
  const partItem = (a, c) => { const k = `${rid(a)}|${c.key}`; return k in picks ? picks[k] : c.item_id || null; };
  const toCheck = built.reduce((t, a) => t + (a.components || []).filter((c) => c.source === "ai" && !(`${rid(a)}|${c.key}` in picks)).length, 0);

  async function save() {
    setStage("saving"); setErr("");
    try {
      // every AI-picked part kept as it is, and every part the person changed, is confirmed and remembered
      const choices = built.filter((a) => a.recipe).flatMap((a) => (a.components || []).filter((c) => c.source === "ai" || `${rid(a)}|${c.key}` in picks)
        .map((c) => ({ recipe: a.recipe, part: c.key, item_id: partItem(a, c) })));
      if (choices.length) await api.librarySetupParts(choices);
      // saved exactly as shown: every part with its item (the person's pick or the build's) and quantity, what the chat
      // changed included, and the extras ticked
      const r = await api.librarySetupSave(built.map((a) => ({
        recipe: a.recipe, name: a.name, params: a.params, measure: a.measure,
        components: [
          // a part the AI added beyond the assembly's usual makeup, still flagged, is left out unless the person kept it
          ...(a.components || []).filter((c) => partItem(a, c) && Number(c.qty_per) > 0
            && !(c.role === "extra" && confidence(c) === "check" && !(`${rid(a)}|${c.key}` in picks)))
            .map((c) => ({ key: c.key, wants: c.wants || "", item_id: partItem(a, c), qty_per: Number(c.qty_per) })),
          ...(a.suggestions || []).filter((s) => extras[`${rid(a)}|${s.item_id}`]).map((s) => ({ key: "", wants: "", item_id: s.item_id, qty_per: Number(s.qty_per) })),
        ],
      })));
      setSaved(r); setStage("saved");
      toast.success(tx("Saved {{n}} assemblies", { n: num((r.saved || []).length) }));
      await onSaved?.();
    } catch (e) { setErr(e.message || tx("Not saved. Try again.")); setStage("check"); }
  }

  if (err && !setup) return <div className="ldrop"><Notice tone="danger" onClose={onClose}>{err}</Notice></div>;
  if (!setup) return <div className="ldrop"><TableSkeleton rows={6} label={tx("Loading your assemblies")} /></div>;

  return (
    <section className="ldrop lm-asm" aria-label={tx("Build your assemblies")} data-testid="assembly-setup" data-stage={stage}>
      {stage === "tick" || stage === "building" ? <>
        <div className="ldrop-bar" role="group" aria-label={tx("Build")}>
          <div>
            <span className="lm-eyebrow">{tx("Assemblies")}</span>
            <h3>{tx("Tick the assemblies you price")}</h3>
            <p className="lib-muted-13">{tx("Each one is built from your own items: prices from your list, quantities from the recipe and your defaults. You confirm the parts once.")}</p>
            {signedOut && <p className="lib-muted-13 lm-asm-signin">{tx("Building is free on your Kentucky AI account. Sign in once and it starts.")}</p>}
          </div>
          <div className="ldrop-actions">
            <button type="button" className="ot-btn" onClick={onClose} disabled={stage === "building"}>{tx("Cancel")}</button>
            <button type="button" className="ot-btn ot-btn-primary" data-testid="asm-build" disabled={!n || stage === "building"} onClick={build}>
              {stage === "building" ? tx("Building… {{s}} s", { s: elapsed }) : signedOut ? tx("Sign in and build {{n}}", { n: num(Math.min(n, MAX_BUILD)) }) : tx("Build {{n}}", { n: num(Math.min(n, MAX_BUILD)) })}</button>
          </div>
        </div>
        {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
        {n > MAX_BUILD && <Notice tone="warn">{tx("{{max}} are built at a time; build again for the rest.", { max: MAX_BUILD })}</Notice>}
        {stage === "building" && <div className="lm-asm-progress" role="status"><span className="ot-progress"><span style={{ width: `${Math.min(95, 8 + elapsed * 6)}%` }} /></span>
          <span>{tx("Building {{n}} assemblies from your {{items}} items, 8 at a time…", { n: num(Math.min(n, MAX_BUILD)), items: num(items.length) })}</span></div>}
        {asks.length > 0 && <fieldset className="lm-asm-how" disabled={stage === "building"} data-testid="asm-how">
          <legend>{tx("How you build")}<span className="lib-list-n">{tx("{{n}} answers set the quantities of {{m}} assemblies", { n: num(asks.length), m: num(n) })}</span></legend>
          <div className="lm-asm-how-grid">{asks.map((p) => (
            <label key={p.key} title={p.uses.join(", ")}><span>{p.label}</span>
              <span className="lm-asm-how-in"><input className="ot-input ot-input-sm" inputMode="decimal" value={answer(p)}
                onChange={(e) => setAnswers((x) => ({ ...x, [p.key]: e.target.value }))} />{p.unit && <small>{p.unit}</small>}</span>
              <small className="lib-sub">{tx("Used by {{n}}", { n: num(p.uses.length) })}</small></label>))}</div>
        </fieldset>}
        <p className="lib-muted-13">{mine.size ? tx("Your trades come first.") : tx("Pick your trades in setup step 1 to see only theirs.")}{" "}
          {mine.size > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setShowAll((v) => !v)}>{showAll ? tx("Only my trades") : tx("Show every trade")}</button>}</p>
        <form className="lm-asm-own" onSubmit={addOwn} aria-label={tx("Add your own assembly")}>
          <input className="ot-input ot-input-sm" value={ownName} maxLength={120} disabled={stage === "building"} onChange={(e) => setOwnName(e.target.value)}
            placeholder={tx("Add your own: \"Rough opening 3-0 x 6-0, double 2x10 header\"")} aria-label={tx("Name of your assembly")} />
          <select className="ot-input ot-input-sm" value={ownPer} disabled={stage === "building"} onChange={(e) => setOwnPer(e.target.value)} aria-label={tx("Priced per")}>
            <option value="count">{tx("per EA")}</option><option value="linear">{tx("per LF")}</option>
            <option value="area">{tx("per SF")}</option><option value="volume">{tx("per CY")}</option></select>
          <button type="submit" className="ot-btn ot-btn-sm" disabled={stage === "building" || !ownName.trim()}>{tx("Add")}</button>
        </form>
        {estimates.length > 0 && <fieldset className="lm-asm-group" disabled={stage === "building"} data-testid="asm-from-estimates">
          <legend>{tx("From your old estimates and your own")}<span className="lib-list-n">{num(fromEst.size)}/{num(estimates.length)}</span></legend>
          <div className="lm-asm-picks">{estimates.map((e) => (
            <button key={e.name} type="button" className="lm-tp" aria-pressed={fromEst.has(e.name)} onClick={() => flipEst(e.name)} title={e.parts.join(", ")}>
              <i aria-hidden="true" /><span><b>{e.name}</b><small>{tx("per {{unit}}", { unit: e.per })}{e.parts.length ? " · " : ""}{e.parts.slice(0, 3).join(", ")}{e.parts.length > 3 ? "…" : ""}</small></span></button>))}</div>
        </fieldset>}
        <div className="lm-asm-groups">{shown.map((g) => (
          <fieldset key={g.trade} className="lm-asm-group" disabled={stage === "building"}>
            <legend>{g.label}<span className="lib-list-n">{num(g.items.filter((a) => ticked.has(a.id)).length)}/{num(g.items.length)}</span></legend>
            <div className="lm-asm-picks">{g.items.map((a) => (
              <button key={a.id} type="button" className="lm-tp" aria-pressed={ticked.has(a.id)} onClick={() => flip(a.id)} title={(a.parts || []).join(", ")}>
                <i aria-hidden="true" /><span><b>{a.name}</b><small>{tx("per {{unit}}", { unit: a.per })} · {(a.parts || []).slice(0, 3).join(", ")}{(a.parts || []).length > 3 ? "…" : ""}</small></span></button>))}</div>
          </fieldset>))}</div>
      </> : null}

      {(stage === "check" || stage === "saving" || stage === "saved") && result && <>
        <div className="ldrop-bar" role="group" aria-label={tx("Save")}>
          <div>
            <h3 data-testid="asm-headline">{tx("{{n}} assemblies built from your items in {{s}} s", { n: num(built.length), s: Math.round(result.seconds || 0) })}</h3>
            <p className="lib-muted-13">{stage === "saved" ? tx("Saved. Each one is a condition too, ready for takeoff.")
              : toCheck ? tx("{{n}} part{{v1}} the AI picked: keep or change each, then save. Kept parts are remembered.", { n: num(toCheck), v1: toCheck === 1 ? "" : "s" })
              : !built.length && failed.length ? tx("None could be built this time: try again in a moment. Your items are unchanged.")
              : tx("Every part is confirmed. Save to add them to your Library.")}</p>
          </div>
          <div className="ldrop-actions">
            {stage === "saved" ? <>
              <button type="button" className="ot-btn" onClick={() => onGo?.("conditions")}>{tx("View conditions")}</button>
              <button type="button" className="ot-btn ot-btn-primary" onClick={() => onGo?.("assembly")}>{tx("View assemblies")}</button></>
            : <>
              <button type="button" className="ot-btn" disabled={stage === "saving"} onClick={() => { setStage("tick"); setResult(null); }}>{tx("Back")}</button>
              <button type="button" className="ot-btn ot-btn-primary" data-testid="asm-save" disabled={stage === "saving" || !built.length} onClick={save}>{stage === "saving" ? tx("Saving…") : tx("Save {{n}} assemblies", { n: num(built.length) })}</button></>}
          </div>
        </div>
        {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
        {saved && (saved.errors || []).length > 0 && <Notice tone="warn"><ul className="ldrop-lines">{saved.errors.map((e, i) => <li key={i}>{e.message || String(e)}</li>)}</ul></Notice>}
        {failed.length > 0 && <Notice tone="warn">{tx("Not built: {{names}}", { names: failed.map((a) => a.spec?.name || recipeName(a.spec?.recipe) || "?").join(", ") })}</Notice>}
        {built.map((a) => <Built key={a.recipe || a.name} a={a} money={money} items={items} itemById={itemById} readOnly={stage !== "check"}
          onChanged={(next) => { replace(a, next); setPicks((p) => Object.fromEntries(Object.entries(p).filter(([k]) => !k.startsWith(`${rid(a)}|`)))); }}
          pick={(c) => partItem(a, c)} onPick={(c, id) => setPicks((p) => ({ ...p, [`${rid(a)}|${c.key}`]: id }))}
          extra={(s) => !!extras[`${rid(a)}|${s.item_id}`]} onExtra={(s, on) => setExtras((x) => ({ ...x, [`${rid(a)}|${s.item_id}`]: on }))} />)}
      </>}
    </section>
  );
}

function Built({ a, money, items, itemById, readOnly, pick, onPick, extra, onExtra, onChanged }) {
  const unit = String(a.unit || a.measure_unit || "").toUpperCase();
  const src = SOURCE();
  const [open, setOpen] = useState(false);
  const [say, setSay] = useState("");
  const [talk, setTalk] = useState([]);              // [{role, content}] this assembly's chat
  const [busy, setBusy] = useState(false);
  async function send(e) {
    e.preventDefault();
    const message = say.trim();
    if (!message || busy) return;
    setBusy(true);
    try {
      const r = await api.librarySetupChat(a, message, talk.slice(-10));
      setTalk((t) => [...t, { role: "user", content: message }, { role: "assistant", content: r.reply || "" }]);
      setSay("");
      if (r.assembly) onChanged?.(r.assembly);
    } catch (err) {
      setTalk((t) => [...t, { role: "user", content: message }, { role: "assistant", content: paidFeatureOf(err)?.message || err.message || tx("Not changed. Try again.") }]);
    } finally { setBusy(false); }
  }
  const comps = a.components || [];
  // a part the person changed has had their look; the rest are split by the engine's checks
  const settled = (c) => (pick(c) !== (c.item_id || null) && !!pick(c)) || confidence(c) === "high";
  const toCheck = comps.filter((c) => !settled(c));
  const rows = [...toCheck, ...(open || !toCheck.length ? comps.filter(settled) : [])];
  const hidden = comps.length - rows.length;
  const cost = (a.components || []).reduce((t, c) => {
    const id = pick(c); const it = id ? itemById.get(id) : null;
    const price = it ? Number(it.unit_cost ?? 0) : null;
    return price == null || c.qty_per == null ? t : t + price * Number(c.qty_per);
  }, 0) + (a.suggestions || []).filter(extra).reduce((t, s) => t + Number(s.unit_cost || 0) * Number(s.qty_per || 0), 0);
  return (
    <article className="lm-asm-card" data-testid="asm-card">
      <header><div><b>{a.name}</b><small>{tx("per {{unit}}", { unit })} · {toCheck.length
          ? <span className="lm-asm-tocheck">{tx("{{n}} to check", { n: toCheck.length })}</span>
          : <span className="lm-asm-ok">{tx("Every part checks out")}</span>}</small></div>
        <span className="lm-asm-cost">{money(cost)}<small> / {unit}</small></span></header>
      <div className="set-table-wrap" style={{ "--set-table-min": "720px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Part")}</th><th>{tx("Your item")}</th><th data-num="">{tx("Per {{unit}}", { unit })}</th><th data-num="">{tx("Cost")}</th><th>{tx("From")}</th></tr></thead>
          <tbody>{rows.map((c) => {
            const id = pick(c); const it = id ? itemById.get(id) : null;
            const changed = id !== (c.item_id || null);
            return (
              <tr key={c.key} data-check={settled(c) ? undefined : ""}>
                <td data-wrap=""><b>{c.role === "extra" ? tx("Also needed") : (c.wants || c.key)}</b>{c.rule && <span className="lib-sub">{c.rule}</span>}</td>
                <td data-wrap="">{readOnly ? (it ? it.name : c.item || <span className="lib-needs">{tx("No item")}</span>)
                  : <select className="ot-input ot-input-sm lm-asm-item" value={id || ""} aria-label={tx("Item for {{part}}", { part: c.role === "extra" ? tx("Also needed") : (c.wants || c.key) })} onChange={(e) => onPick(c, e.target.value || null)}>
                    <option value="">{tx("No item for this part")}</option>
                    {items.map((i) => <option key={i.id} value={i.id}>{i.name}{i.unit ? ` (${i.unit})` : ""}</option>)}
                  </select>}{!settled(c) && checkReason(c, unit) && <span className="lm-asm-why">{checkReason(c, unit)}</span>}</td>
                <td data-num="">{qty(c.qty_per)} {c.unit || ""}{c.qty_source === "ai_draft" && <span className="ot-badge is-warning no-dot lm-draft">{tx("draft")}</span>}</td>
                <td data-num="">{it && c.qty_per != null ? money(Number(it.unit_cost || 0) * Number(c.qty_per)) : c.cost_per != null && !changed ? money(c.cost_per) : ""}</td>
                <td>{changed ? <span className="lm-src" data-src="person">{tx("Your pick")}</span> : <span className="lm-src" data-src={c.source}>{src[c.source] || c.source}</span>}</td>
              </tr>);
          })}</tbody>
        </table>
      </div>
      {hidden > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost lm-asm-more" onClick={() => setOpen(true)}>{tx("Show {{n}} settled parts", { n: hidden })}</button>}
      {open && toCheck.length > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost lm-asm-more" onClick={() => setOpen(false)}>{tx("Hide settled parts")}</button>}
      {!readOnly && <form className="lm-asm-chat" onSubmit={send} aria-label={tx("Change {{name}} in your words", { name: a.name })}>
        {talk.length > 0 && <ul className="lm-asm-talk">{talk.map((m, i) => <li key={i} data-role={m.role}>{m.content}</li>)}</ul>}
        <div className="lm-asm-say">
          <input className="ot-input ot-input-sm" value={say} disabled={busy} onChange={(e) => setSay(e.target.value)} maxLength={2000}
            placeholder={tx("Say how you build it: \"studs 16 in apart\", \"two layers of board\", \"take out the primer\"")} aria-label={tx("How you build {{name}}", { name: a.name })} />
          <button type="submit" className="ot-btn ot-btn-sm" disabled={busy || !say.trim()}>{busy ? tx("Changing…") : tx("Change")}</button>
        </div>
      </form>}
      {(a.missing || []).length > 0 && <p className="lib-muted-13">{tx("Not on your list: {{what}}. Add the item and build again, or price it in the estimate.", { what: a.missing.join(", ") })}</p>}
      {(a.suggestions || []).length > 0 && <div className="lm-asm-extra"><span className="lm-eyebrow">{tx("The AI would also add")}</span>
        {a.suggestions.map((s) => (
          <label key={s.item_id} className="ciw-check-line"><input type="checkbox" disabled={readOnly} checked={extra(s)} onChange={(e) => onExtra(s, e.target.checked)} />
            <span><b>{s.item}</b> · {qty(s.qty_per)} {s.unit} {tx("per {{unit}}", { unit })}{s.why ? ` · ${s.why}` : ""}</span></label>))}</div>}
    </article>
  );
}
