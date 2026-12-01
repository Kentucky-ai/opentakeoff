// The workspace's own company name for the app chrome (the sidebar chip) — the company setting
// (backend settings.py `company_name`, edited on a project's Bid tab under "Company"), never a
// string in the code: a demo or a second company's workspace shows its own name. Read once per
// page load; the Bid tab's save pushes the new value here so the chip follows without a reload.
// Pure store + one React hook; `null` until the setting answers, "" when it is unset or unreadable
// (login on and nobody signed in) — the chip then says what the app is, not whose it is.
import { useSyncExternalStore } from "react";
import { api } from "../api.js";

let value = null, logo = "", asked = false;
const subs = new Set();
const emit = () => subs.forEach((fn) => fn());
export const cleanCompanyName = (v) => String(v ?? "").replace(/\s+/g, " ").trim().slice(0, 80);

export function companyNameChanged(name) {
  asked = true;
  value = cleanCompanyName(name);
  emit();
}
// The company logo (settings `company_logo`, a small image data URL) rides the same read.
export function companyLogoChanged(dataUrl) {
  logo = typeof dataUrl === "string" && dataUrl.startsWith("data:image/") ? dataUrl : "";
  emit();
}
function load() {
  asked = true;
  api.getSettings().then((s) => { logo = typeof s?.company_logo === "string" && s.company_logo.startsWith("data:image/") ? s.company_logo : ""; companyNameChanged(s?.company_name); })
    .catch(() => companyNameChanged(""));
}
function subscribe(fn) {
  subs.add(fn);
  if (!asked) load();
  return () => subs.delete(fn);
}
export function useCompanyName() {
  return useSyncExternalStore(subscribe, () => value, () => null);
}
export function useCompanyLogo() {
  return useSyncExternalStore(subscribe, () => logo, () => "");
}
