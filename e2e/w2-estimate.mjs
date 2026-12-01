// w2 helper: an Estimate with lines opens on the workbench; alternates, add-ons, templates ("Apply template…"),
// pricing controls (currency, units, markup order) and the other bid settings live in its Bid settings drawer
// (the workbench's "More project actions" menu → Bid settings). An empty Estimate shows Apply template… inline.
export async function openBidSettings(page) {
  const drawer = page.getByRole("dialog", { name: "Bid settings" });
  if (await drawer.isVisible().catch(() => false)) return drawer;
  const menu = page.locator(".es").getByRole("button", { name: "More project actions" });
  await menu.waitFor();
  await menu.click();
  await page.getByRole("menuitem", { name: /^Bid settings/ }).click();
  await drawer.waitFor();
  return drawer;
}
