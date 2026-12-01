// Shared by worker w3's e2e translations: give the seeded ui-setup project a Flooring work package for a run.
// Flooring tools (finish schedules by trade, flooring conditions, one-click rooms) need the project to bid Flooring
// (owner rule 2026-10-31); ui-setup.mjs creates its project with General only.
import assert from 'node:assert/strict';

const FLOORS = { id: 'floors', label: 'Flooring', trade: 'flooring', suite_id: 'flooring' };

/** Adds the Flooring package (active) if missing; returns an async restore() that puts the previous packages back. */
export async function withFlooring(request, base, pid) {
  const caps = async () => { const r = await request.get(`${base}/api/projects/${pid}/capabilities`); assert(r.ok(), await r.text()); return r.json(); };
  const put = async (work_packages, active_work_package_id) => {
    const { version } = await caps();
    const r = await request.put(`${base}/api/projects/${pid}/work-packages`, { data: { base_version: version, work_packages, active_work_package_id } });
    return r;
  };
  const before = await caps();
  const keep = before.work_packages.map(({ id, label, trade, suite_id }) => ({ id, label, trade, suite_id }));
  if (before.work_packages.some((p) => p.trade === 'flooring')) return async () => {};
  const r = await put([...keep, FLOORS], FLOORS.id); assert(r.ok(), await r.text());
  return async () => { const back = await put(keep, before.active_work_package_id); if (!back.ok()) console.warn('Flooring package left on the project:', await back.text()); };
}
