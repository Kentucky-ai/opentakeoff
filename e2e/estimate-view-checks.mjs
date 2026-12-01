// Extends the owned assisted-wall browser fixture; only a disposable local tenant.
import assert from "node:assert/strict";

export async function checkEstimateView({ page, call, project, base }) {
  await call("put", "/api/library/costbook/items/browserboard", { name: "Fictional browser board", unit: "sheet", unit_cost: 10 });
  await call("put", "/api/library/costbook/items/browserfloor", { name: "Fictional floor item", unit: "ea", unit_cost: 5 });
  const record = await call("get", `/api/projects/${project.id}`);
  await call("put", `/api/projects/${project.id}/work-packages`, { base_version: record.work_package_version || 0,
    work_packages: [...record.work_packages, { id: "floors", label: "Floor finishes", trade: "flooring", suite_id: "flooring" }],
    active_work_package_id: "walls" });
  const ann = await call("get", `/api/projects/${project.id}/canvas/annotations`);
  ann.conditions[0].buildup[0].cost_item_ref = "browserboard";
  ann.conditions.push({ id: "floor", finish_tag: "A-1", trade: "flooring", measure_kind: "count", work_package_id: "floors",
    buildup: [{ key: "floor-item", item: "Fictional floor item", role: "finish", basis: "count", unit: "ea", coverage: 1,
      cost_item_ref: "browserfloor", cost_category: "material" }] });
  ann.shapes.push({ id: "floor-count", condition_id: "floor", sheet_id: "A101.pdf", measure_role: "count",
    verts_norm: [[.2, .6]], computed: { count: 1 } });
  await call("put", `/api/projects/${project.id}/canvas/annotations`, { ...ann, base_rev: ann.rev });
  await call("post", `/api/projects/${project.id}/canvas/commit`);
  const priced = await call("post", `/api/projects/${project.id}/priced-estimate`);
  assert.equal(priced.lines.find(l => l.work_package_id === "walls").extended, 200);
  assert.equal(priced.lines.find(l => l.work_package_id === "floors").extended, 5);
  await page.goto(`${base}/projects/${project.id}#estimate`);
  await page.getByLabel("Estimate work package", { exact: true }).waitFor();
  await page.getByLabel("Estimate work package", { exact: true }).selectOption("walls");
  await page.getByLabel("Estimate category", { exact: true }).selectOption("material");
  const card = page.getByRole("heading", { name: "Categories & cost codes", exact: true }).locator("xpath=ancestor::section[1]");
  assert.match(await card.innerText(), /1 of 2 lines/);
  assert.match(await card.innerText(), /direct cost \$200\.00/);
  await card.getByText("Quantity and cost path", { exact: true }).click();
  assert.match(await card.innerText(), /order: 20 sheet/);
  await page.getByLabel("Estimate work package", { exact: true }).selectOption("floors");
  assert.match(await card.innerText(), /direct cost \$5\.00/);
  await call("put", "/api/library/costbook/items/browserboard", { name: "Fictional browser board", unit: "sf", unit_cost: 10 });
  await page.getByRole("button", { name: "Refresh pricing", exact: true }).click();
  await page.getByLabel("Estimate work package", { exact: true }).selectOption("walls");
  await card.getByText(/Company cost is per sf; this order is in sheet/).waitFor();
  assert.match(await card.innerText(), /1 unpriced/);
  const after = await call("get", `/api/projects/${project.id}/model`);
  assert.equal(after.scope_items.find(s => s.work_package_id === "walls").measure.wall_sf, 139);
  console.log("Real mixed same-tag package/category filters, quantity path and company unit-mismatch UI passed; accepted measurements preserved.");
  if (process.env.OTP_E2E_PACKAGE_COSTS === "1") {
    await call("put", "/api/library/costbook/items/browserboard", { name: "Fictional browser board", unit: "sheet", unit_cost: 10 });
    const original = await call("get", `/api/projects/${project.id}/model`);
    for (const [ownership, label, unpriced] of [["owner_furnished", "Owner supplies", 0], ["by_others", "By others", 0], ["unresolved", "Resolve responsibility", 1]]) {
      const packages = await call("get", `/api/projects/${project.id}/capabilities`);
      packages.work_packages.find(p => p.id === "walls").scope_ownership = ownership;
      await call("put", `/api/projects/${project.id}/work-packages`, { base_version: packages.version,
        work_packages: packages.work_packages, active_work_package_id: "walls" });
      await page.getByRole("button", { name: "Refresh pricing", exact: true }).click();
      await card.getByRole("cell", { name: label, exact: true }).waitFor();
      assert.match(await card.innerText(), new RegExp(`${unpriced} unpriced`));
      assert.match(await card.innerText(), /direct cost \$0\.00/);
      const policyPrice = await call("post", `/api/projects/${project.id}/priced-estimate`);
      assert.equal(policyPrice.lines.find(l => l.work_package_id === "walls").extended, null);
      assert.equal(policyPrice.lines.find(l => l.work_package_id === "floors").extended, 5);
      assert.deepEqual(await call("get", `/api/projects/${project.id}/model`), original);
    }
    console.log("Actual owner-furnished/by-others/unresolved estimate labels, exclusion counters and unchanged same-tag Floor/Dry quantities passed.");
  }
}
