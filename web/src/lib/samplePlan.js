// The bundled demo plan — a real, publicly released VA floor finish plan
// (St. Cloud VA Medical Center, sheets AF101 + AF600). One fetch path, shared by
// the empty canvas's "Load sample plan" and the guided first takeoff, so both
// hand the ingest exactly the same File.

export const SAMPLE_PLAN_NAME = "sample-finish-plan.pdf";

export function samplePlanUrl() {
  const base = import.meta.env?.BASE_URL || "/";
  return `${base}demo/${SAMPLE_PLAN_NAME}`;
}

export async function fetchSamplePlan() {
  const res = await fetch(samplePlanUrl());
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const blob = await res.blob();
  return new File([blob], SAMPLE_PLAN_NAME, { type: "application/pdf" });
}

// Full public bid sets (complete plansets, 27–55 sheets, 9–38 MB). Too big for
// the site host's per-file cap, so they live on a CORS-open static site with
// its own download page; the empty canvas lists them from its plansets.json.
export const PLANSETS_HOST = "https://opentakeoff-plansets.netlify.app/";

export async function listSamplePlansets() {
  const res = await fetch(`${PLANSETS_HOST}plansets.json`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()).plansets || [];
}

export async function fetchSamplePlanset(set) {
  const res = await fetch(new URL(set.file, PLANSETS_HOST));
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const blob = await res.blob();
  return new File([blob], set.file.split("/").pop(), { type: "application/pdf" });
}
