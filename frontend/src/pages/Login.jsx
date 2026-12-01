// Sign-in. On a hosted tenant: email + password for a seat the company admin created, with
// the Terms of Service clickwrap: the server answers 412 until the seat has accepted the
// current Terms version. A first sign-in in this browser shows the checkbox up front (and requires it), so nobody meets
// it only after a refused try; a browser that signed in before shows it only on a 412. It is never shown without being
// required (UX audit #76). "Welcome back" is said only to a browser that signed in before. As the hard gate (no onClose) it is the full
// page — redesign v2 (R4): the canvas's graphite bar over a graphite drafting table with its grid, and the form a pearl
// sheet laid on it with a title block along its foot (not a split marketing hero); with onClose it is a dialog over the app. The roster branch (pick a name + team password) serves a server
// running without seats.
import { useState } from "react";
import { OpenTakeoffMark, OpenTakeoffWordmark, BrandLockup } from "../brand/marks.jsx";
import { DraftingGrid, TitleBlock } from "../components/set/index.js";
import { Icon } from "../brand/icons.jsx";
import { useAuth } from "../auth.jsx";
import { useProduct } from "../product.jsx";
import Notice from "../components/Notice.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const initials = (s) => String(s || "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";

// Map the server's answers to words a customer can act on. 401 is one generic refusal by
// design (no seat enumeration), so the copy never says which half was wrong.
function friendly(e) {
  if (e.status === 401) return tx("That email and password don't match. Check for typos — passwords are case-sensitive.");
  if (e.status === 412) return tx("Please read and accept the Terms of Service to continue.");
  if (e.status === 429) return tx("Too many sign-in attempts. Wait a minute, then try again.");
  if (!e.status || e.status >= 500) return tx("We couldn't reach OpenTakeoff. Check your connection and try again.");
  return e.message || tx("Sign-in failed.");
}

// This browser has signed in before (set after a successful sign-in): only then does the page say "Welcome back", and
// only a first sign-in here shows the Terms up front. Per browser, and the page works without storage.
const SEEN_KEY = "otp:signed-in-before";
const seenBefore = () => { try { return localStorage.getItem(SEEN_KEY) === "1"; } catch { return false; } };
const rememberSignIn = () => { try { localStorage.setItem(SEEN_KEY, "1"); } catch { /* storage blocked */ } };

