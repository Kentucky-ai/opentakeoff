// w2 helper: the Library's Assemblies section ("Start from a recipe") replaced the old
// "Assembly starter" select + "Clone into company assemblies" button. A person picks the recipe from the
// list (other trades' recipes are one "Show other trades" click away), reviews the draft and saves it.
export async function saveStarterAssembly(page, base, starterId) {
  const starters = await (await page.context().request.get(base + "/api/library/assembly-starters")).json();
  const recipe = (starters.starters || []).find((s) => s.id === starterId);
  if (!recipe) throw Error(`No assembly recipe ${starterId}`);
  await page.goto(base + "/library?tab=assembly");
  const nav = page.getByRole("navigation", { name: "Assemblies" });
  await nav.waitFor();
  const item = nav.getByRole("button", { name: new RegExp(`^${recipe.name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}.*recipe$`) });
  if (!(await item.count())) {
    const others = nav.getByRole("button", { name: /^Show other trades/ });
    if (await others.count()) await others.click();
  }
  await item.first().click();
  await page.getByText(`Draft from the recipe “${recipe.name}”`, { exact: false }).waitFor();
  const created = page.waitForResponse((r) => r.request().method() === "POST" && new URL(r.url()).pathname === "/api/library/templates/assembly");
  await page.getByRole("button", { name: "Save assembly", exact: true }).click();
  const response = await created;
  if (!response.ok()) throw Error(`Saving the ${starterId} recipe failed: ${await response.text()}`);
  return { template: await response.json(), recipe };
}
