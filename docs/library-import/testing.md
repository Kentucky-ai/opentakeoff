# Library import: how it is tested

What the Library drop box and the assembly builder are measured against, how, and the results. The numbers here come
from the runs listed at the end; rerun them to refresh this page.

## What "right" means

- **A wrong price is worse than a missing one.** Every row is one of: *right* (the price, unit and item match the label),
  *held* (it waits in "To check" with a reason, so the estimator decides), *missed* (not read), or *silently wrong* (in the
  Library unseen with a wrong price or unit). Precision is right ÷ (right + silently wrong). Recall is right ÷ labeled.
- Prices are compared per one unit: "$285 per C" and "$2.85 each" are the same price.
- A bid tabulation is labeled at the apparent low bidder. The app only prices a tab without asking when the tab prints
  its own total row; otherwise its rows wait for one "Lowest bidder assumed" answer.
- Lump sums are not Library items; they are counted apart.

## The corpus

Kept outside the repository (other people's documents). `scripts/library_corpus/` holds the manifests of the public
records and `fetch.py` to download them; the golden labels and the self-made and vendor slices stay out of the repo
because they name real companies or carry their prices.

| Slice | Files | Labeled | What it is |
| --- | --- | --- | --- |
| adversarial | 270 | 270 | Generated hostile files: rotated and multi-page PDFs, merged cells, hidden rows, formula injection, money written every odd way, broken files |
| degraded, degraded2 | 1,859 | 1,859 | Real documents printed and scanned: skew, fax, faded, photographed, two-up, low resolution |
| dot, dot2 | 481 | 150 | Public agencies' bid tabulations and unit-price histories |
| divisions | 269 | 77 | Public bid tabs and price records chosen per CSI division |
| vertical, vertical2 | 506 | 203 | Building-trade bids, schedules of values, JOC proposals, labor rates |
| vendor, vendor2 | 387 | 103 | Supplier quotes, invoices, price books, contract price sheets, QuickBooks, Sage, PlanSwift, STACK and other exports |
| round4 | 106 | 70 | Spreadsheets, CSV exports and scanned tabs for thin divisions (hand-checked labels) |
| folders, folders2 | 359 | 24 companies | Whole company folders (price lists, quotes, invoices, QuickBooks, old bids, junk) with the assemblies they build |
| folders3 | 248 | 24 companies | Company folders for divisions 03 to 33 (development set for assemblies) |
| holdout | 230 | 20 companies | Built blind to the app's rules (now used for development) |
| holdout2 | 265 | 24 companies | Built blind to the app's code; scored once blind, then used for development |
| holdout3 | 251 | 24 companies | Built blind after holdout2 was spent: other wording, scans with skew, vendor catalogs, sub quotes |
| holdout4 | 258 | 24 companies | Built blind after holdout3: supplier shorthand headers (DESCR, UM, NET $), fixed-width quotes, sideways faxes |

Labels were checked by arithmetic where documents print extensions. Auto-labeled bid tabs whose own printed total row
named a different low bidder were relabeled from that row (logged in each label's `label_fixes`). Three of those
relabels had taken the engineer's estimate for the first bidder and were undone (`label_fixes_undone`); two tabs whose
labels summed a partial read were relabeled from the printed total, every price checked as quantity × price = printed
extension. Four labels whose bidder could not be checked are reported apart as *label-unverified*.

## Results

Runs of 2026-12-10 on the branch's code. Every file is read the way the drop box reads it, in its own process with a
time limit; no file crashed or hung.

### Reading prices

Eight slices, 1,000 files (vendor, vendor2, round4, vertical, divisions, adversarial, dot, dot2):

| | Result |
| --- | --- |
| Precision (right ÷ right + silently wrong) | 95.6 % |
| Recall, imported without a question | 34.9 % |
| Recall, counting rows held in "To check" | 58.5 % |
| Silently wrong rows | 159, of which 91 are on public bid tabs |

By document type:

| Type | Files | Precision | Recall | Recall with held rows | Silently wrong |
| --- | --- | --- | --- | --- | --- |
| Bid tabulation | 287 | 84.2 | 18.9 | 45.0 | 175 |
| Adversarial (generated) | 270 | 99.6 | 49.7 | 76.7 | 6 |
| Supplier price sheet | 31 | 88.1 | 28.2 | 39.6 | 28 |
| Quote | 27 | 75.0 | 28.7 | 30.9 | 9 |
| Cost catalog | 24 | 100.0 | 19.9 | 20.6 | 0 |
| Old bid (the company's own) | 15 | 94.6 | 81.3 | 88.1 | 26 |
| QuickBooks items | 3 | 100.0 | 87.9 | 100.0 | 0 |

By format: Word 100 % precision, CSV 99.7, Excel 99.1, scanned PDF 97.0 (most scanned rows are held: no printed total
confirms them), text PDF 90.0. Vendor slices alone: 95.9 % and 94.6 %.

Bid tabs carry most of what is left. Rows are taken at the low bidder, so a tab whose bidder columns are misread puts a
whole column of wrong prices in. Since this run, three causes were fixed: an engineer's estimate named over two
heading lines was read as a bidder, the last alternate's total chose the bidder instead of the base bid's, and bid tabs
kept as spreadsheets took the first bidder's column. Two tabs (Gilroy, both Morgan Hill) went from mostly wrong to all
right.

### Assemblies from a company's own prices

Each company folder is dropped whole and accepted; the assemblies the app proposes are compared with what an estimator
built by hand from the same files. *Found*: a proposal of the same measure shares at least half the expected parts.
*Bound*: an expected part is bound to the item the estimator chose. *Quantity*: within 15 % of the estimator's quantity
per unit of measure.

| Set | Companies | Assemblies found | Parts bound | Quantities within 15 % |
| --- | --- | --- | --- | --- |
| holdout4 (blind when built; first run 42 / 170 / 91, then used to find the fixes below) | 24 | 49 / 96 | 213 / 605 | 113 / 213 |
| holdout3 (blind when built; first run 48 / 207 / 129) | 24 | 64 / 96 | 276 / 619 | 167 / 276 |
| holdout2 (blind when built; first run 41 / 195 / 105) | 24 | 74 / 96 | 362 / 644 | 199 / 362 |
| holdout | 20 | 50 / 80 | 225 / 515 | 134 / 225 |
| folders3 (development) | 24 | 80 / 83 | 263 / 294 | 228 / 263 |
| folders2 (development) | 24 | 46 / 46 | 121 / 131 | 104 / 121 |

On a set the app has never seen, about half of what an estimator builds is proposed on the first run (holdout4: 42 of
96); each blind set then showed what to fix, and the fixes were checked on every set. What is missed, on holdout3:

- No recipe recognizes the main item (16 of 96): preventive maintenance, LED retrofits, blown attic insulation, prep
  tables, some roof and ceiling systems named only by their parts.
- A recipe is proposed but too thin or binds other parts than the estimator chose (21).
- The same work measured another way (7): a receptacle per each against a branch circuit per foot, a column per each
  against steel per foot.

Quantity misses are mostly estimating judgment (studs at ends and corners, waste allowances, coverage per bag), and
the rule beside each part says what was assumed so the estimator can change it.

## Setup with AI (2026-12-10)

The company picks its trades, ticks the assemblies it prices, and the model builds each one from the company's own
items (`backend/library_setup.py`, `backend/library_build_ai.py`). The model only points at items on the company's list;
prices come from the list; quantities come from the recipe's rules and the company's defaults, and a quantity the model
gives is a draft to check. Measured with GLM-5.4 on the four holdout sets
(`scripts/library_setup_benchmark.py`, the setup ticked as an estimator would from each assembly's name):

| Set | Assemblies found | Parts bound | Quantities within 15 % |
| --- | --- | --- | --- |
| holdout4 | 78 / 96 | 377 / 605 | 169 / 377 |
| holdout3 | 84 / 96 | 425 / 619 | 241 / 425 |
| holdout2 | 87 / 96 | 460 / 644 | 252 / 460 |
| holdout | 73 / 80 | 402 / 515 | 224 / 402 |
| All, with AI | 322 / 368 (88 %) | 1,664 / 2,383 (70 %) | 886 / 1,664 (53 %) |
| All, rules alone | 237 / 368 (64 %) | 1,076 / 2,383 (45 %) | about 58 % |

Models compared on holdout4 (each told which assembly to build, free-form): GLM-5.4 94 % found / 76 % parts;
DeepSeek V4.1 Flash 90 % / 71 %; gpt-oss-120b 80 % / 58 %. Without being told what the company builds, the model found
no more than the rules (64 %): the gain comes from ticking the assemblies.

Trade sorting of the holdout companies' lines in the app (1,784 labeled lines):

| | Right | Left blank |
| --- | --- | --- |
| Rules | 67.7 % | 10.3 % |
| Rules + the trades picked in setup | 84.4 % | 6.7 % |
| + AI for the lines the rules leave open | 87.6 % | 0 % |

Quantities do not improve with a model (every model measured 55 to 59 % within 15 %): they follow each company's own
habits, which the estimating defaults in setup carry.

Timed through the API (`scripts/library_setup_timed_run.py`), empty Library to saved assemblies and conditions, five
holdout4 companies (9 to 12 files, 29 to 40 lines, 4 assemblies each): 8.5 to 14.4 seconds of machine time (upload 1 to
8 s, read and sort under 1 s, AI sort 1 to 2 s, AI build 2 to 6 s). The person's part is the rows held for a look
(3 to 17 here) and the AI-picked parts to confirm (9 to 31).

## The whole library and setup, on a new blind slice (2026-12-10, later)

**holdout5** is 22 fictional companies, at least two in every division group (01-02, 03-04, 05-06, 07, 08, 09, 10-14,
21-23, 26-28, 31-33). It has 239 files, 85 hand-built assemblies and 484 parts, and old estimate breakdowns behind 11
assemblies. It was written blind. While fixing how estimates are read, its estimate files and item list were looked at,
so its estimate figures are no longer fully blind. holdout4 (24 companies) was not used for these fixes and is the check.

### The cost library (no AI)

`scripts/library_whole_benchmark.py` drops each company's files and scores four things against the answer key: every
item with its current price, labor rates, markups, and anything that got in that is not an item.

| | holdout5 before | holdout5 after | holdout4 before | holdout4 after |
| --- | --- | --- | --- | --- |
| Items in the Library | 100 % | 100 % | 100 % | 100 % |
| Prices right (within 2 %) | 67 % | **91 %** | 73 % | **86 %** |
| Labor rates right | 0 % | **98 %** | 62 % | **97 %** |
| Markups right | 100 % | 100 % | 100 % | 100 % |
| Not items that got in | 125 | **53** | 129 | **61** |
| Rows held for a person | 185 | **21** | 192 | **55** |

What changed:

- **Invoice line totals.** An invoice line's total is never taken as its price. On any line, a quantity times a price
  that equals the line's last number gives the price, whatever the layout. That includes quantity-first lines on scans
  and a scan's column rule read as a 1.
- **Scans.** Dates are read when a 1 was scanned as an l. Item names lose row numbers, catalog numbers, column rules
  and stray marks, and an O scanned as a zero is put back.
- **Item names.** A separate Size column is part of the item's name, so two sizes stay two items. A name cut short in
  one file joins its full name in another.
- **Labor.** Hourly trade rates are labor, even when written without a dollar sign ("Roofer labor HR 87.89"). An
  hourly machine with its operator is equipment.
- **Checks.** A price far from what the company's other files say for the same item is held, never filed.
- **Asking less.** These are settled without a question:
  - a scanned line whose own arithmetic, or another file, confirms it;
  - a unit written in the name ("500FT RL", "4 gal pail");
  - an old bid's lump sums. They are left out, with the reason shown and the choice to bring one in.

### Assemblies

The setup build now runs in three stages:

1. **Stage A, no AI.** It uses, in order: the company's old estimates; assemblies it saved before; and parts that
   exactly one of its items answers word for word.
2. **Stage B, the AI.** It chooses the open parts from short lists of the company's own items. It says amounts in plain
   terms, and code turns them into boxes, rolls, pails, C/M, MSF, CWT and MBF.
3. **Stage C, a checker.** It grades every part. Only what passes every check is priced; AI-added parts and AI
   quantities wait, prefilled, for the person.

The person then answers a few setup questions (which of two fitting items, a rate that changes a part) and finishes
each assembly by chat. Measured with `scripts/library_setup_benchmark.py` and the AI model the earlier runs used
(GLM-5.4):

| holdout5 | Result |
| --- | --- |
| Assemblies found | 94 % |
| Parts found | 73 % |
| Wrong item (another size or type) | 0.5 % |
| Quantities within 5 %, all parts | 51 % |
| Quantities within 5 %, assemblies from an old estimate | 98 % (57 of 58) |
| Parts priced without the person: right item and quantity | 88 % |

After one chat message per assembly, from a person stating what their assembly uses: 100 % of assemblies found, 95 %
of parts found, 93 % of quantities within 5 %, and cost per unit within 10 % on 78 % of assemblies. The simulated
person stated the answer key's own figures, so this shows the chat carrying out instructions, not what a real person
types.

Answering every setup question from the answer key (the most asking can do) moved quantities within 5 % from 48 % to
57 % on holdout1-4. It did not move parts found.

**Time.** 40 assemblies built in 35 seconds with the live model and no cached answers, against a target of 60. Reading
the company's 11 files took 7 seconds.

**Not done yet:** a test on real companies' files; the free setup route on the platform (built, not merged); and one
timed run through the real screens.

## Failure categories found and fixed

Each was found by the corpus or by estimators trying to break the import, fixed, and pinned by a test in
`backend/tests/test_library_drop.py`:

- Money: "EA 1,480.00" read as $480; "1.234,56" read as $1.00; prices with units beside them dropped.
- Per hundred / per thousand: quantities counted in C, a Per column, a "Price/C" header, QuickBooks units at the end of a
  description, Desktop .iif items.
- Sheets checked by their own math: extended dollars in a price column, Qty and Total only, parts priced apart
  (material, labor hours × rate, equipment, sub), Sage Estimating exports, cost databases with uncalculated totals.
- Dates: titles above the header, "effective" lines, year-named sheet tabs; the newest dated price wins in either drop order.
- Bid tabs: low bidder from the printed total; bidders printed in blocks; +/- estimate columns; the unit before the
  description; two-word units; average-price reports; landscape pages stored turned; several contracts in one file.
- Documents: price books (list prices held), contract sheets with list, discount and net, unruled quote lines proven
  by qty × price = total, JOC lines priced in labor, material and equipment.
- Exports: QuickBooks Online's short Products and Services list (its Type column no longer joins the name), QuickBooks
  Desktop's Item List (coded items take their description, units from U/M), vendor catalogs with List and Your Price
  (the net price is taken), sub quotes with a Scope item column, quotes of installed unit prices (a sub's prices).
- Bid tabs kept as spreadsheets (one Unit Price column per bidder), engineer's estimates named over two heading lines,
  base bid against alternates, the same pay item letter-spaced differently on two pages.
- Trades: a company's weak or tied lines take the trade its files show it works in; a clear leading trade in a file
  lends itself to lines with no trade words; piping parts of a sprinkler company are fire sprinkler.
- Assemblies: trade shorthand (HMD, HMF, SCWD, PORC, CER, LHT, DGA, CONN, CPLG, ELL), pack wording ("box of 12") never
  blocks a flooring product, fittings never stand in for pipe or conduit, old bid lines priced like a supplier's stay
  material, recipes that replace older ones keep their crew labor, waste is never counted twice.
- Never items: freight, surcharges, fees, subtotals, page headers; a sub's overhead, profit and tax are never the company's
  defaults; tax-included prices and $0 prices are held.

## Fuzz and limits

- Garbage bytes, truncated and mutated files, zip bombs, 250-sheet workbooks, 60,000-row sheets and 400-page blank scans
  are refused plainly or read within budget; none crash.
- Scans are read on the computer (open-source OCR) at about a minute per scanned file here; rows from scans without a
  printed total to confirm them are held.

## How to run

```bash
source /path/to/venv && cd backend && python -m pytest -q tests/test_library_drop.py
python scripts/library_corpus/fetch.py /path/to/library_corpus            # public-record documents
python scripts/library_import_accuracy.py --corpus /path/to/library_corpus --slices dot,dot2 --json out.json
python scripts/library_assembly_accuracy.py /path/to/library_corpus/holdout2 --json asm.json
python scripts/library_whole_benchmark.py /path/to/library_corpus/holdout5 --json whole.json   # prices, labor, markups, junk
OTP_BENCH_MODEL_URL=<openai-compatible endpoint> OTP_BENCH_MODEL=<model> \
    python scripts/library_setup_benchmark.py /path/to/library_corpus/holdout5 --json setup.json # setup build, by division group
node e2e/library-drop.mjs                                                  # against a running app
```
