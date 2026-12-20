# Activepieces pieces for QuickBooks Online + Microsoft Excel 365 (research, 2026-12-10)

Experiment dir: /tmp/claude-0/s/541359486146/scratchpad/ap_experiment/ (run.cjs, run2.cjs, run3.cjs, list.cjs, l3.cjs).
Everything below marked (RAN) was executed here; (SRC) was read from raw.githubusercontent.com/activepieces/activepieces/main.
GitHub API (gh) was not enabled for the repo in this session; raw file reads worked.

## 1. Licenses

Verdict: MIT for everything we need. None of it is from the commercial `ee` areas. BUT the npm packages carry no license metadata, so the
license evidence is the repo root LICENSE, and we must ship the notice ourselves.

- Repo root LICENSE (SRC https://raw.githubusercontent.com/activepieces/activepieces/main/LICENSE): "Copyright (c) 2020-2024 Activepieces Inc."
  Commercial = ONLY "packages/ee/" and "packages/server/api/src/app/ee" (license in packages/ee/LICENSE: production use needs the
  Activepieces Subscription Terms / Enterprise license). "Content outside of the above ... is available under the MIT Expat license."
  Third-party components keep their own licenses.
- Piece sources live at packages/pieces/community/quickbooks and packages/pieces/community/microsoft-excel-365 (SRC, both exist; package.json
  names @activepieces/piece-quickbooks, @activepieces/piece-microsoft-excel-365). Framework: packages/pieces/framework, common:
  packages/pieces/common, plus packages/core/piece-types, packages/core/utils, packages/shared. None is under ee => MIT.
  There is no per-folder LICENSE in pieces/ (404 for pieces/community/quickbooks/LICENSE).
- npm (RAN `npm view`, `npm pack`): NO `license` field and NO LICENSE file in the tarballs of any of:
  - @activepieces/piece-quickbooks 0.3.7 (modified 2026-12-09), 599,876 B unpacked
  - @activepieces/piece-microsoft-excel-365 0.16.3 (modified 2026-12-04), 762,553 B unpacked
  - @activepieces/pieces-framework 0.32.0, @activepieces/pieces-common 0.12.5, @activepieces/shared 0.96.2 (all "type: commonjs")
  So `license-checker`-style tools will report UNKNOWN; record the repo-root MIT in our NOTICE and in a pinned-version note.
  Worth one email/issue to Activepieces asking for a `license: MIT` field (low risk, but get it in writing if legal cares).
- The piece npm packages are single-file esbuild bundles: `"dependencies": {}`, src/index.js (474 KB / 598 KB) + src/i18n/*.json. The
  framework, pieces-common and shared code are INLINED, so we do not install pieces-framework/common/shared at all. Bundled third-party
  (declared in the source package.json files, npm licenses RAN): zod 4.3.6 MIT, ai 6.0.0 Apache-2.0 (Vercel AI SDK, framework dep),
  semver 7.6.0 ISC, tslib 2.6.2 0BSD, dayjs 1.11.9 MIT, nanoid 3.3.8 MIT, expr-eval 2.0.2 MIT, ipaddr.js 2.3.0 MIT, deepmerge-ts 7.1.0
  BSD-3-Clause, socket.io-client 4.8.1 MIT, @microsoft/microsoft-graph-client 3.0.7 MIT (+ graph-types 2.40.0 MIT, types only). Some
  of those may be tree-shaken out. The bundle has no license banner, so attribution (MIT/BSD/Apache notices) is on us: add the Activepieces
  copyright line + the third-party list to NOTICE. MIT/BSD/ISC/Apache-2.0 are all AGPL-3.0-compatible (mcp/package.json is AGPL-3.0-only).
- Trademark/branding: do not use the Activepieces name/logo (pieces carry logoUrl cdn.activepieces.com; we never fetch it).
- Not an ee risk but a policy risk: the repo's free/paid line (AGENTS.md) - pieces are third-party OSS, not Plan Indexer code, so
  paid_code_removed checks are not affected.

## 2. What the pieces expose (RAN: piece.actions()/triggers(); piece.metadata() gives JSON)

Piece object (CJS export names): `require('@activepieces/piece-quickbooks').quickbooks`, `require('@activepieces/piece-microsoft-excel-365').microsoftExcel`.
`piece.actions()` / `.triggers()` are functions returning name -> action. Each action: `{name, displayName, props, run(ctx), classification READ|SEARCH|WRITE|DESTRUCTIVE}`.

### QuickBooks Online (quickbooks 0.3.7, minimumSupportedRelease 0.88.2)
Actions: find_invoice(invoice_number), find_customer(search_term), find_payment(customerId), create_invoice, create_expense, create_bill,
create_vendor, find_vendor(searchBy, search_term), find_account(search_term, accountType), record_payment, record_bill_payment,
read_aging_report(reportType A/R|A/P, ...), custom_api_call.
Triggers (polling): new_invoice, new_expense, new_customer, new_deposit, new_transfer, new_or_updated_invoice, payment_received, new_bill.
=> There is NO "list items" and NO "list bills/purchases" action. The only way to get Items and Bills is `custom_api_call`
(createCustomApiCallAction from pieces-common, SRC packages/pieces/common/src/lib/helpers/index.ts): props url ({url: '...'} shape, dynamic),
method, headers, queryParams, body_type/body, response_is_binary, failsafe, timeout, followRedirects. Base URL =
`https://quickbooks.api.intuit.com/v3/company/{realmId}` (SRC lib/common.ts,
HARD-CODED PRODUCTION; no sandbox switch). Relative url joins onto base; a FULL https:// url is used as-is, so sandbox is reachable with
`https://sandbox-quickbooks.api.intuit.com/v3/company/{realm}/query`. Auth header Bearer injected. The typed actions add `minorversion=75`
(common.ts `minorVersion: '75'`); custom_api_call does NOT, so pass `minorversion` in queryParams ourselves.
SECURITY: because a full URL is accepted and the bearer is injected, our code must pin the host (allowlist intuit/microsoft hosts) - never pass a user-supplied URL.

### Microsoft Excel 365 (microsoftExcel 0.16.3)
Actions (all take storageSource onedrive|sharepoint, siteId, documentId (library), workbookId, worksheetId as dropdown ids):
get_workbooks (drive search `/root/search(q='.xlsx')`, returns [{id,name,webUrl}], optional limit; pages via @odata.nextLink), find-workbook(fileName),
get_worksheets, find-worksheet, get_worksheet, get_worksheet_rows(range A1, headerRow, firstDataRow, filters => row objects keyed by header),
get_range(range) (cells), get-worksheet-columns, get_table_rows/get_table_columns/lookup_table_column/find_row/getRowById,
plus writes: append_row, append_multiple_rows, update_row, append_table_rows, create/rename/copy/add/delete worksheet, createWorkbook, delete_workbook,
clear_* , create_table/delete_table/convert_to_range, and custom_api_call (base `https://graph.microsoft.com/v1.0/me/drive`; relative paths
are under that, e.g. `/items/{id}/content`; full URLs accepted; NB `/me/drive/recent` relative would double to /me/drive/me/drive/recent - use a full URL).
Triggers: new_row, new_row_in_table, new_worksheet, updated_row.
Auth props: `cloud` = `login.microsoftonline.com` (default) or `login.microsoftonline.us` (GCC High); graph base chosen from it.
Folder browse: there is no "list folder children" / "list recent" action; use custom_api_call (`/root/children`, full URL `https://graph.microsoft.com/v1.0/me/drive/recent`).
Binary download: custom_api_call with response_is_binary=true calls `context.files.write({fileName:'output.xlsx', data: Buffer})` and returns
{status, headers, body: <whatever files.write returned>} (RAN with stub: got 12 bytes, ext xlsx from content-type). In standalone use we
supply our own `files.write` that saves to disk and returns the path => feeds our existing xlsx reader. Redirects: Graph /content answers
302 to a pre-signed URL; set followRedirects=true (RAN: works; default false).
Verdict for Excel: do NOT use get_worksheet_rows for price sheets (huge sheets, merged headers, typed cells, Graph /workbook session limits,
and it only works on files in OneDrive/SharePoint with Excel Online API). Use get_workbooks (picker) + custom_api_call download -> our xlsx reader.
Note `get_workbooks` only finds `.xlsx` (not .xlsm/.xls/.csv) because of the hard-coded `.xlsx` search.

## 3. Running a piece action outside Activepieces (RAN, Node v22.23.5)

- Install: `npm i @activepieces/piece-quickbooks @activepieces/piece-microsoft-excel-365` took 0.5 s warm, 2 packages total, 0 transitive deps,
  node_modules = 1.4 MB. Load time ~70 ms (require of the 598 KB bundle). CJS (`"main": "./src/index.js"`, no "type", no "exports", no "engines");
  use `createRequire` from ESM or a .cjs script. Needs Node with global fetch/Response/AbortController (>=18; repo uses >=20 / .nvmrc).
- Minimal call (RAN, hit the real Intuit endpoint with a fake token and got Intuit's 401 AuthenticationFailed fault => URL/headers correct):
```js
const {quickbooks}=require('@activepieces/piece-quickbooks');
await quickbooks.actions().custom_api_call.run({
  auth:{type:'OAUTH2', access_token, props:{companyId: realmId}},        // OAuth2PropertyValue shape; refresh_token/data not read by these actions
  propsValue:{method:'GET', url:{url:'/query'}, queryParams:{query:"select * from Item maxresults 1000", minorversion:'75'}, headers:{Accept:'application/json'}},
  store:{}, server:{}, files:{write: async ({fileName,data}) => path}, run:{}, project:{id:'x',externalId:''} });
```
  Result shape for custom_api_call: `{status, headers, body}`; typed find_* actions return the entity JSON. Errors: throws HttpError (`status`, `responseBody`); it also console.errors "[HttpClient#(sanitized error message)] Request failed:" with the full body to stderr - keep stderr out of logs or parse it away.
- Excel (RAN against stubbed global fetch): `microsoftExcel.actions().get_workbooks.run({auth:{access_token, props:{cloud:'login.microsoftonline.com'}}, propsValue:{storageSource:'onedrive'}, ...})`
  -> issued `GET https://graph.microsoft.com/v1.0/me/drive/root/search(q='.xlsx')` with `Authorization: Bearer <token>` and returned `[{id,name,webUrl}]`.
  The Graph client uses global fetch, so tests can mock `globalThis.fetch` (no nock needed). Actions with dropdown-id props need real ids, so the sidecar passes ids straight in `propsValue` (dropdown `options()` functions are never called by run()).
- !! SECURITY FINDING (RAN + SRC): pieces-common's FetchHttpClient.sendRequest starts with
  `process.env['NODE_TLS_REJECT_UNAUTHORIZED'] = '0';` (SRC packages/pieces/common/src/lib/http/core/fetch-http-client.ts, and the string is
  in both npm bundles). Any QuickBooks typed action/custom call therefore turns OFF TLS certificate verification for the WHOLE Node process
  (Node prints the "makes TLS connections insecure" warning). Upstream does this because the engine enforces egress with its own SSRF guards.
  Excel's typed actions use microsoft-graph-client (fetch) and are unaffected unless custom_api_call (which uses httpClient) runs.
  In our app this is unacceptable in a long-lived process and bad even in a short one (MITM of a bearer token). Mitigation that WORKED (RAN, run2.cjs):
```js
const real = process.env;
process.env = new Proxy(real, { set(t,k,v){ if (k==='NODE_TLS_REJECT_UNAUTHORIZED') return true; t[k]=v; return true; } });
```
  installed BEFORE requiring the piece: afterwards the real env var stayed unset (2 attempted writes swallowed) and the calls still worked.
  Add a test asserting `process.env.NODE_TLS_REJECT_UNAUTHORIZED` is undefined after a run, and re-check on every piece upgrade. Also run the sidecar with
  `NODE_TLS_REJECT_UNAUTHORIZED` unset and an allowlist of hosts (below).
- Other embedding notes: the piece may probe `/usr/bin/chromium` (unrelated pieces-common helper), nothing else touches disk. Pin exact versions
  (framework APIs churn; main is already 0.44 for framework while npm piece bundles 0.32). `minimumSupportedRelease` 0.88.2 is a platform-version gate we can ignore.

## 4. OAuth details to register

### QuickBooks (SRC lib/auth.ts, RAN metadata)
- authUrl https://appcenter.intuit.com/connect/oauth2 ; tokenUrl https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer ;
  scope `com.intuit.quickbooks.accounting` ; extra auth prop `companyId` (= realmId, which Intuit returns as `realmId` query param on the redirect, so we
  fill it automatically; the user need not type it). Piece declares no PKCE; Intuit uses client_id + client_secret (HTTP Basic at token endpoint).
- Owner must: create an app at developer.intuit.com (Accounting scope only; no Payments), get Development keys (sandbox company auto-provided) and then
  PRODUCTION keys. Production requires: app details (name, icon, description, host/launch/disconnect URLs, EULA + privacy policy URLs), the self-assessment
  security/compliance questionnaire (annual re-assessment), and production Redirect URIs registered separately from dev ones (must be https for
  production except localhost is accepted for dev - confirm in the dashboard). Refs: https://developer.intuit.com/app/developer/qbo/docs/go-live/publish-app ,
  https://developer.intuit.com/app/developer/qbo/docs/go-live/publish-app/platform-requirements . (Intuit docs are JS-rendered; search-engine summaries used - verify in dashboard.)
- Token life: access token 3600 s. Refresh token: 100 days rolling (Intuit Authorization FAQ), and the refresh response may return a NEW refresh token
  (old one valid ~24 h more) - always persist the latest from every refresh. One report of a Nov-2025 policy giving a 5-year hard cap (unverified).
  The piece does NOT refresh: Activepieces platform does. We must (see 5).
- Each QBO company grants separately (realmId); app-level one Intuit developer account/app serves all customers.
- Rates (https://developer.intuit.com/app/developer/qbo/docs/learn/limits-and-throttles via search summary): 500 requests/min per realm, 10 requests/s per realm+app,
  429 + Retry-After; batch: <=30 payloads per call and a separate lower cap (40-120/min, docs disagree); sandbox 10/s. Query pages max 1000 rows.
- Intuit App Partner Program (since 2025-07-28): every app auto-enrolled at free "Builder" tier; "Core" calls free, "CorePlus" (reads/queries/reports) metered - third-party
  says Builder = 500,000 CorePlus credits/month, then blocked. A single estimator price sync is a few dozen calls, but across many customers this matters. Confirm tiers at
  https://developer.intuit.com/app/developer/qbo/docs/get-started/partner-faq .

### Microsoft Entra ID (SRC lib/auth.ts, RAN metadata)
- authUrl https://{cloud}/common/oauth2/v2.0/authorize ; tokenUrl https://{cloud}/common/oauth2/v2.0/token (cloud = login.microsoftonline.com) ; prompt 'omit' ;
  piece default scopes: Files.ReadWrite, Sites.ReadWrite.All, offline_access, openid, email, profile. Upstream description tells self-hosters to register an app with
  Delegated Graph permissions Files.ReadWrite, Sites.ReadWrite.All, offline_access.
- For our READ-ONLY use register/request least privilege instead: `Files.Read` (OneDrive; add `Files.Read.All` to open files shared with the user),
  `Sites.Read.All` (SharePoint libraries; the Excel piece's site/library dropdowns also need it), `offline_access`, `openid`, `email`, `profile` (+ `User.Read` is implicit).
  The sidecar does not need the piece's default scopes because it never calls the typed write actions; scopes come from OUR broker's authorize request.
  Sites.Read.All / Files.Read.All delegated: some tenants require admin consent - flag in docs for IT admins (tenant-level policy; verify per tenant).
- Owner must: Entra admin center -> App registrations -> New: "Accounts in any organizational directory and personal Microsoft accounts" (multitenant + personal;
  `signInAudience: AzureADandPersonalMicrosoftAccount`, endpoint `/common`), platform "Web" with the redirect URI(s) of the broker (https; exact match; e.g.
  https://<kentucky-ai-host>/.../microsoft-files/callback) - use "Mobile and desktop" + http://localhost only if tokens were to be exchanged locally (not recommended),
  add the delegated permissions above, create a client secret (max 24 months; calendar the rotation) and store it on the platform only, set publisher domain /
  Publisher verification (Microsoft Partner Network ID) - otherwise users of other tenants see "unverified" and many orgs block consent. A work tenant admin may need to grant consent.
- Token life: access token ~60-90 min; refresh token 90 days sliding, rotates on use (store the new one); personal MSA the same.
  The existing mail integration already uses the same Entra family (backend/mailboxes/oauth.py, scopes Mail.*), so a SECOND app registration (or extra scopes on the
  same one with separate consent) is needed; prefer a separate app so file scopes do not enlarge the mail consent screen.
- Caveat to test: Graph `/workbook` (Excel API) works for OneDrive for Business/SharePoint; for personal OneDrive support is partial. Download-and-parse (`/items/{id}/content`) works for both - another reason to avoid get_worksheet_rows.

## 5. How the app does connectors/OAuth today and the recommended architecture

Existing patterns (read in repo):
- backend/mailboxes/oauth.py: authorization-code + PKCE with single-use `state` bound to the person, stored in SQLite (`mailbox_oauth_states`, 10 min TTL).
  Own client id/secret via env (MS_OAUTH_CLIENT_ID/SECRET, tenant `common`) wins; otherwise "brokered" through Kentucky AI: the person is sent to
  `{platform}/mail/oauth/microsoft/start?redirect_uri&state&code_challenge...`, the platform holds the client secret, redirects back to the local app with a one-time
  code only the local PKCE verifier can redeem, and BOTH the code exchange and every refresh go to `{platform}/api/ka/mail/oauth/token` (form posts incl. provider).
  Providers list from `/mail/oauth/providers` (5 min cache). Redirect URI = MAILBOX_OAUTH_REDIRECT_URI / OTP_PUBLIC_URL / request origin + /api/mailbox/oauth/callback.
- backend/mailboxes/tokens.py: tokens Fernet-sealed with `OTP_SECRET_KEY` (backend/sealed_store.py) under WORKSPACE_DIR/secrets/mailboxes/<id>.enc, atomic write, 0700 dir,
  workspace-collab aware, "unreadable => not connected". Kentucky AI sign-in tokens: backend/ka_account.py (desktop shell can use OS keychain; desktop/src-tauri/src/secrets.rs).
- backend/kentucky_ai.py: `require/has/call` gate, `PaidFeatureLocked` -> 402. backend/connectors.py is only the MCP-client allowlist (unrelated to OAuth).
- Node already runs from Python by subprocess with JSON on stdin/stdout: backend/os_reading.py `run()` (`[node_bin, mcp/scripts/os_read_cli.mjs, mode]`, `platform_compat.node_bin()` honours OTP_NODE =
  the desktop bundle's Node; desktop README: bundled `node/` + production node_modules), backend/main.py `_ENGINE_CLI`, backend/reading/launch.py `run_json` (memory/time-bounded, process-tree kill).
  Desktop bundles Node and production `node_modules`, so a pieces sidecar adds only ~1.4 MB.

Options:
(a) Sidecar CLI per call (RECOMMENDED): `mcp/scripts/pieces_cli.mjs <piece> <action>` (CJS pieces via createRequire), stdin JSON
    `{piece, action, auth:{access_token, props}, props:{...}, files_dir}`, stdout JSON `{ok, result|error}`; run from Python exactly like os_reading.run (copy its timeout/stderr handling;
    strip stderr because the piece logs response bodies). ~70 ms load + one HTTPS call; calls are infrequent (sync/picker). Strict allowlist of
    {quickbooks: custom_api_call/find_vendor/find_account/find_customer, excel: get_workbooks/find-workbook/custom_api_call}, host allowlist
    (quickbooks.api.intuit.com, sandbox-quickbooks.api.intuit.com, graph.microsoft.com, graph.microsoft.us), env Proxy guard against NODE_TLS_REJECT_UNAUTHORIZED, fake
    `files.write` writing into a temp dir the backend then reads, scrubbed env (no OTP_SECRET_KEY) so a compromised piece cannot read secrets. Token is passed via stdin, never argv.
    Pros: process isolation (a TLS-off write dies with the process), no ports, works offline-start, trivial on desktop. Cons: ~100 ms/call, pagination loops are Python-side.
(b) Long-lived Node HTTP sidecar: avoids startup, but needs a port + lifecycle management in the Tauri shell, shares process.env poison across calls, token handling in a server. Not worth it for this call volume.
(c) Direct REST from Python (httpx): QuickBooks needs 2 query calls and Graph needs 2 (search/recent + content). That is ~100 lines and no TLS hazard, no Node dependency, no
    piece-version churn, and the code is entirely ours. Honest assessment: for THESE read-only features the pieces add almost nothing (QB: custom_api_call is a bearer-token fetch
    wrapper; typed QB actions don't cover Items/Bills; Excel: only get_workbooks and typed read actions that we should not use). Pieces become valuable if the owner wants the
    long tail later (create_bill/invoice/expense, append_row/table writes, triggers) with already-tested field mapping. Recommendation: build (a) with the allowlist above, keep the
    transport behind a small Python interface (`connector_call(piece, action, auth, props)`) so (c) can replace any single action without touching callers.
Token storage/OAuth: reuse the mailbox pattern verbatim - Kentucky AI broker holds the Intuit and Entra client secrets (a desktop app cannot), runs authorize+exchange+refresh; local app
stores `{access_token, refresh_token, expires_at, realmId|scope}` Fernet-sealed in WORKSPACE_DIR/secrets/connections/<id>.enc (copy tokens.py), refreshes through the broker
60 s before expiry (REFRESH_EARLY_S) and persists the NEW refresh token on every refresh (critical for Intuit). Keep the refresh token in ONE place (local), not duplicated at the
broker, or Intuit rotation will invalidate one copy. Free/paid line: these are integrations that run on Kentucky AI's account broker, but reading the person's own QB/OneDrive does not
read plan content, so keep them off `plan_reading.require()` and decide separately whether signing in is required (AGENTS.md: brokered OAuth = Kentucky AI sign-in).

## 6. QuickBooks data mapping (QBO v3 REST, minorversion 75; Intuit docs are JS-rendered - field names from the public data model, verify against sandbox)

- Base: GET `https://quickbooks.api.intuit.com/v3/company/{realmId}/query?query=<SQL-ish>&minorversion=75`, `Accept: application/json`. Paging: `startposition N maxresults 1000` (max 1000).
- Items: `select * from Item where Active = true startposition 1 maxresults 1000`. Useful fields: Id, SyncToken, Name, FullyQualifiedName, Sku, Type (Inventory|NonInventory|Service|Category|Group),
  Description (sales description), PurchaseDesc, UnitPrice (sell price), PurchaseCost, IncomeAccountRef, ExpenseAccountRef, AssetAccountRef, Taxable, Active, QtyOnHand, TrackQtyOnHand,
  PrefVendorRef (not always present), ParentRef, UQC/unit fields only on some companies (no reliable UOM; map UOM from the line text or ask the user), MetaData.CreateTime, MetaData.LastUpdatedTime.
  PurchaseCost is a list price, NOT what was paid -> label source "QuickBooks item cost (list)".
- What they actually paid: Bills `select * from Bill where TxnDate >= '2026-01-01' orderby TxnDate desc startposition 1 maxresults 1000`. Bill: Id, VendorRef{value,name}, TxnDate, DueDate, DocNumber, TotalAmt,
  CurrencyRef, Line[] where DetailType `ItemBasedExpenseLineDetail` {ItemRef{value,name}, Qty, UnitPrice, BillableStatus, TaxCodeRef} + Amount + Description, or `AccountBasedExpenseLineDetail` {AccountRef,...}
  (no item/qty: skip for unit pricing, usable only as total spend). Unit price paid = ItemBasedExpenseLineDetail.UnitPrice (or Amount/Qty). MetaData.LastUpdatedTime for incremental sync.
- Also read: `Purchase` (checks/credit-card/cash expenses; same Line[] with ItemBasedExpenseLineDetail; fields PaymentType, AccountRef, EntityRef -> vendor, TxnDate), `VendorCredit` (negative adjustments), `Vendor` (Id, DisplayName).
  Latest paid price per item = max(TxnDate) across Bill+Purchase lines for that ItemRef.value, minus matching VendorCredit if desired.
- Cost-library row: name from Item.Name/Sku, unit price = last paid UnitPrice, `source` = "QuickBooks bill #DocNumber, Vendor, realm", `price_date` = TxnDate, with Item.Id kept for re-sync.
  (backend/costbook.py has `coverage_source`/review.record(kind,..., source=...) hooks; confirm the costbook field name for price date before building.)
- Change-based sync: `GET /cdc?entities=Bill,Purchase,Item&changedSince=<ISO>` (max 30 days history) instead of full re-queries.
- Limits: see section 4 (500/min/realm, 10/s, 1000 rows/page, 429 backoff). A full Items + 12 months of Bills pull is typically <20 calls.

## 7. Microsoft Graph for Excel

- Picker: pieces get_workbooks = `GET /me/drive/root/search(q='.xlsx')` (SharePoint: `/sites/{siteId}/drives/{libraryId}/root/search(...)`; sites: `/sites?search=*`, libraries: `/sites/{id}/drives`).
  Recents: `GET /me/drive/recent` (custom_api_call, full URL); folder browse `/me/drive/root/children` or `/me/drive/items/{id}/children`.
- Download: `GET /me/drive/items/{itemId}/content` (302 to a short-lived pre-signed URL; fetch follows) => bytes to our existing xlsx importer (backend/costbook_imports.py already imports price lists from files).
  For another drive: `/drives/{driveId}/items/{itemId}/content`. Metadata for "source + date": `GET /me/drive/items/{id}?$select=name,webUrl,lastModifiedDateTime,eTag,size` -> store eTag to skip unchanged downloads.
- The Excel 365 piece does NOT have a download action; the typed read actions go through `/workbook` ranges (get_worksheet_rows -> usedRange). Download requires custom_api_call(response_is_binary=true, followRedirects=true)
  with our own `files.write` (RAN stub). Direct Python GET is equally easy.
- Graph throttling: per-app/tenant 429 with Retry-After; fine at this volume.

## Owner's registration checklist

QuickBooks (Intuit Developer, one Intuit developer account):
1. New app, scope `com.intuit.quickbooks.accounting` only. Dev keys give a sandbox company for testing (sandbox host sandbox-quickbooks.api.intuit.com).
2. Redirect URIs: the Kentucky AI broker callback (https) for dev and again for Production; keep client id + SECRET only on the platform.
3. Production keys: app name/icon/description, EULA URL, privacy policy URL, launch/disconnect URLs, the self-assessment security questionnaire (annual), accept App Partner Program terms (Builder tier is free; check CorePlus/read credit limits).
4. Decide refresh handling: persist the newest refresh token each time; 100-day idle expiry => show "reconnect QuickBooks".
Microsoft Entra (Microsoft 365):
1. App registration, supported accounts "any org directory + personal Microsoft accounts", Web redirect URI(s) = broker callback (https, exact match), client secret (<=24 months, calendar rotation), secret on platform only.
2. Delegated Graph permissions: Files.Read (+Files.Read.All), Sites.Read.All, offline_access, openid, email, profile (not the piece's ReadWrite defaults). Docs for customer IT admins about consent.
3. Publisher verification (MPN) + branding/privacy/terms URLs so other tenants can consent; separate app from the mail app.
4. Test with a work tenant (OneDrive for Business + SharePoint library) and a personal account.
Engineering follow-ups: add Activepieces MIT notice + third-party list to NOTICE, pin exact versions, guard TLS env write, host allowlist, strip stderr, tests that replay recorded Intuit/Graph answers.