export default function Login({ onClose }) {
  const { roster, gated, login, user } = useAuth();
  const prod = useProduct();
  const byEmail = prod.login === "email";
  const [returning] = useState(seenBefore);
  // A first sign-in in this browser shows (and requires) the Terms before the first try instead of after a refusal;
  // a seat that signed in here before only sees them when the server says the current version is not accepted (412).
  const [needTerms, setNeedTerms] = useState(() => byEmail && !onClose && !seenBefore());
  const [agree, setAgree] = useState(false);
  const [name, setName] = useState(user?.name || "");
  const [password, setPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [caps, setCaps] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [badField, setBadField] = useState("");

  async function submit(e) {
    e.preventDefault();
    if (!name.trim()) { setErr(byEmail ? tx("Enter your work email.") : tx("Choose your name.")); setBadField("name"); return; }
    if (byEmail && !password) { setErr(tx("Enter your password.")); setBadField("password"); return; }
    if (needTerms && !agree) { setErr(tx("Please accept the Terms of Service to continue.")); setBadField("terms"); return; }
    setBusy(true); setErr(""); setBadField("");
    try {
      await login(name.trim(), password, byEmail && agree);
      rememberSignIn();
      onClose?.();
    } catch (e2) {
      if (e2.status === 412) {
        // Not a failure: the seat simply has not accepted the current Terms. The checkbox appears with its reason.
        setNeedTerms(true); setBadField(""); setErr(""); setBusy(false);
        requestAnimationFrame(() => document.getElementById("ot-login-terms")?.focus());
        return;
      }
      if (e2.status === 401) setBadField("password");
      setErr(friendly(e2));
      setBusy(false);
    }
  }
  const onPwKey = (e) => setCaps(!!e.getModifierState?.("CapsLock"));

  const company = prod.tenant;
  // Only for a seat the server says has not accepted the current Terms (412): a checkbox shown to everyone but required
  // of nobody read as decorative (UX audit #76).
  const showTerms = byEmail && needTerms;

  const localForm = (
    <form className="ot-auth-form" onSubmit={submit} noValidate>
      <div className="ot-auth-mobile-brand" style={{ marginBottom: 6 }}><BrandLockup size={30} /></div>
      {onClose && <BrandLockup size={28} />}
      <div>
        {company && (
          <div className="ot-auth-company" style={{ marginBottom: 16 }}>
            <span className="ot-monogram" aria-hidden="true">{initials(company)}</span>
            <span style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{company}</span>
          </div>
        )}
        <h1>{onClose ? tx("Switch account") : tx("Sign in")}</h1>
        <p className="ot-auth-for">
          {returning ? tx("Welcome back.") + " " : ""}{company ? <><Tx k={"Sign in to your company's <0/> workspace."} c={[prod.name]} /></> : <><Tx k={"Sign in to your <0/> workspace."} c={[prod.name]} /></>}
        </p>
      </div>

      {byEmail ? (<>
        <div className="ot-field">
          <label className="ot-label" htmlFor="ot-login-email">{tx("Work email")}</label>
          <input id="ot-login-email" className="ot-input" type="email" autoComplete="username" inputMode="email" placeholder="you@company.com"
            value={name} onChange={(e) => setName(e.target.value)} autoFocus aria-invalid={badField === "name"} />
        </div>
        <div className="ot-field">
          <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 12 }}>
            <label className="ot-label" htmlFor="ot-login-pw">{tx("Password")}</label>
          </div>
          <div className="ot-input-wrap">
            <input id="ot-login-pw" className="ot-input" type={showPw ? "text" : "password"} autoComplete="current-password"
              value={password} onChange={(e) => setPassword(e.target.value)} onKeyUp={onPwKey} onKeyDown={onPwKey}
              aria-invalid={badField === "password"} aria-describedby="ot-login-pw-help" />
            <button type="button" className="ot-icon-btn ot-input-end" onClick={() => setShowPw((v) => !v)}
              aria-label={showPw ? tx("Hide password") : tx("Show password")} aria-pressed={showPw} title={showPw ? tx("Hide password") : tx("Show password")}>
              <Icon name={showPw ? "eyeOff" : "eye"} size={17} />
            </button>
          </div>
          <p className="ot-help" id="ot-login-pw-help">
            {caps ? <span style={{ color: "var(--c-warning)", fontWeight: 500 }}>{tx("Caps Lock is on.")}</span>
              : <>{tx("Forgot your password? Ask your company admin to reset it.")}</>}
          </p>
        </div>
        {showTerms && (
          <div className="ot-field" role="group" aria-labelledby="ot-login-terms-why">
            <p className="ot-help" id="ot-login-terms-why" style={{ margin: 0 }}>{tx("Before your first sign-in, please accept the current Terms of Service.")}</p>
            <label className="ot-check" style={badField === "terms" ? { color: "var(--ink)" } : undefined}>
              <input id="ot-login-terms" type="checkbox" checked={agree} required aria-required="true"
                onChange={(e) => { setAgree(e.target.checked); if (e.target.checked && badField === "terms") { setBadField(""); setErr(""); } }}
                aria-invalid={badField === "terms"} />
              <span><Tx k={"I have read and agree to the <0>Terms of Service</0> on behalf of my company."} c={[<a className="ot-link" href={prod.terms_url || "/terms"} target="_blank" rel="noreferrer" />]} /></span>
            </label>
          </div>
        )}
      </>) : (<>
        <div className="ot-field">
          <label className="ot-label" htmlFor="ot-login-name">{tx("Your name")}</label>
          <select id="ot-login-name" className="ot-input" value={name} onChange={(e) => setName(e.target.value)} autoFocus>
            <option value="">{tx("Select…")}</option>
            {roster.map((u) => (
              <option key={u.name} value={u.name}>{u.name}{u.role === "precon_manager" ? " — admin" : ""}</option>
            ))}
          </select>
        </div>
        {gated && (
          <div className="ot-field">
            <label className="ot-label" htmlFor="ot-login-team-pw">{tx("Team password")}</label>
            <input id="ot-login-team-pw" className="ot-input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>
        )}
      </>)}

      <Notice tone="danger" onClose={() => { setErr(""); setBadField(""); }}>{err}</Notice>

      <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
        <button type="submit" className="ot-btn ot-btn-primary ot-btn-lg" disabled={busy} style={{ flex: 1 }}>
          {busy ? tx("Signing in…") : <>{tx("Sign in")}{" "}<Icon name="arrowRight" size={16} /></>}
        </button>
        {onClose && <button type="button" className="ot-btn ot-btn-lg" onClick={onClose}>{tx("Cancel")}</button>}
      </div>

      {!onClose && (
        <p className="ot-help" style={{ textAlign: "center", display: "flex", alignItems: "center", justifyContent: "center", gap: 6 }}>
          <Icon name="shield" size={14} />{" "}{tx("Seats are created by your company admin.")}
        </p>
      )}
    </form>
  );

  const form = localForm;

  if (onClose) {
    return (
      <div className="ot-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }} style={{ zIndex: 200 }}>
        <div className="ot-dialog" role="dialog" aria-modal="true" aria-label={tx("Sign in")} style={{ width: "min(440px, 100%)", padding: 28 }}>{form}</div>
      </div>
    );
  }

  return (
    <div className="ot-auth pf-auth">
      <header className="pf-auth-bar">
        <OpenTakeoffMark size={24} style={{ "--mark": "#62d4dc" }} />
        <OpenTakeoffWordmark size={19} color="#eef0ee" />
        <span className="pf-auth-bar-sub">{company || `${prod.name} workspace`}</span>
      </header>
      <DraftingGrid as="main" className="pf-auth-field">
        <div className="pf-auth-sheet">
          {form}
          <TitleBlock as="div" density="compact" label={tx("Sheet")} cells={[
            { label: tx("Sheet"), value: "G-000", mono: true },
            { label: tx("Title"), value: "Sign in" },
            { label: tx("Workspace"), value: company || prod.name },
          ]} />
        </div>
        <p className="pf-auth-lede"><Tx k={"<0>Takeoff, estimate and propose in one workspace.</0>Measure the real drawings for every trade you bid, price from your own library, and send a proposal your GC can read."} c={[<b />]} /></p>
      </DraftingGrid>
      <footer className="pf-auth-foot"><span>© {new Date().getFullYear()} Kentucky AI</span><a href={prod.terms_url || "/terms"} target="_blank" rel="noreferrer">{tx("Terms of Service")}</a></footer>
    </div>
  );
}
