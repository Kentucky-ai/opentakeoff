// What the app lends a module the Kentucky AI platform serves (lib/platformModules.js loads it): the app's own copies of React,
// ReactDOM and the router (a module never bundles its own, so its components and hooks run inside the app's tree), and the app modules
// a part of the app may use, each under the path it has in frontend/src. A module asks for what it needs by those names; nothing here
// knows what any module does with them.
import * as React from "react";
import * as JSXRuntime from "react/jsx-runtime";
import * as ReactDOM from "react-dom";
import * as Router from "react-router";
import * as apiModule from "../api.js";
import * as i18nModule from "../i18n/index.js";
import * as i18nLoad from "../i18n/load.js";
import * as appActivity from "./appActivity.js";
import * as billing from "./billing.js";
import * as track from "./track.js";
import * as pendingFiles from "./pendingFiles.js";
import * as logo from "./logo.js";
import * as companyName from "./companyName.js";
import * as guideActive from "./guideActive.js";
import * as account from "./account.js";
import * as tradeCatalog from "./tradeCatalog.js";
import * as TradePicker from "../components/TradePicker.jsx";
import * as LanguagePicker from "../components/LanguagePicker.jsx";
import * as setupStore from "../pages/Setup/setupStore.js";
import * as displayFormat from "./displayFormat.js";
import * as indexWalk from "./indexWalk.js";
import * as practiceSet from "./practiceSet.js";
import * as priceDropOffer from "./priceDropOffer.js";
import * as setupModel from "./setupModel.js";
import * as stacks from "./stacks.js";
import * as tradeWords from "./tradeWords.js";
import { forgetPlatformModule, loadPlatformModule } from "./platformModules.js";

// Packages a module may load when it needs them (never at start): the app's own copies, in the app's own chunks.
const LOADERS = Object.freeze({
  "pdfjs-dist": () => import("pdfjs-dist"),
  "pdfjs-dist/build/pdf.worker.min.mjs?url": () => import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
});

/** The host contract's version: a module refuses to start on a host older than it needs. 2: also lends lib/account.js,
 *  lib/tradeCatalog.js and the trade and language pickers (Foreman's per-person progress and its trade and language steps). 3: also lends
 *  lib/displayFormat.js, lib/indexWalk.js, lib/practiceSet.js, lib/priceDropOffer.js, lib/setupModel.js, lib/stacks.js and lib/tradeWords.js
 *  (Foreman's free-page count, practice set, price-drop offer and reading-started steps). */
export const HOST_VERSION = 3;

let host = null;
/** The host object handed to a module: { version, modules: { "react", "react/jsx-runtime", "react-dom", "react-router", "api.js", ... },
 *  load(package) }. */
export function moduleHost() {
  if (!host) host = Object.freeze({
    version: HOST_VERSION,
    modules: Object.freeze({
      "react": React, "react/jsx-runtime": JSXRuntime, "react-dom": ReactDOM, "react-router": Router,
      "api.js": apiModule, "i18n/index.js": i18nModule, "i18n/load.js": i18nLoad,
      "lib/appActivity.js": appActivity, "lib/billing.js": billing, "lib/track.js": track, "lib/pendingFiles.js": pendingFiles,
      "lib/logo.js": logo, "lib/companyName.js": companyName, "lib/guideActive.js": guideActive, "pages/Setup/setupStore.js": setupStore,
      "lib/account.js": account, "lib/tradeCatalog.js": tradeCatalog, "components/TradePicker.jsx": TradePicker,
      "components/LanguagePicker.jsx": LanguagePicker,
      "lib/displayFormat.js": displayFormat, "lib/indexWalk.js": indexWalk, "lib/practiceSet.js": practiceSet,
      "lib/priceDropOffer.js": priceDropOffer, "lib/setupModel.js": setupModel, "lib/stacks.js": stacks, "lib/tradeWords.js": tradeWords,
    }),
    load: (key) => (LOADERS[key] ? LOADERS[key]() : Promise.reject(new Error(`no package ${key}`))),
  });
  return host;
}

/** A platform module's React component: `component(host)` on the module, once it is loaded. { status: "off" | "loading" | "ready" |
 *  "none", Component }. Asks again when the Kentucky AI account changes (sign-in, sign-out, another person). */
export function usePlatformComponent(name, enabled) {
  const [got, setGot] = React.useState({ status: enabled ? "loading" : "off", Component: null });
  const [round, setRound] = React.useState(0);
  React.useEffect(() => {
    let last = null;
    const onAccount = (e) => {
      try {
        const a = e?.detail || {};
        if (a.loaded === false) return;
        const key = `${a.state || ""}:${a.profile?.user_id || ""}`;
        if (last !== null && key !== last) { forgetPlatformModule(name); setRound((n) => n + 1); }
        last = key;
      } catch { /* never */ }
    };
    window.addEventListener("otp:account", onAccount);
    return () => window.removeEventListener("otp:account", onAccount);
  }, [name]);
  React.useEffect(() => {
    if (!enabled) { setGot({ status: "off", Component: null }); return undefined; }
    let live = true;
    setGot((g) => (g.status === "ready" ? g : { status: "loading", Component: null }));
    loadPlatformModule(name).then((r) => {
      if (!live) return;
      let Component = null;
      try { Component = r.ok && typeof r.module.component === "function" ? r.module.component(moduleHost()) : null; } catch { Component = null; }
      setGot(Component ? { status: "ready", Component } : { status: "none", Component: null });
    });
    return () => { live = false; };
  }, [name, enabled, round]);
  // the render that turns it on comes before the effect above: it is loading already, never "off" (a caller would decide too early)
  if (!enabled) return got.status === "off" ? got : { status: "off", Component: null };
  return got.status === "off" ? { status: "loading", Component: null } : got;
}
