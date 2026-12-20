# Library import: research

Branch `claude/library-import`, December 2026. The goal: an estimator drops every file that holds their own numbers (price
sheets, old bids, supplier quotes, invoices, accounting and other-software exports) into the cost Library, and can price
takeoff with them the same day. No wizard, no column mapping, and almost no AI spend.

The full notes behind this page are in [`research/`](research/):

| Note | What it covers |
|---|---|
| [oss_licenses.md](research/oss_licenses.md) | Every open-source library, model and dataset we looked at, with its exact license and where it was checked |
| [competitors_formats.md](research/competitors_formats.md) | Export formats of other estimating and accounting tools, how competitors import prices, estimator complaints |
| [taxonomy_units_cost.md](research/taxonomy_units_cost.md) | Trade words and abbreviations, unit conversions, waste factors, labor production math, model prices per call |
| [activepieces.md](research/activepieces.md) | The QuickBooks and Microsoft Excel 365 connectors (owner's choice): license, how to run them, OAuth, what the owner registers |
| [backend_survey.md](research/backend_survey.md) | What the app already does on the server, with file and line references, the gap list and the reuse list |
| [frontend_survey.md](research/frontend_survey.md) | The Library and Estimate screens, the classes and components the new pieces must reuse |

## Headline

1. **Most of the reading already exists; what is missing is the "one drop, everything sorted" layer.** The app reads
   XLSX, XLS, ODS, CSV, typed PDFs, scans and photos into rows (`costbook_imports.read`), finds the header row and the
   price sheet, leaves out subtotal and heading rows, reads `$6.10 per SF`, splits material and labor columns, and stages
   everything behind a review (`costbook.preview` / `commit` / rollback). It reads markups, inclusions, exclusions and
   terms from an old proposal (`setup_import`). It has no Word price reader, no invoice or quote header reader, no
   QuickBooks recognizer, no trade sorting, no multi-file batch, no price source or date, and no way to save a typed
   estimate price to the Library.
2. **No competitor has a universal drop box.** STACK, Procore, Sage, ProEst, JobTread and the rest give one template per
   item type and a column mapper, or a paid onboarding service. The closest are a mapper that remembers layouts
   (CountBricks) and AI extraction into catalogs (Handoff). Estimators' complaints are the same everywhere: stale
   cost-book prices, long database setup, and that they trust the supplier quote, not the book.
3. **Almost every file can be read with no model at all.** Headers, units, prices, dates, vendors and document type are
   all regular enough for rules. Only a scanned or free-form document whose lines don't parse needs a model, and then
   the small tiers cost well under a cent per document (see the cost table below).
4. **The licenses force two choices.** We cannot ship CSI MasterFormat, UniFormat or OmniClass lists in a commercial
   product (CSI's terms bar it and CSI is suing software vendors), so trades come from the app's own trade catalog
   (`trade_catalog.py`). PyMuPDF (AGPL) and poppler (GPL) are out; the app's PDFium and pdfplumber readers are fine.
5. **QuickBooks and Excel 365 through the Activepieces pieces work, with care.** The pieces are MIT (nothing from the
   commercial `ee` folders), run standalone in Node, and need two OAuth app registrations only the owner can make. The
   shared HTTP client in the pieces turns off TLS checks for the whole Node process, so the sidecar must block that.

## License table (what we use, what we reject)

Checked against PyPI metadata, LICENSE files, model cards and the npm registry on 2026-12-10. Not legal advice; the CSI
and Uniclass rows need counsel before anything is shipped from them.

### Used or safe to use (closed product and open-source core)

| Component | What for | License |
|---|---|---|
| openpyxl | XLSX | MIT |
| python-calamine | XLS, XLSB, ODS, XLSM (already bundled) | MIT |
| pdfplumber, pdfminer.six | PDF text and tables | MIT |
| pypdf | PDF structure | BSD-3-Clause |
| pypdfium2 (PDFium) | PDF text layer and page images (already the app's reader) | BSD-3-Clause and Apache-2.0 |
| python-docx | Word proposals and quotes | MIT |
| RapidOCR with PP-OCR ONNX models | Scans and photos on the computer (already in `requirements-reading.txt`) | Apache-2.0 (code and models) |
| Tesseract, tesseract.js | Alternative OCR | Apache-2.0 |
| onnxruntime, numpy, pandas | Runtime | MIT, BSD-3-Clause |
| Pint | Unit sanity checks (already bundled) | BSD-3-Clause |
| rapidfuzz | Fuzzy matching (not needed: the matcher uses the standard library) | MIT |
| model2vec potion-base-8M, bge-small-en-v1.5 | Optional small embeddings | MIT |
| dateparser, price-parser, babel | Dates and money (not needed: rules in the app) | BSD-3-Clause |
| invoice2data | Template idea only | MIT |
| Activepieces QuickBooks and Microsoft Excel 365 pieces | QuickBooks items and bills, OneDrive and SharePoint workbooks | MIT (repository root license; `packages/ee` is the only commercial part and is not used). The npm packages carry no license field, so we add the notice ourselves |
| Davis-Bacon wage determinations | Possible labor-rate hints | US federal public data |

### Rejected

| Component | Why |
|---|---|
| PyMuPDF / MuPDF | AGPL-3.0 (or a paid license) |
| poppler, pdftotext, Ghostscript (and camelot's ghostscript extra, OCRmyPDF's Ghostscript path) | GPL / AGPL |
| marker-pdf, surya-ocr | Weights under a modified OpenRAIL-M with a revenue cap |
| LayoutLMv3 | CC BY-NC-SA 4.0 |
| DDC CWICR cost data | CC BY-NC 4.0 |
| RSMeans | Proprietary |
| fuzzywuzzy, old python-Levenshtein | GPL (rapidfuzz and thefuzz are MIT) |
| CSI MasterFormat, UniFormat, OmniClass lists | CSI's license bars embedding them in commercial construction software |
| Uniclass 2015 via the NBS API | API terms bar commercial or derivative use |
| Embedding models trained on MS MARCO (all-MiniLM, e5, arctic-embed) | Residual research-only data terms |
| EasyOCR, docTR weights, Donut / CORD / SROIE / FUNSD | Weight or dataset license not found or not permissive |

## Formats we recognize

From [competitors_formats.md](research/competitors_formats.md). Many products publish no fixed column list (PlanSwift,
Accubid, McCormick, ConEst, ProEst, Sage Estimating export through user templates), so the reader works from header
words, not fixed schemas, and recognizes these signatures:

| Source | How we know it | What we take |
|---|---|---|
| A price sheet (any) | A name column and a price column (`Description`, `Unit price`, `Mat'l $`, `Labor $`...) | Items, material and labor, units, waste, codes |
| QuickBooks Online Products and Services | `Product/Service Name`, `Sales Price / Rate`, `Purchase Cost`, `Type` | Items at their purchase cost (what you pay), not the sales price |
| QuickBooks Purchases by Vendor / Product Detail | Title "Purchases by ..."; `Date`, `Transaction Type`, `Num`, `Product/Service`, `Qty`, `Rate`, `Amount` | What you actually paid, per vendor and date |
| Invoice | "Invoice", invoice number, `Bill to` / `Remit to`, qty x unit price = amount lines | Paid prices with vendor, invoice number and date |
| Supplier quote | "Quote" / "Quotation", quote number, "Valid through" | Quoted prices with vendor, quote number, date and expiry |
| Old bid / proposal | "Proposal", "Scope of work", "Inclusions", "Exclusions", "Overhead", "Profit" | Unit prices, labor rates, markups, inclusions, exclusions, terms, the section order of the letter |
| Procore, JobTread, Sage, STACK cost catalogs | `Cost Code`, `Cost Type`, `Unit Cost`, `MatlCostRate` / `LbrBaseCostRate` | Items with their cost type |
| Bluebeam Markups List, PlanSwift, On-Screen Takeoff quantity reports | `Subject`, `Page Label`, `Measurement`, `Length`, `Area`, `Count` with no price | Nothing for prices; said plainly. A Markups List with a custom price column is a price list |
| Labor rate sheet | `Craft` / `Classification`, `Base wage`, `Burden %`, `Fringe`, `Day rate` | Labor classes and crews |

Supplier units: `M` (per thousand) and `C` (per hundred) and `CWT` (per hundred pounds) divide the price; `M` on lumber is
per thousand board feet (MBF). Sheet goods convert to SF by the sheet size (4x8 = 32 SF, 4x12 = 48 SF).

## What it costs to read with a model

Prices per million tokens from the providers' own pages on 2026-12-10 (detail in
[taxonomy_units_cost.md](research/taxonomy_units_cost.md)). Token counts are typical sizes for the text a reader would
send, not measurements:

| Document | Tokens in / out | Small tier, lowest priced | Small tier, other providers |
|---|---|---|---|
| Two-page supplier quote | 2,000 / 1,600 | $0.0007 to $0.0010 | up to $0.010 |
| Ten-page bid proposal | 8,500 / 3,000 | $0.0016 to $0.0024 | up to $0.024 |
| One-page scanned invoice | 2,000 / 800 | $0.0004 to $0.0006 | up to $0.006 |

So even with no rules at all, a 50-file company setup would cost cents. The real costs to avoid are the large-tier
step-ups, re-reading the same file, and sending whole workbooks. The design reads every file by rules first, sends only
the lines rules could not read, caches every answer by content, and caps each company per day. Measured numbers on the
test files are in `design.md` and the test report.

## Estimator practice that shapes the design

- They price from their own numbers: last quote, last invoice, last bid. A list price with no date is not trusted, so
  every price must say where it came from and when ("Ridgeline Supply quote, Nov 2").
- Their files are messy: title blocks, merged headers, section rows, subtotals, "TBD" and "call" in price cells, prices
  per hundred or per thousand, material and labor side by side.
- Waste and production rates are rules of thumb that differ per company. No free authoritative table exists (RSMeans is
  paid), so every default is shown as an editable assumption.
- Labor is thought of as crew output: "3 guys hang 1,200 SF a day at $85 an hour loaded" is
  3 x 8 h x $85 / 1,200 SF = $1.70 per SF.

## QuickBooks and Excel 365 (owner's choice: Activepieces pieces)

From [activepieces.md](research/activepieces.md):

- QuickBooks piece: no "list items" or "list bills" action, so items and bills come through its `custom_api_call` to the
  QuickBooks query endpoint (`select * from Item`, `select * from Bill where TxnDate >= ...`). The base URL is fixed to
  production; sandbox works by full URL. Access tokens last an hour; refresh tokens rotate and must always be replaced
  with the newest.
- Excel 365 piece: `get_workbooks` lists the person's `.xlsx` files on OneDrive or SharePoint. It cannot download a file,
  so the download goes through its `custom_api_call` to `/items/{id}/content`, and the bytes go to the same reader as a
  dropped file.
- Run them from a small Node script the backend starts per call (as it already does for `os_read_cli.mjs`), with an
  allowlist of actions and hosts, the token passed on standard input, and a guard that stops the pieces' HTTP client from
  switching off TLS verification for the process.
- What the owner registers (we create no accounts): an Intuit developer app (accounting scope, sandbox then production
  keys, an HTTPS redirect URI, privacy and EULA links, the security questionnaire) and a Microsoft Entra app (any
  organization and personal accounts, a web redirect URI, read-only delegated scopes `Files.Read`, `Files.Read.All`,
  `Sites.Read.All`, `offline_access`, `openid`, `email`, `profile`). Client secrets live on the platform, never in the app.
