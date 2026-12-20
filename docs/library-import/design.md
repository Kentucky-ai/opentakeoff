# Library import: design

Research: [research.md](research.md). This page is the plan for what is built on `claude/library-import`.

## What the estimator sees

### 1. The drop box (Library › Prices & items)

The top of **Cost items** and of **Price lists & imports** is one drop box: "Drop everything with your prices in it".
It takes any number of files at once: price sheets (XLSX, XLS, ODS, CSV), old bids and proposals (PDF, Word, Excel),
supplier quotes, invoices, scans and photos of them, QuickBooks exports, other estimating software's exports, and a
price pack a colleague shared. No questions are asked before reading.

While it reads, each file shows a line: its name, what the app decided it is ("Supplier quote", "Old bid", "Invoice",
"Price sheet, 3 tabs", "QuickBooks items"), and progress. When the reading is done the panel says, in one line:

> **Found 412 items across 6 trades. 9 need a look.**   [Accept]  [Cancel]

Below it, on the same page (no dialog, no steps):

- **Files**: one row per file with what was taken from it ("48 prices", "Markups, 3 labor rates, 12 exclusions",
  "Quantities only, no prices: import it into a project instead").
- **Need a look** (first, when any): each row says why in plain words ("Two prices on one line", "Read from a scan:
  check the numbers", "No unit", "Close to Drywall 5/8 Type X in your library: same item?") with the one or two fixes
  as buttons and the price editable in place.
- **Learned from your old bids**: markups (overhead, profit, bond, tax, contingency) with the line each came from,
  labor rates, inclusions and exclusions, terms, and the order of the proposal's sections. Each group has a check box
  ("Use these as my company defaults"), ticked when the company has not set its own yet.
- **Items by trade**: a table per trade (Drywall & framing 75, Electrical 28...), each row with name, unit, price, and
  where it came from ("Northfork Lumber quote, Nov 9"), and whether it is new, an update (old price shown) or the same.
- **Paid prices**: from invoices and QuickBooks purchases, "what you actually paid", which update the item's price when
  they are newer than the price it has.

**Accept** writes everything at once as one batch (one undo in Price lists & imports). Nothing is written before Accept.

### 2. Every price says where it came from and when

Every item gets a source: kind (price sheet, quote, invoice, old bid, accounting, typed on an estimate, colleague's
pack), a label ("Ridgeline Supply quote Q-48213"), and the date on the document (not the import date). The Library
table and the estimate show it as "Ridgeline Supply quote, Nov 2". A price older than the company's limit (default 180
days) or a quote past its "valid through" date is marked **Old price**; it still prices the estimate.

### 3. Pricing where the gap is (Estimate tab)

