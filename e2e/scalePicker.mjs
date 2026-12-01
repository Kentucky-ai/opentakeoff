// Set a sheet's scale the way a person does (2026-11-20): open the Scale chip in the canvas header and pick from its
// "Standard scale" list. The chip used to be a <select> itself; the e2e scripts called selectOption on it and stopped
// testing what users click once it became a menu.
export async function pickStandardScale(page, label) {
  await page.keyboard.press('Escape');
  await page.locator('[data-tour="canvas-scale"]').getByRole('button').first().click();
  await page.getByLabel('Standard scale').selectOption({ label });
  await page.keyboard.press('Escape');
}
