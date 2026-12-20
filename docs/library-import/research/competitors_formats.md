# Competitor import formats and price-import approaches (research, 2026-12-10)

Confidence tags: [V] verified on a fetched page, [S] from a search snippet only, [K] my own knowledge, NOT verified on the web (check before coding against it), [?] could not find.
Gaps: reddit.com is blocked for search/fetch in this environment, so no Reddit quotes. Intuit developer pages are JS-rendered and returned empty. PlanSwift, Accubid/McCormick/ConEst, ProEst, Sage Estimating item-record layouts have no public column lists: they are template- or export-driven. Design for header sniffing plus user mapping, not fixed schemas.

## Part A. Real formats

### 1. PlanSwift (ConstructConnect)
- No published parts-list CSV header list [?]. Takeoff reports export via "Export to Excel / Export to CSV / Copy to Clipboard"; columns are user-defined by the report template, so headers vary per customer. Per-page export is a paid plugin ("Export To Excel By Page"). https://help.constructconnect.com/plugins-adding-functionality-to-planswift-54/planswift-export-by-page-plugin-1687 [S]
- Parts come in via a paid "Import from Excel" plugin that maps spreadsheet columns to PlanSwift properties; several Excel columns can map to one property (Size, Depth, QTY). Vendor says it cannot verify imported parts. https://constructconnect-help.atlassian.net/wiki/x/jAD8Ag [S]
- Likely part properties (Name, Description, Unit/UOM, Cost/Material price, Labor, Waste, Quantity formula) [K]. Treat as user-mapped.

### 2. Bluebeam Revu: Markups List summary
- Output: Markups list toolbar > Summary > CSV, XML, PDF, Print. (Markups > Export produces BAX, not CSV.) CSV options: Include Markups/Totals, Column Headers (top row of names), ID Columns (ID, Parent), Measurement Units, Format Numbers, Replies, Show Empty Columns. Empty columns are omitted by default, so column sets change between exports. https://support.bluebeam.com/se/user-manual/menus/batch/summary.html [V]
- Columns are whatever the Markups List shows; typical: Subject, Page Label, Layer, Space, Author, Date, Status, Comments, Color, Length, Area, Count/Quantity, Measurement, Depth, Wall Area, Perimeter, Volume, Unit Price?, plus custom columns (e.g. Cost Code, Responsible Contractor). Named in vendor/reseller material: Subject, Label, Author, Status, Date, Space, measurement totals, custom columns. https://novedge.com/blogs/design-news/bluebeam-tip-export-bluebeam-revu-markups-to-excel-for-actionable-project-data [V partial]; exact full header list [K/?].
- Recognize: header row with Subject + (Page Label|Label) + Author + Date, often with Length/Area/Count; a Totals block may be appended; ID/Parent columns for grouped markups. Tool Chest = .btx (XML/zip) files, not tabular; not an import target for prices.

### 3. STACK (stackct)
- Item library import: CSV (UTF-8) or XLSX into a Custom Library only (STACK, Quick Start, 1build, BNi libraries are read-only). Blank template plus trade templates (concrete, masonry, HVAC, electrical). Export from a custom library produces a prefilled template with an "Export ID" column; update files must carry Export ID on every row or the import blocks. Instant validation with error messages (self-serve). https://support.stackct.com/hc/en-us/articles/47345425179539 [S via search; page 403 on fetch], https://www.stackct.com/blog/self-serve-item-import/ [V]
- Exact template headers [?] (template requires login). Estimate to Excel: "STACK for Excel" integration [S]. STACK also integrates with Buildertrend (maps accounting code to cost code, name to notes) https://support.stackct.com/hc/en-us/articles/47346000245139 [S].

