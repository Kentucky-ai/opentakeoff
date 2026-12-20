// pieces_cli.mjs against a mocked global fetch: no network, no real token.
import test from "node:test";
import assert from "node:assert/strict";

const seen = [];
globalThis.fetch = async (input, init = {}) => {
  const url = typeof input === "string" ? input : input.url || String(input);
  const headers = new Headers(init.headers || (input && input.headers) || {});
  seen.push({ url, auth: headers.get("authorization"), method: init.method || "GET" });
  const json = (body, status = 200, extra = {}) =>
    new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...extra } });
  if (url.includes("/query")) return json({ QueryResponse: { Item: [{ Id: "1", Name: "Fake stud", PurchaseCost: 3.1 }] } });
  if (url.includes("root/search")) return json({ value: [{ id: "01A", name: "Prices.xlsx", webUrl: "https://x.example/p" }] });
  if (url.endsWith("/content")) return new Response(null, { status: 302, headers: { location: "https://contoso-my.sharepoint.com/signed/abc" } });
  if (url.startsWith("https://contoso-my.sharepoint.com/")) return new Response(Buffer.from("PK-fake-xlsx"), { status: 200 });
  return json({}, 404);
};
const { run } = await import("../../scripts/pieces_cli.mjs");

test("the TLS guard holds after both pieces load and run", async () => {
  await run({ action: "qb_query", token: "T", realm_id: "123456", query: "select * from Item" });
  await run({ action: "excel_list_workbooks", token: "T" });
  assert.equal(process.env.NODE_TLS_REJECT_UNAUTHORIZED, undefined);
  process.env.NODE_TLS_REJECT_UNAUTHORIZED = "0";
  assert.equal(process.env.NODE_TLS_REJECT_UNAUTHORIZED, undefined);
});

test("qb_query goes to the production query endpoint with the bearer token and minorversion 75", async () => {
  seen.length = 0;
  const data = await run({ action: "qb_query", token: "TOKEN1", realm_id: "123456", query: "select * from Item maxresults 5" });
  assert.equal(data.QueryResponse.Item[0].Name, "Fake stud");
  const u = new URL(seen[0].url);
  assert.equal(u.origin + u.pathname, "https://quickbooks.api.intuit.com/v3/company/123456/query");
  assert.equal(u.searchParams.get("minorversion"), "75");
  assert.equal(u.searchParams.get("query"), "select * from Item maxresults 5");
  assert.equal(seen[0].auth, "Bearer TOKEN1");
});

test("sandbox switches only to the Intuit sandbox host", async () => {
  seen.length = 0;
  await run({ action: "qb_query", token: "T", realm_id: "123456", query: "select * from Bill", sandbox: true });
  assert.equal(new URL(seen[0].url).host, "sandbox-quickbooks.api.intuit.com");
});

test("excel_list_workbooks searches the signed-in drive on Graph", async () => {
  seen.length = 0;
  const data = await run({ action: "excel_list_workbooks", token: "TOKEN2" });
  assert.deepEqual(data, [{ id: "01A", name: "Prices.xlsx", webUrl: "https://x.example/p" }]);
  assert.equal(seen[0].url, "https://graph.microsoft.com/v1.0/me/drive/root/search(q='.xlsx')?$top=200");
  assert.equal(seen[0].auth, "Bearer TOKEN2");
});

test("excel_download follows Graph's redirect without sending the token onward", async () => {
  seen.length = 0;
  const data = await run({ action: "excel_download", token: "TOKEN3", workbook_id: "01A" });
  assert.equal(Buffer.from(data.data_b64, "base64").toString(), "PK-fake-xlsx");
  assert.equal(seen[0].url, "https://graph.microsoft.com/v1.0/me/drive/items/01A/content");
  assert.equal(seen[1].url, "https://contoso-my.sharepoint.com/signed/abc");
  assert.equal(seen[1].auth, null);
});

test("anything off the allowlist is refused and never sent", async () => {
  seen.length = 0;
  await assert.rejects(run({ action: "custom_api_call", token: "T" }), /action not allowed/);
  await assert.rejects(run({ action: "qb_query", token: "T", realm_id: "123456", query: "delete from Item" }), /only select/);
  await assert.rejects(run({ action: "qb_query", token: "T", realm_id: "../x", query: "select * from Item" }), /realm_id/);
  await assert.rejects(run({ action: "excel_download", token: "T", workbook_id: "../../evil" }), /workbook_id/);
  await assert.rejects(run({ action: "excel_list_workbooks", token: "T", drive: "https://evil.example/x" }), /invalid drive/);
  await assert.rejects(globalThis.fetch("https://evil.example/steal", {}), /blocked host/);
  assert.equal(seen.length, 0);
});