- The grid's header shows **82% priced** (lines priced / lines that need a price) next to the existing "N lines need you".
- A "Needs price" cell is typed in place, as today. New: the price is also saved to the Library by default (a check box
  in the cell's popover, remembered per person), so the next bid finds it. The source is "Typed on <project>", today.
- The cell offers up to three close Library items ("Gypsum board 5/8 Type X, $14.50/SHT = $0.45/SF") with the unit
  converted; one click uses it.
- Pasting a column of prices copied from Excel into a price cell fills that cell and the ones below it, in order.
- Labor lines get "Work out labor": one sentence ("My crew hangs 1,200 SF of board a day, 3 guys, $85 an hour
  loaded") gives the price per unit and shows the math (3 x 8 h x $85 = $2,040 a day / 1,200 SF = $1.70 per SF).
- The estimate is never blocked: partial prices total, and unpriced lines are listed, as today.

### 4. One person sets it up for the company

Importing changes the company Library, so it needs a company admin (the existing rule for Library writes). What reaches
everyone:

- **Hosted Team workspace**: the Library is already one shared store, so an accepted import is everyone's at once.
- **Desktop and self-hosted copies**: "Share with your company" in Price lists & imports saves a price pack
  (`.otprices`: items, labor, sources and dates, markups and wording). A colleague drops it in the same drop box; it is
  recognized and imported with every source and date kept. When the platform offers a company library store, the same
  pack is what is published; the client is behind a flag until then.

### 5. Assemblies and conditions from the company's own prices (every division)

After Accept, the drop offers **Make assemblies and conditions from these prices** (also **Build from your prices** on
the Library's Assemblies and Conditions sections). The builder lists, per trade, what can be built:

- **Assemblies** from about 30 app-owned recipes (`assembly_recipes.py`): partitions (studs, track, board by sides and
  layers, finish, insulation), ACT (tile, mains, cross tees, wall angle), resilient and carpet floors with adhesive and
  prep, wall base, tile with thinset and grout, paint (coats, coverage), wallcovering, door openings (door, frame,
  hinges, lockset, closer, stop), storefront, slab on grade (concrete by depth, mesh, vapor barrier, finish, edge form),
  continuous footings (concrete, bars, forms), CMU walls (block, mortar, vertical bar, joint reinforcement), membrane and
  shingle roofs, batt insulation, siding with wrap, electrical devices (device, box, plate, wire), conduit runs (conduit,
  wire by conductors, connectors, couplings, straps), light fixtures, fire alarm devices, sprinkler heads (head, branch
  pipe, drop), plumbing fixtures (fixture, carrier, supply, trap, rough-in), pipe runs (pipe, hangers, insulation), air
  devices with flex, duct runs, asphalt paving on aggregate base, curb, sidewalk, specialties.
- Each component is **bound to the company's own item** by name, size and unit (5/8 is never 1/2; a 1" fitting never
  serves 2" pipe), and its **labor rides along** through the item's labor twin. A part with no matching item is listed as
  "needs an item" and adds nothing; a part with no price makes the assembly "Needs prices"; nothing is made up.
- Every quantity rule is visible with its **parameters** (stud spacing, sides, layers, wall height, slab depth, coats,
  coverage, hanger spacing, wire run), marked **read from your file** when an item or bid line stated it ("@16 OC",
  "x2", "4in slab") or **assumed**, and editable before saving.
- **From old bids and other products' exports**: an assembly-like priced line ("Partition Type A 3-5/8 @16 OC 5/8 GWB
  x2 — $21.40/LF") becomes an assembly with those sizes and parameters, and the builder shows the bid's price beside what
  the parts cost today ("Your bid: $21.40/LF, 32 % under these parts").
- **Conditions**: one per saved assembly (priced by it; a linear one carries its wall height), plus one per remaining
  priced item (`condition_library.suggest_from_items`, which now reads the item's own trade).

Saved assemblies are ordinary company assemblies (`company_library` templates, now up to 1,000) and conditions are
ordinary company conditions; re-saving updates by name.

## How a file is read (zero model calls for almost everything)

```
upload (existing chunked intake)  ->  sort (library_sort)  ->  read by kind  ->  sort rows into trades  ->  match to
your Library and your conditions  ->  one drop record  ->  Accept: one batch commit
```

1. **Upload**: the existing chunked company-file upload (`/api/library/intake/chunks`, 100 MB per file).
2. **Sort** (`library_sort.sort_file`): rules over the file name, sheet headers and the first page's text, in this order:
   colleague's price pack, QuickBooks items, QuickBooks purchases report, quantities-only takeoff export, labor rate
   sheet, invoice, supplier quote, old bid or proposal, cost catalog, price sheet. Each answer carries the words that
   decided it, shown on hover.
3. **Read**:
   - price sheets, catalogs, QuickBooks items, priced markup lists: every sheet that reads as a price table goes through
     the existing staging reader (`costbook.preview`) with its suggested columns, so all existing protections apply
     (subtotal rows left out, split material and labor, per-SF in the price cell, header units, OCR flags). Known
     exports get fixed column choices (QuickBooks: Purchase Cost before Sales Price).
   - labor rate sheets: the same reader for labor classes (crew-day rates convert after a look).
   - quotes and invoices: the document reader (text layer, then the free hosted reader, then on-device OCR) for the
     lines; a header reader for vendor, number, date and "valid through"; per-hundred and per-thousand units divided out.
   - old bids (PDF, Word, Excel, scans): the existing proposal reader (`setup_import`) extended with profit, overhead,
     bond and labor rates; unit-price lines become items; lump sums stay out (job-specific) and are counted.
   - QuickBooks purchases report: vendor groups and lines into paid prices.
4. **Trades** (`library_sort.trade_for`): app-owned words and abbreviations per trade from the trade catalog (no CSI
   lists), then the sheet name, then the file's main trade.
5. **Match** (`library_match`): names are normalized (abbreviations expanded, sizes like 5/8, 3-5/8, 20 ga and 4x12 read
   as attributes), scored by character trigrams and shared words, and refused when attributes conflict (5/8 is never
   1/2). Units are compared through `library_units` (SF, SY, SQ; LF; EA; CY, CF; per-hundred and per-thousand; sheets to
   SF by size). An exact or near-certain match updates the item; a close one is a "Need a look" row.
6. **Across files**: the same item in two files keeps the newest-dated price; the older one is shown as history.

### Where the model comes in

Only for a file or lines the rules could not read: a document classified but with no readable lines, a free-form
quote written as sentences, lines the OCR flagged and could not resolve. The drop shows "2 files need AI to read" with
the estimated cost and a button. Then:

- Only the unread text goes (never the whole workbook), at most 12,000 characters per call, batched per file.
- The app's extraction task tier (the smallest that answers a forced tool call) answers one tool schema of rows.
- Answers are cached by the content hash, so the same file never pays twice.
- Each company has a daily cap (default 25 documents, `OTP_IMPORT_AI_DAILY_DOCS`); past it the rows wait for the person.
- Every call is logged with kind `library_import` (`ai_log`), so cost per import is measured, and the drop shows the
  calls and dollars it used.
- Signed out, the button answers with the existing paid-feature sign-in prompt (402 `paid_feature_locked`): the rows
  stay in "Need a look"; nothing degrades silently.

## Data model

Additions to a cost item (`costbook.FIELDS`):

| Field | Meaning |
|---|---|
| `trade` | Trade catalog id (`drywall`, `electrical`...), blank when unknown |
| `source` | `{kind, label, vendor, ref, as_of, valid_until, doc}`: where the current price came from. `kind` is one of `list`, `quote`, `invoice`, `bid`, `accounting`, `catalog`, `estimate`, `crew`, `pack`, `manual`. `as_of` is the document's date |

`price_updated_at` keeps its meaning (when the number changed in the Library). The age of a price is `source.as_of`,
else `price_updated_at`. Old: older than `settings.price_stale_days` (default 180) or past `valid_until`.

New files under the Library folder:

| File | What |
|---|---|
| `library/drops/<id>/drop.json` | One drop: files, sort result, candidate rows, learned values, paid prices, totals, AI use |
| `library/price_paid.jsonl` | Paid prices from invoices and accounting (item, vendor, date, unit price, quantity, document) |
| `library/learned.json` | What old bids taught (markups, labor rates, wording), with the document each came from |
| `library/import_ai/<sha>.json` | Cached model answers |

The commit reuses the costbook's staged-import record (`costbook_imports/<id>/preview.json`), so history, batches and
roll back work unchanged (`costbook.stage_rows` builds that record from rows that are already normalized).

## API

All under the signed-in session. Writes need a company admin (`library_api._admin`).

| Method and path | Body | Answer |
|---|---|---|
| `POST /api/library/drop` | `{intake_ids: [...]}` (from the existing chunk upload) | `{id, status: "reading"}` |
| `GET /api/library/drop/{id}` | | the drop (below) |
| `POST /api/library/drop/{id}/rows` | `{changes: [{key, action?: "keep"\|"skip"\|"new"\|"use", item_id?, unit_cost?, unit?, name?, trade?}]}` | the drop |
| `POST /api/library/drop/{id}/learned` | `{use: {markups: bool, labor: bool, wording: bool, outline: bool}}` | the drop |
| `POST /api/library/drop/{id}/read-with-ai` | `{files?: [file index]}` | the drop, or 402 `paid_feature_locked` |
| `POST /api/library/drop/{id}/accept` | | `{batches: [preview ids], added, updated, labor, settings: [keys], paid}` |
| `POST /api/library/drop/{id}/undo` | | `{undone: true}` |
| `GET /api/library/drops` | | recent drops |
| `GET /api/library/price-pack` | | the `.otprices` file |
| `POST /api/library/labor-sentence` | `{text}` | `{ok, per_unit, unit, hours_per_unit, crew, hours_per_day, rate, units_per_day, basis, math: [lines], missing: [what]}` |
| `POST /api/library/remember-price` | `{name, unit, unit_cost, category, trade?, project_id?, item_id?, label?}` | `{item}` |
| `GET /api/library/build` | `?drop_id=&trades=` | `{assemblies: [proposal], conditions: [suggestion], trades}` |
| `POST /api/library/build` | `{picks: [{assembly_id, params?, name?} \| {item_id}]}` | `{saved, conditions, errors}` |
| `GET /api/library/similar` | `?name=&unit=&category=&limit=3` | `{items: [{id, name, unit, unit_cost, converted_cost, converted_unit, why, source, as_of, old}]}` |

The drop:

```
{id, status: reading|ready|accepted|undone|failed, created_at, by,
 files: [{index, name, size, kind, kind_label, because, status: waiting|reading|read|failed, note, counts{items, labor,
          learned, paid, lump_sums, left_out}, vendor, doc_date, ref, error, ai: {needed, done}}],
 rows: [{key, file, sheet, row, name, unit, unit_cost, category, code, trade, vendor, waste, hours_per_unit,
         source{...}, state: new|update|same|skip, before{unit_cost, unit, source}, match{item_id, name, score, how},
         look: [{why, text, fixes: [...]}], dupes: [other file names]}],
 labor: [{key, name, base_wage, burden_pct, fringe, loaded, source}],
 learned: {markups: [{key, label, value, evidence, file}], labor_rates: [...], inclusions, exclusions, terms, warranty,
           outline: [section titles], valid_days, use: {...}},
 paid: [{name, vendor, date, unit, unit_price, qty, ref, file, item_key}],
 totals: {items, trades, by_trade: [{trade, label, items}], need_look, new, update, same, labor, paid, files},
 ai: {calls, usd, files_needing, cap_left}}
```

## What is free and what is paid

| | |
|---|---|
| Free, no card | The drop box and everything rules read (all formats above), the free hosted reader for scans (existing per-company page limit) and on-device OCR, learning from old bids, matching, units, labor in a sentence, inline estimate pricing, price sources and ages, price packs, QuickBooks and Excel exports |
| Free with a Kentucky AI sign-in, capped per company per day | AI reading of the leftovers (logged as `library_import` so the platform can carry it) |
| Paid (what comes after) | AI takeoff, keeping prices current from supplier quotes automatically, sending the bid, a hosted Team workspace |

## QuickBooks and Excel 365 connectors (behind a flag)

`OTP_CONNECT_PIECES=1` turns on "Connect QuickBooks" and "Pick from Microsoft 365" next to the drop box.

- `mcp/scripts/pieces_cli.mjs` runs one allowed action of the Activepieces QuickBooks or Microsoft Excel 365 piece per
  call: JSON on standard input (action, token, arguments), JSON on standard output. It refuses any host other than the
  Intuit and Microsoft Graph hosts, blocks the pieces' attempt to switch off TLS checks, and keeps error bodies out of
  the log.
- `backend/accounting_connect.py` calls it: QuickBooks items (`select * from Item`) and bills
  (`select * from Bill where TxnDate >= ...`) become a drop of kind "QuickBooks (connected)"; a picked workbook is
  downloaded and dropped like a file.
- OAuth runs on the Kentucky AI platform (it holds the client secrets) the way mailbox sign-in already does; tokens are
  kept sealed on the computer (`sealed_store`). Until the owner registers the apps, the flag stays off and QuickBooks
  exports dropped as files do the job.

The owner's checklist is in [research.md](research.md#quickbooks-and-excel-365-owners-choice-activepieces-pieces).

## Tests and measures

- `backend/tests/fixtures/library_import/`: 17 fictional files with a truth file each (price sheets with title blocks,
  merged headers, section rows; a legacy XLS; CSVs with preambles; three old bids: typed PDF, Word, scanned PDF; a
  lumber quote; an electrical invoice; QuickBooks items and a purchases report; PlanSwift, Bluebeam, JobTread exports;
  a labor sheet).
- `backend/tests/test_library_drop.py`: sorting, reading, trades, matching, units, labor sentences, accept and undo,
  the AI step (scripted answers), the paid prompt when signed out.
- `scripts/library_import_accuracy.py`: runs the corpus through the pipeline and prints per-file items found, right,
  wrong and missed, seconds per file and model calls and dollars.
- `e2e/library-drop.mjs`: drives the Library and the Estimate tab in a browser and saves a screenshot of each step.