### 4. Trimble Accubid / Estimating, McCormick, ConEst
- No public price-file column spec found [?]. Trimble ProContractor/Viewpoint Estimating uses an "Import/Export Tool" with user-built templates: delimited or fixed-record, optional header row, field selector, roll-up fields; "template structure must match the input file structure exactly"; ASCII text export/import; simplest way to learn the layout is to set up a column view and export. https://help.trimble.com/en/procontractor/procontractor/estimating/estimating/estimating-tasks/exporting/importexport-templates/create-a-new-template-with-a-delimited-record-format [V]
- McCormick/ConEst/Accubid price books arrive as vendor-maintained databases or supplier price-file feeds (distributor lists: catalog #, description, list/multiplier, UOM per C/M/EA) [K]. Electrical prices are commonly "list price x multiplier" and priced per C (100) or M (1000): important for UOM handling.

### 5. Sage Estimating (Timberline)
- Database Editor workflow: copy headings from the app grid (View > Items, "Required Only" layout; View > Phases) into Excel, fill rows, paste back. Phases must exist before items; each item needs at least one category; Phases grid columns include Phase, Description, Unit, Group (TRUE for group), JC Phase, Note; Item grid has Item, Description, Unit, etc. https://help-sageestimating.na.sage.com/en-us/26_1/Content/DatabaseEditor/Editor/PopulatingNewDatabaseWithExcelData.htm [V]
- Sage 100 Contractor / Sage Construction Mgmt (Intacct) Excel work-item import (a useful, fully documented model of a cost-item schema): sheet "Sheet1", .xls, max 3,000 rows. Headers: Code (req, 25), Description (req, 255), Units (req, 10); Manufacturer, UPC, CatalogNum, Size, Color, Finish, ShipWeight/Height/Width/Depth; MatlConv, MatlWaste, MatlUnits, MatlCostRate, MatlSellRate; LbrConv, LbrUnits, LbrBaseCostRate, LbrBurdenCostRate, LbrSellRate; EqpConv, EqpUnits, EqpBaseCostRate, EqpBurdenCostRate, EqpSellRate; SubConv, SubUnits, SubCostRate, SubSellRate; OtherConv/Units/CostRate/SellRate; Comments, ProposalComments, RFPComments; LbrCodes, LbrQuantities, EqpCodes, EqpQuantities; classification "[System]Division/Major/Minor/Subminor" (e.g. "CSI 95Division"). Time units: Hour=1, Day=8, Week=40. https://help.sagecm.intacct.com/Content/Modules/Import/ImportWorkItems.htm [V]
- Sage Estimating database tables are not exportable as a documented CSV [?]; sample export from the app is the only reference.

### 6. ProEst
- No public template found [?]. (Search returned only Procore/Sage pages.) Plan: header sniffing + mapping.

### 7. On Center Quick Bid / On-Screen Takeoff (ConstructConnect Takeoff)
- Worksheet tab Export dialog: user chooses which result columns to export, including hidden optional columns; formats Excel and CSV (older doc says CSV has no header row). Quick Bid link uses an .ost takeoff data file, not CSV; Quick Bid accepts only three quantities per condition; update overwrites quantities and removes alternates. https://help.constructconnect.com/topic/show?tid=2358, https://kbase.oncenter.com/app_man/ost381/16.04_Exporting_the_Bids,_Takeoff_and_Worksheet_Tabs.html [S]
- Exact Excel columns [?]; typical takeoff-item columns: Name/Condition, Type, Quantity, UOM, Layer/Page, Cost/Unit, Total [K].

### 8. Procore, Buildertrend, JobTread
- Procore Cost Catalog import (V): downloadable template, tabs per item type, "Item Name" and "Units of Measure (sold as)" required everywhere (UOM chosen from dropdown).
  - Parts and Equipment: Item Name, Item Description, Units of Measure (sold as), Labor (hours), Unit Cost, Cost Name, Cost Code, Phase Name, Phase Code, Manufacturer, Catalog Number, Supplier, EPD URL, Taxable.
  - Labor: Item Name, Item Description, Units of Measure, Unit Labor Cost, Cost Name, Cost Code, Phase Name, Phase Code, Manufacturer, Catalog Number, Cut Sheet URL, Supplier, EPD URL.
  - Travel and Subcontractor: as Parts but Unit Cost, no Labor hours. Custom: adds Cost Type Name, Cost Type Abbreviation.
  - Assemblies: Item Name, Item Description, Units of Measure, Catalog Number, then component columns (Parts, Equipment, Travel, Subcontractor, Custom, Labor) each holding "row number (multiplier)".
  - Re-import updates existing items; imports land in "Imported Parts/Items" named by timestamp. https://v2.support.procore.com/product-manuals/cost-catalog-company/tutorials/import-cost-catalog-items
- Buildertrend [S]: Cost Codes import (Excel/CSV, mapping step for cost codes, categories, cost types). Limits: 500 cost codes, 50 categories; Cost Catalog 5,000 items, 120 related cost codes. Headers not public. https://buildertrend.com/help-article/data-entry-import-limits/
- JobTread [S]: no documented catalog-import header list found. Catalog export to CSV exists (2023 update); budget import field names (via Handoff guide): Group Cost, Item Name for Cost, Quantity, Unit of Measurement, Unit Cost, Extended Cost; unit names may be spelled out (Cubic Yards) and are matched interactively. https://help.handoff.ai/en/articles/12367492-import-your-handoff-estimate-into-jobtread. Task note said JobTread has a documented Cost Catalog CSV; I could not confirm; export one from a trial to get headers.
- Related: Oracle/Procore-style "Cost Template CSV" examples; Buildern help.buildern.com cost-codes import (404 on fetch).

### 9. QuickBooks
- QBO Products and Services import (V, field rules): headers are mapped to QBO fields in a wizard; sample template downloadable. Fields: Product and category name (512 chars, newer) / Product/Service name (100, older), Option name/value (100), Descriptions (4,000), SKU (100), Quantity as-of date (MM/DD/YYYY), Income and expense account (no subaccounts), Category (Category:Subcategory up to 4 deep). Max 1,000 rows per import; cannot undo; overwrite option. Variants discontinued as of 2026-06-01. https://quickbooks.intuit.com/learn-support/en-us/manage-lists/import-products-and-services-from-excel/00/185613
- Older template columns [S]: Product/Service Name, Sales Description, SKU, Type, Sales Price/Rate, Income Account, Purchase Description, Purchase Cost, Expense Account, Qty On Hand, Reorder Point, Inventory Asset Account, Quantity As-Of Date, Taxable.
- QBO export: Reports > Product/Service List, Customize > tick columns (default: Name, Type, Description, Sales Price, Purchase Price?, Inventory start date, Quantity on hand; SKU must be ticked). https://quickbooks.intuit.com/learn-support/en-us/help-article/migrate-services/move-lists-quickbooks-online/L6v7AmS9l_US_en_US [S]. Vendor purchase reports: "Expenses by Vendor" only reflects expense-account lines, misses item-based inventory purchases; use "Transaction List by Vendor" or "Purchases by Product/Service Detail" (columns [K]: Date, Transaction Type, Num, Name/Vendor, Memo/Description, Product/Service, Qty, Rate, Amount, Balance). https://quickbooks.intuit.com/learn-support/en-us/help-articles/run-a-report-with-vendor-totals/00/325395 [S]
- QB Desktop: lists export via File > Utilities > Export > Lists to IIF Files; Excel export from any report or Item List. IIF is TAB-separated; header rows begin "!"; record keywords in column 1 (!CUST, !VEND, !INVITEM, !TRNS/!SPL/!ENDTRNS; export has !HDR). !INVITEM columns [K, verify against Intuit "IIF Header Help"]: NAME, REFNUM, TIMESTAMP, INVITEMTYPE, DESC, PURCHASEDESC, ACCNT, ASSETACCNT, COGSACCNT, QNTY, PRICE, COST, TAXABLE, SALESTAXCODE, PREFVEND, REORDERPOINT, HIDDEN, DELCOUNT, USEID, ISNEW... INVITEMTYPE values: INVENTORY PART, NON-INVENTORY PART(?), SERV, OTHC, DISC, PART, GRP [K]. Limited error checking; missing accounts get created as bank accounts. https://quickbooks.intuit.com/learn-support/en-us/help-articles/iif-overview-import-kit-sample-files-and-headers/00/262115 [V]
- Bill export: QBO "Bill" transactions export via report "Transaction List by Vendor"/custom; API Bill lines use ItemBasedExpenseLineDetail (ItemRef, Qty, UnitPrice) or AccountBasedExpenseLineDetail [S, CData docs].
- QBO API Item entity [S partial/K]: Name (required), Type (Inventory|NonInventory|Service|Category|Group), Sku, Description, PurchaseDesc, UnitPrice, PurchaseCost, IncomeAccountRef, ExpenseAccountRef, AssetAccountRef, QtyOnHand, InvStartDate, TrackQtyOnHand, Taxable, Active, ParentRef/SubItem, FullyQualifiedName. Note: there is no vendor price history on Item; real purchase prices live on Bill/Purchase/VendorCredit lines.
- Integration checklist, what the business OWNER (or our company on their behalf) must do. Sources: https://www.apideck.com/blog/how-to-get-your-quickbooks-api-key.md [V], https://docs.codat.io/integrations/accounting/quickbooksonline/qbo-app-assessment-questionnaire [V]:
  1. Important distinction: one Intuit developer app (owned by the software vendor) serves all customers. The owner does NOT need developer keys. The owner's role is to authorize our app via the OAuth consent screen with a QuickBooks admin login. If we ship a local/self-hosted app where each owner brings their own keys, the owner would need steps 2-7 themselves; avoid that.
  2. Intuit Developer account at developer.intuit.com (long-lived company email).
  3. Create an app; choose scope com.intuit.quickbooks.accounting (add payments only if needed). Minimal scope shows on consent screen.
  4. Redirect URIs per environment: dev may be http://localhost; production must be HTTPS. Auth is OAuth 2.0 (client id + secret, no API key). Separate dev and production credentials.
  5. Sandbox: Intuit auto-creates sandbox companies (up to 10); sandbox calls are not metered.
  6. Production keys require the app assessment questionnaire (App details + Compliance), typically about 1 hour, approval about 1-2 weeks: needs EULA URL, privacy policy URL, host domain, launch URL, disconnect URL, app category, hosting locations/IPs, regulated industries, token refresh and error-handling answers (capture intuit_tid), breach history, security contact/team, MFA, secret storage, data-sharing statement.
  7. Limits: 500 req/min per company, 10 req/sec, 40 batch/min; query returns max 1,000 rows (default 100); batch max 30 items.
  8. Production base URL https://quickbooks.api.intuit.com. Refresh tokens rotate (~100 days) [K]; store encrypted.
  9. Owner-side prerequisites: a QuickBooks Online company, admin user who can approve the connection, willingness to authorize read access to Items, Bills, Purchases, Vendors. QB Desktop has no cloud API (needs Web Connector/IIF/Excel), so CSV/IIF import is the only path.

### 10. Supplier quote / invoice layouts
- Typical fields [K]: supplier name/branch/address, quote or invoice number, quote date, valid-through/expiration (or "prices good for N days"), customer/job/PO, ship-to, line number, item # / SKU / catalog #, description, qty ordered/shipped/backordered, UOM, unit price, price UOM ("per M", "per C"), ext price, line discount %, freight, fuel/delivery fee, tax, total, terms (Net 30), rep name, notes ("subject to change at time of order").
- Lumber: often priced per M (1,000 board ft) or per MSF (1,000 sq ft; panels), pieces EA; length encoded in item (2x4x8). Electrical: per E/EA, C (100), M (1,000); wire per M ft; list x multiplier. Drywall: per MSF or per SH (sheet); mud per BKT/BX; screws per BX/CTN. Plumbing/HVAC similar, with PL (pallet), BDL, RL.
- UOM codes (supplier shorthand and ANSI X12 element 355 where known): EA (each), LF/FT (linear foot), SF/SQFT, SY/SQYD, MSF (1,000 sf), M or MBF (per 1,000; ambiguous: units vs board feet), C (per 100), CWT/CW (hundred pounds, X12 CW), BX (box), PC/PCS/PK (piece/pack), RL (roll), BDL (bundle), CTN/CT (carton), GAL/GA, PL (pallet), LB, TON/TN, CY (cubic yard), BG (bag), SH/SHT (sheet), PR (pair), ST (set), LOT, SET, KT (kit), DZ (dozen), BF/BDFT (board foot), CF (cubic foot), HR (hour). Sources: https://www.stedi.com/edi/x12-003010/element/355, https://doa.la.gov/media/r4roqhpi/unitofmeasurecodes.pdf, https://cbsa-asfc.gc.ca/publications/dm-md/d10/d10-14-8-eng.html [S]. Caution: M/C/E are PRICE-per units; qty is still EA, so ext = qty / divisor x price. Conversion factors and "per X" parsing matter more than the code list.

### 11. Estimator spreadsheet and proposal layouts [K, general practice]
- Line item columns: Item/Cost code (CSI division), Description, Qty, UOM, Material $/unit, Material ext, Labor hrs/unit, Labor hrs total, Labor rate $/hr, Labor ext, Equipment $/unit, Equipment ext, Sub $, Other, Total, Notes/Source/Quote date, Vendor.
- Crew rates: crew name, composition, base wage, burden %, loaded rate, productivity (units/hr or hrs/unit).
- Bottom of sheet: subtotal; waste/tax on material; labor burden; general conditions; OH %; profit %; bond; contingency; escalation; total bid; alternates and unit prices listed separately.
- Proposal letter: header/project/date/to; scope of work by division; base bid; inclusions; exclusions; clarifications/assumptions; alternates (add/deduct); unit prices; qualifications; schedule; validity period; payment terms; insurance/bond; acceptance signature block.
- Detect "past bid" files by: totals block (Subtotal, Overhead, Profit, Bond, Total Bid), Material/Labor/Equipment/Sub column groups, presence of bid date and project name.

## Part B. How competitors handle price and past-bid import

| Vendor | Approach (verified unless noted) | Notes |
|---|---|---|
| STACK | Self-serve CSV/XLSX import to custom libraries, trade templates, instant validation, export-edit-reimport via Export ID; Google Sheets alternative | No done-for-you service mentioned on fetched pages. G2 negatives: slow, high cost, crashes [S]. |
| PlanSwift | Paid "Import from Excel" plugin with column-to-property mapping; export plugins | Vendor disclaims responsibility for imported parts. |
| Procore | Template-driven catalog import, tabs per type, UOM dropdown, update-in-place | Template is CSV but page says Excel (documentation inconsistency). |
| Sage | Copy/paste headers to Excel and back; Excel import (xls, 3,000 rows) with field-name rules; third-party/partner migration services (no published price) | "Starting from shell CSI database"; highly manual. |
| Trimble ProContractor | User-built import/export templates (delimited/fixed) | Template must match file exactly. |
| Buildertrend | Excel/CSV cost code import with mapping step; strict limits (500 codes, 5,000 catalog items) | |
| JobTread | Catalog UI + CSV export; templates; no public import spec found [S] | |
| CountBricks (residential) | CSV/XLSX price list; guided column match (SKU, description, unit, cost); saves layout per supplier; flags duplicate SKU and asks which cost to keep; auto unit conversion (LF vs BF); currency conversion; regional adjustment; under 5,000 lines in under 30 s. https://www.countbricks.com/post/pricelist-import-residential | Best-practice model. |
| Handoff | AI estimator. Catalog import from PDF, Excel, CSV, Word, images; extracts item name, cost, unit; fields Rate title, Cost, Unit, Category (Material/Labor/Labor+Material/Other), Description, markup, margin, tax; matches by meaning; priority chat/uploads > catalogs > market data. https://help.handoff.ai/en/articles/13251919 | Users have asked for price-list improvements and supplier attribution [S]. |
| Countfire | Takeoff to estimate in one click, auto-prices from previous work, Excel output [S]. Price-list import not documented. | |
| Togal.AI / Kreo / Beam AI (Attentive) | Takeoff-first; no documented cost-database import found [?]. Pricing hints: Togal Growth $299/user/mo [S], Kreo from about $100/user/mo (AI from $175) [S]. | Gap we can fill. |
| Downtobid | Bid invitation and sub outreach; claims takeoff import; no clear quote-parsing/past-bid import [S] | Competitors in bid leveling (BidLevel AI, TrueBuilt) parse sub quotes. |
| McCormick | Live supplier pricing as selling point; database accuracy complaints | |
| Document AI | Nanonets about $0.30-0.56/doc or $499/mo (10k pages) [S]; Docsumo about $299/mo for 5,000 pages [S]; Mindee credit-based, $44/mo+ [S]; Rossum custom, about $18k/yr starter [S]. All are generic IDP with line-item extraction; none know UOM/per-M pricing. | Third-party blog figures, unreliable; build in-house extraction instead of reselling. |

No competitor found offering a "drop everything" universal importer; all are template-per-type. Done-for-you onboarding: none confirmed publicly (STACK mention of "bulk import custom items" help page 404'd).

## Part C. Estimator pain (snippets)
Reddit inaccessible; sources below are forums and review sites.
- ContractorTalk: "actually asking my supplier for the price of materials is far more accurate than referring to one of the cost books." Another: "I wouldn't trust the prices in the databases"; a Timberline user said material unit prices still had to be periodically updated by hand. https://www.contractortalk.com/threads/estimating-software.70181/ and https://www.contractortalk.com/threads/estimating-software-estimating-help.438242/ [S]
- McCormick reviewers on Software Advice: database pricing "wildly inaccurate" out of the box; small hardware pricing unrealistic; search of the library frustrating at first. https://www.softwareadvice.com/construction/mccormick-electrical-estimating-profile/reviews/ [S]
- Clear Estimates reviewers: cost database "needs frequent updating"; automatic price updates stopped being usable after many custom tasks were added. B2W Estimate: setup "seemingly easy until it creates problems later and you have to start over." The EDGE: initial setup requires time to avoid inaccurate estimates. (Capterra/Software Advice listings via search) [S]
- Projul: spreadsheet estimators keep their own price lists and prices go stale fast. https://projul.com/blog/construction-estimating-spreadsheet-vs-software [S]
- McCormick blog: alternative to an outdated price book is "a phone call or a spreadsheet hunt." https://www.mccormicksys.com/blog/why-live-supplier-pricing-is-essential-for-modern-electrical-estimating/ [S]
- Field Materials: reads prices from vendor quotes, invoices, receipts: shows demand for document-derived pricing. https://fieldmaterials.com/platform/building-material-prices [S]
- Sage guidance: run a comparison report between old and new prices after each import to catch large swings [S].
- Etsy supplier-comparison sheet flags quotes older than a set limit as STALE and ranks by landed cost (freight + fees): estimators track quote age and landed cost [S].
- How they actually keep prices: Excel price lists per trade, supplier quote PDFs/emails in folders, last invoice, distributor portals; commercial cost books only as starting point.

## Summary table: format -> recognize -> fields we map

| Format | Signature headers / structure | Fields to map |
|---|---|---|
| QBO Products and Services export/import | "Product/Service Name" or "Product and category name"; SKU; Sales Description / Purchase Description; Sales Price/Rate; Purchase Cost; Income Account; Type (Inventory/Service/NonInventory); Qty On Hand | name, sku, description, unit cost (Purchase Cost), sell price, type, category |
| QB Desktop IIF | Tab-separated; first column starts "!"; `!HDR`, `!INVITEM`, `!VEND`, `!TRNS/!SPL` | INVITEM: NAME, DESC, PURCHASEDESC, PRICE, COST, PREFVEND, INVITEMTYPE; SPL: INVITEM, QNTY, PRICE |
| QB reports (Purchases by Product/Service Detail, Transaction List by Vendor, Bill) | Date, Transaction Type, Num, Vendor/Name, Product/Service, Memo/Description, Qty, Rate, Amount | vendor, date, item, qty, unit price (price history), doc number |
| Procore Cost Catalog | "Item Name", "Units of Measure (sold as)", "Unit Cost", "Unit Labor Cost", "Cost Code", "Phase Code", "Catalog Number", "Supplier", multiple tabs | name, uom, unit cost, labor hours, cost code, mfr, catalog #, supplier, taxable; assemblies "row(mult)" |
| Sage work items | "Code, Description, Units" plus MatlCostRate, MatlConv, LbrBaseCostRate, LbrBurdenCostRate, EqpCostRate, SubCostRate, [System]Division | code, desc, uom, material/labor/equipment/sub cost, burden, conv, waste, CSI |
| Sage Estimating grid paste | Pasted headings from Items/Phases grid: Phase, Item, Description, Unit, Group, JC Phase | item, phase/CSI, unit, crew/labor |
| STACK library template | Custom-library template, "Export ID" column on re-import, UTF-8 CSV/XLSX | item name, unit, cost, category, export id (idempotent upsert) |
| Bluebeam markups summary CSV | Subject, Page Label, Author, Date, Layer, Space, Comments, Length/Area/Count, Status; optional ID, Parent; Totals rows | quantities by subject, unit, page; link to takeoff not prices |
| On-Screen Takeoff / PlanSwift export | Condition/Item name, Quantity, UOM, Cost/Unit, Total; user-defined | takeoff items and quantities, any embedded unit cost |
| Supplier quote/invoice (PDF/XLSX/CSV) | Item #/SKU, Description, Qty, UOM, Price, Per (M/C/EA), Ext, Quote date, Valid through/Expires, Quote #, Vendor | sku, desc, uom, price, price basis divisor, vendor, quote date, expiry, freight |
| Estimator spreadsheet / past bid | Columns Material/Labor/Equip/Sub; Hrs/unit; Subtotal, Overhead, Profit, Bond, Total Bid; bid date; project | unit costs by type, labor hrs per unit, rates, markup percentages, project meta, scope text |
| Proposal letter (PDF/DOCX) | Headings: Scope, Inclusions, Exclusions, Alternates, Qualifications, Terms, Signature; $ amounts | base bid, alternates, inclusions/exclusions text, date, validity |
| Generic CSV with unknown headers | none | user mapping wizard, saved per source |

## 10 bullets: copy / avoid
1. Copy CountBricks: guided column mapper that saves the layout per supplier/file shape; next upload auto-maps.
2. Copy STACK/Procore: provide a downloadable template and export-edit-reimport with a stable ID (Export ID) so re-imports update, not duplicate.
3. Copy Procore: required minimum is only name + UOM; everything else optional; assemblies as "row(multiplier)" references.
4. Copy Handoff: accept PDF/Word/image/CSV/XLSX price lists and extract name/cost/unit with AI, but always show an editable review table before commit.
5. Copy CountBricks duplicate flagging: on duplicate SKU/description show old vs new price and let the user pick; keep price history rather than overwrite.
6. Copy Sage: show an old-vs-new price comparison after import and highlight large swings; honor Sage's Material/Labor/Equipment/Sub x cost/burden/sell/conv schema as our internal model.
7. Copy QBO: row caps, no-undo is bad; do the reverse: dry-run preview, batch id, one-click rollback of an import.
8. Avoid per-trade template proliferation (STACK needs trade templates) and exact-header matching (Trimble "must match exactly"): use fuzzy header sniffing with a mapping fallback.
9. Avoid silent UOM guesses: parse "per M/C/CWT/MSF" explicitly, store price basis divisor, convert to our unit only with a visible formula and flag ambiguous M (units vs board feet).
10. Avoid stale-data traps (McCormick/Clear Estimates reviews): store source, quote date and valid-through on every price, age-flag old rows, and keep supplier quotes distinct from "book" prices; avoid hard dependency on QBO as a price source (it has no vendor price history on Items; use Bill/Purchase lines) and avoid asking owners for developer keys.
