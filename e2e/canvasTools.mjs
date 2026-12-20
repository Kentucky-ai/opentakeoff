// Arm a canvas tool the way a person does (2026-11-20). The rail keeps Select, Area, Rectangle, Linear, Count and Cut;
// Surface area moved into More tools > Measure, labelled "Wall area" there (shortcut S), and the two cutouts are a choice under Cut (D / ⇧D).
// Scripts that clicked rail('Surface Area') or rail('Rectangle cutout') stopped testing what users click.
export async function armTool(page, name) {
  const rail = (label) => page.locator('[data-tool-rail]').getByRole('button', { name: label, exact: true });
  if (name === 'Surface Area') {
    await page.getByRole('button', { name: 'More tools' }).first().click();
    await page.locator('#cv-tool-tray').getByRole('button', { name: /^Vertical surface/ }).first().click();
    return;
  }
  if (name === 'Rectangle cutout' || name === 'Polygon cutout') {
    await rail('Cut').click();
    await page.getByRole('radio', { name: new RegExp(`^${name}`) }).click();
    return;
  }
  if (await rail(name).count()) { await rail(name).click(); return; }
  // anything else is in More tools, under the tray's short label (frontend/src/components/ToolPalette.jsx SHORT)
  const TRAY = { 'Pick a drawn run': 'Take a drawn run', 'One-click area': 'Fill a room', 'Import from schedule': 'Import a schedule', 'Propose rooms': 'Rooms from schedule',
    'Zone check': 'Totals in an area', 'Symbol sweep': 'Count all like this', 'Run ends': 'Run between 2 ends' };
  const tile = TRAY[name] || name;
  await page.getByRole('button', { name: 'More tools' }).first().click();
  await page.locator('#cv-tool-tray').getByRole('button', { name: tile, exact: true }).first().click();
}

// Calibrate from a known length lives in the Scale chip's menu (⇧K); it used to be a rail button titled "Calibrate — …".
export async function armCalibrate(page) {
  await page.keyboard.press('Escape');
  await page.locator('[data-tour="canvas-scale"]').getByRole('button').first().click();
  await page.getByRole('menuitem', { name: /^Calibrate from a known length/ }).first().click();
}
// The canvas header's "More" menu (setup, view prefs, Revisions, exports).
export async function headerMenuItem(page, name) {
  await page.locator('button[title^="More — setup"]').first().click();
  // names carry their shortcut ("Find in drawings (Ctrl+F)"); match the start, escaping the label's own ( ) … characters
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  await page.locator('[data-tool-menu]').getByRole('menuitem', { name: new RegExp(`^${escaped}`) }).first().click();
}

// The Quantities panel (TakeoffsPanel: per-condition Materials, Plays, Labels, Takeoffs) opens from the header More
// menu's View section ("Quantities", a checkable item); it used to be a "Quantities" button on the canvas.
export async function openQuantities(page) {
  const panel = page.locator('[data-quantities-panel]').first();
  await page.locator('[data-tool-rail]').first().waitFor();
  // the item is a toggle and the panel's open state is restored after load: toggle, look, toggle again if it closed
  for (let attempt = 0; attempt < 3; attempt++) {
    if (await panel.isVisible().catch(() => false)) return;
    await page.locator('button[title^="More — setup"]').first().click();
    await page.locator('[data-tool-menu]').getByRole('menuitemcheckbox', { name: /^Quantities/ }).first().click();
    await page.keyboard.press('Escape');
    await panel.waitFor({ timeout: 1500 }).catch(() => {});
  }
}
