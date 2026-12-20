# Revisions, addenda and drawing compare in OpenTakeoff: research synthesis and build plan

**Date:** 2026-12-09. **Repo state audited:** `origin/main` at `c3adf30` (the 14 known problems were first seen on `5b0303f1`, which is not in this clone; every verdict below was re-checked at `c3adf30`).
**Fact-check:** 2026-12-09, after drafting. 46 external claims checked against 45 cited pages (43 confirmed, two of them only through a search summary because the page answered 403; 2 STACK pages blocked and marked unverifiable): 6 claims softened or corrected, 0 removed, every `file:line` in sections 3-7 re-resolved against `c3adf30` (7 corrected), every screenshot path checked (all exist), and four missing topics added (§3.7-3.10). The log is section 10.
**Inputs:** 12 desk research tracks (D01-D12), 9 hands-on scenario runs (H01-H09; H09 left `bugs.json` and `timings.jsonl` but no `REPORT.md`), a consolidated bug list (`BUGS.md`, 64 bugs) and 30 checked screenshots (`shots/`, captions in `shots/index.json`).

**Companion files.** The deduplicated bug list with full repro steps is [`REVISIONS_ADDENDA_BUGS.md`](REVISIONS_ADDENDA_BUGS.md). The 30 screenshots cited as `shots/NN-...` are not committed (they are captures from a hands-on run on fictional fixtures); they are in the published research page.

**How to read the evidence labels**

| Label | Meaning |
|---|---|
| **Measured** | Seen by a scenario agent driving the real app with Playwright, or timed by it. Strongest evidence. |
| **Code** | Read in the repository at `c3adf30` with a `file:line`. Causes marked "(confirmed)" in `BUGS.md` were re-opened by the consolidator; I spot-checked the five most consequential ones again for this report (`AddendaPanel.jsx:75,97`, `change_orders.py:315`, `main.py:20262`, `addenda.py:249-256`, `os_reading.py:502-505`). |
| **Verified** | A desk agent read the cited external page itself. |
| **Reported** | From a search summary, a review-site snippet, vendor marketing, or a page that could not be opened. |
| **Opinion** | My recommendation or inference. Every recommendation is opinion; the evidence it rests on is cited next to it. |

**Contradiction rule.** Where sources disagree I say so and resolve it in this order: hands-on observation, then code reading, then older notes and desk claims. External citations use `[S#]`, resolved in section 9.

---

## 1. Executive summary

### 1.1 The problem

Construction bids are priced against documents that keep changing until bid day. An addendum (pre-award) or a revision, ASI, bulletin or change order (post-award) re-issues some sheets, changes spec sections, moves dates and answers bidder questions. The estimator has to answer four questions fast: **which of my sheets changed, what exactly changed on them, what does it do to my quantities and price, and have I formally acknowledged it**. Contractually, addenda are "written or graphic instruments ... which, by additions, deletions, clarifications, or corrections, modify or interpret the Bidding Documents" (AIA A701 §1.3, Verified [S131]), and a bidder "shall acknowledge their receipt in the Bid" (§3.4.4, Verified via owner redline [S132]). In public bidding a missing acknowledgement of a material amendment makes a bid nonresponsive (FAR 14.405(d) and GAO B-233986, Verified [S137][S138]).

The market splits into three groups (section 2):

- **Overlay tools** (Bluebeam, On-Screen Takeoff, PlanSwift, STACK, Kreo, Togal, Countfire, Procore, Autodesk Build, PlanGrid, Fieldwire). All show a red/blue (or red/green) overlay with grey or black for unchanged linework and a manual or semi-automatic alignment. **None of them documents re-measuring carried takeoff against the new linework.** Bluebeam copies markups unchanged and leaves the estimator to drag grips (Verified [S3][S14][S15]); OST and ConstructConnect keep takeoff in page coordinates while the image underneath changes (Verified [S43]); STACK "moves" all measurements in one go (Verified [S65]).
- **Document-control platforms** (Procore, Autodesk Build, PlanGrid, Fieldwire). They solve sheet identity well: OCR the title block on upload, show a review grid, flag "this becomes a new version of X" before anything joins the live set, and carry markups by sheet number (Verified [S82][S83][S91][S96][S99]). They have no quantities and no money.
- **AI change-detection agents** (Trunk Tools TrunkReview, Nomic, Datagrid, Mebbian, Beam AI's addendum service). They sell written, prioritised change lists, sometimes "changes to the totals", but are cloud services, often alpha or service-backed, and none publishes an accuracy benchmark (Verified/Reported [S111][S116][S117][S119][S120]).

Estimator voice (D06, mostly Bluebeam Community threads read in full) ranks the pains as: sheet matching breaks when page order, count or numbering changes; carrying takeoff to the new sheet ("Tada, the Architect updates the drawing", Verified [S34]); alignment by trial and error; scale changes between issues; and compare output that is noisy or does not say *what* changed ("we only see the cloud and sometimes it's not easy to tell what is the difference", Verified [S25]).

### 1.2 Where OpenTakeoff stands today (hands-on verdict)

On paper OpenTakeoff already has more than any competitor in this space: an addendum record with kinds and dates, sheet lineage by page, a vector and raster compare with numbered change regions linked to the takeoffs they cross, cross-fade and two-point alignment, a slip-sheet carry with review of crossing takeoffs, a Delta ledger, automatic "Before Addendum N" snapshots, a "Change since Addendum N" estimate diff, change orders priced at frozen bid rates, and agent tools (`compare_sheets`, `record_addendum`). It is free and local. No competitor surveyed combines those.

In practice, driven end to end as a free user, **the flow is not yet trustworthy** (Measured, nine scenarios, `BUGS.md`):

- **64 distinct bugs: 1 critical, 15 high, 25 medium, 23 low.** None of the 14 known problems is fixed on `c3adf30`: 12 reproduce (problem 11 only intermittently, and problem 4's unlabeled-icon part only below about 1450 px) and 2 only partly (6 and 13); see the table in §5.3.
- The single **critical** bug is in money: after award, "Change since Addendum N > Create change order" bills an addendum the awarded bid already contains (CO-001 approved at **-$616.62** on a **$7,600** award that already included the change; B01).
- The free tier **never uses sheet numbers in the addenda flow**, although the free open-source reader has read them within about 2 s. Every pairing is by thumbnail; a 15-sheet re-issue needed 15 hand pairings (B02, H09).
- **Recording an addendum silently acknowledges it on the proposal**, and the acknowledgement survives deleting the record (B07). This is the legal line on the bid form.
- **Carry keeps the old geometry** (rooms 104/105 stay 320/320 SF where the truth is 416/224; the ledger reads 320 -> 320; B04), produces **false double counts labelled "AI draft"** though no AI ran (B20), and in chains or on scans stores the new sheet's scale unconfirmed so the estimate refuses to sync with a 422 that blames "an agent" (B03).
- **Compare is noisy**: one revision cloud becomes 352, 940 or 231 "added lines"; a false "sheets may be misaligned" appears at offset 0,0 on Addendum 2, Revision 2 and all 15 large-set sheets; a moved wall is labelled "text added: '1'" (B17).
- **Documents > Plan set never marks or hides superseded sheets** ("Plan set 18" for a 7-sheet current set, three identical A2.1 cards; B06), the addendum file joins the plan set before it is recorded (B25), and nothing prompts when an upload re-issues existing sheet numbers (B26).

What works well (Measured): recording is fast (0.13-1.0 s), lineage is correct when records are added in order (H04: rev 1/2/3/4 with a common root), the compare "earlier" picker offers the whole chain, deleting the newest record undoes a carry byte for byte (H05), alignment by two points recovered a 0.85° / 1.5 % scan distortion to 0.82° / 0.9857 (H03), carried geometry on a correctly aligned scan landed within 1 pt of truth (H03), takeoff-driven change orders from Purchasing correctly compute $0 against the awarded bid (H06), the proposal PDF totals were exact ($7,600.00; H06), and the compare API runs in 0.65-0.9 s per sheet pair on the 60-sheet set (H09).

**Bottom line (Opinion).** The gap is not features; it is **sheet identity, honesty and money correctness**. Fix those and OpenTakeoff can credibly say what no competitor can: "see exactly what changed and what it costs, in seconds, on your machine, free".

### 1.3 The ten most important recommendations

Ranked by risk removed per day of work. Section 6 has effort, files and acceptance tests for each.

1. **Stop the money and legal errors now (Phase 0).** Refuse or re-baseline "Create change order" when the frozen bid postdates the addendum's baseline (B01); stop auto-acknowledging on record, drop the acknowledgement on delete, key acknowledgements by record id instead of substring (B07; `main.py:20262`, `addenda.py:249-256`). Evidence: A701 §3.4.4, FAR 14.405, GAO B-233986 [S132][S137][S138]; H06 CO-001.
2. **Use the free sheet numbers everywhere in the addenda flow.** Fall back to `os_reading.sheet_numbers()` in `addenda.file_pages`, `revision_api._pages`, link targets, the send gate and the agent tools; offer equal-number pairs as free "suggested · sheet number" rows the user confirms (B02, B34; known problems 3 and 14). AGENTS.md lists sheet numbers as free; every incumbent pairs by sheet number on upload [S83][S91][S96][S99].
3. **Make uploads revision-aware.** Stage addendum files outside the plan set until recorded; on any plan upload, compare the free-read sheet numbers against the live set and ask "7 sheets re-issue A0.1, A1.1 ... Record as Addendum 2?" (B25, B26). Pattern: Procore Review and Confirm, Fieldwire's blocking conflict banner, Bluebeam Sets' "next revision by sheet number" [S83][S99][S9].
4. **Show revision state where sheets are listed.** Merge page lineage into `plan_index` `superseded_by`; show only current sheets in the Plan set with a "Rev N · Addendum N" badge and a folded "Superseded (n)" group; put Compare on both sheets, on the addendum record and in the picker (B06, B45, B50; known problems 4 and 6). Users ask for exactly this ([S27]).
5. **Make compare honest.** Classify revision clouds and delta tags at the PDF-path level before matching, take them out of counts, report linework change by length, and say "may be misaligned" only on measured alignment evidence (B17, B18; D09's reproduction: 1,471 of 1,484 incoming chords from one cloud).
6. **Make carry honest before making it clever.** Confirm the scale when a person runs the carry at scale 1 (B03); carry through chains (B05); exclude a pending suggestion from double-count pairing with its own original and stop calling it "AI draft" (B20); recompute quantities instead of copying `computed`; give each carried item an explicit fit state (moved / needs re-measure / lost). Then add the free re-fit (edge offset plus One-click flood cross-check) as the differentiator (B04).
7. **Turn "Change since" into a per-addendum price-impact ledger.** Closed window (before snapshot to "Mark priced" snapshot), seeded baseline when the estimate is empty, rounded quantities with units, translated headers, counts that match rows, attribution to sheets, and a G701-style block on change orders (B21-B24; D08 design).
8. **Record what addenda actually contain.** Allow narrative-only, spec-only and dates-only records; add items (drawing / spec section / bid form / Q&A / date) with "priced / acknowledged" state and a bid-day checklist that blocks on unacknowledged or missing addendum numbers (D07: two of four real public addenda had no drawings at all [S141][S143]).
9. **Give agents the same truth as the UI.** `compare_sheets` must return region text changes, sheet numbers, after-quantities and lineage-aware pairing, and must refuse ambiguous sheet numbers (B16, B39, B40, B63). The MCP route is how a free user with their own AI subscription gets AI help.
10. **Teach and test it.** Add an "Addendum in" Foreman mission (and show the guide to signed-out users or say why not), and put a fixed `e2e/free-addenda.mjs` plus a large-set variant into CI (B26, B46). Today the e2e suite is not in CI and its selector rotted unnoticed (D11).


---

## 2. Competitors

### 2.1 Matrix

Legend: **Y** documented and Verified; **y** Reported or vendor claim only; **-** not offered or not found; **n/a** outside the product's scope. "Clouds" means the compare output adds cloud or region markups (not that it reads the architect's clouds; no product was found that reads them as data, D10).

| Product | Overlay | Compare with clouds/regions | Auto sheet match / slip sheet | Carry takeoff to revision | Re-fit geometry | Change list / report | Priced delta / COs | Addenda notifications | AI change detection | Tier / price |
|---|---|---|---|---|---|---|---|---|---|---|
| Bluebeam Revu 21 | Y, colour layers, Auto Align since 21.1 [S1][S7] | Y, raster grid diff writes `_Diff` PDF with orange clouds [S2] | Y, Batch Slip Sheet by file/page, page label, page region or manual; Sets tag next revision by sheet number [S5][S9] | Y, markups copied as objects, values rescaled to destination scale [S3][S13] | - (grips by hand) [S15] | Y, slip-sheet PDF/CSV report; Markups List [S5] | - (Quantity Link to Excel, re-point by hand) [S14][S15] | - | Auto Align branded "Bluebeam AI" [S7] | Compare/Overlay Core $330; Batch Slip Sheet Complete $440 (per user/yr) [S12] |
| Bluebeam Max | as Revu | Smart Overlay: % match per sheet, by discipline, red/green [S10] | Y, reads title blocks, same discipline only [S11] | as Revu | - | per-sheet score only | - | - | Y (Preview, cloud) [S8][S11] | $590/user/yr intro [S8][S12] |
| On-Screen Takeoff | Y, red removed / blue new, one overlay per page [S40] | - | - | y, takeoff stays in page coordinates | - | - | Alternates and change orders as child bids; negative takeoff [S48][S49] | - | - | no public price |
| ConstructConnect Takeoff (CCTO) | Y, pixel overlay [S42] | - | Y manual Sheet No. drop-down; automatic only for its own plan-room projects [S44][S46] | Y, matched revisions are views of one page; takeoff unaffected [S43] | - | - | via Quick Bid | Watch List emails, off by default [S51] | - | quote |
| Quick Bid | n/a | n/a | n/a | "Update from Takeoff" overwrites conditions [S50] | - | Bid Summary incl. COs [S47] | Y, COs with own pricing, Accepted flag [S47] | - | - | quote |
| Trimble Accubid / ProContractor | y "Drawing Compare" [S54] | - | - | - | - | CO reports [S55] | Y, digitize CO items Add/Subtract/Replace, Post/Retract [S56][S57] | - | - | quote |
| McCormick | y overlay [S58] | - | - | y "revisions flow into the estimate" [S58] | - | - | y "unlimited change order management" [S59] | - | - | not found |
| Sage Estimating | - | - | - | - | - | Comparison report across up to 10 estimates [S60] | via Sage 100 | - | - | quote |
| PlanSwift | Y, Comparative Overlay, 2-point manual align [S61][S62] | - | - | copy/paste at a point [S62] | - | - | - | - | - | $2,000-3,000/seat/yr [S64] |
| STACK | Y, multiple sheets, persistent saved overlays (2026) [S66][S68] | - | folders by revision; AI Prename reads number/title [S65][S190] | Y, "Move" all measurements via overlay arrow [S65] | - | Audit Trail; Estimate Snapshots [S67][S69] | - | - | AI sheet naming only | Takeoff & Estimate from $299/user/mo; a free version is also listed [S70] |
| Kreo | Y, modes and intensity 1-100, 2-point align [S72] | - | - | paste-with-point | - | report diff across project copies [S73] | - | - | - | compare in all tiers, $100-250/user/mo [S74] |
| Togal.AI | Y, red/blue/grey, manual Align Image [S75][S76] | - | - | takeoffs stay visible on top; redraw on comparison [S75] | - | - | y "quantity deltas between versions" (marketing only) [S77] | - | y claimed [S77] | $299/user/mo [S78] |
| Countfire | y red/blue/black [S188] | - | file prefix "REV1 -" | Y, "Replace..." keeps work if size and orientation match [S80] | - | Excel add/omit layout [S80] | - | - | - | quote |
| Procore Drawings | Y, red/blue (beta: black unchanged) [S85][S86] | - | Y, OCR on upload, Review and Confirm, next revision by number [S82][S83][S84] | markups carry forward [S84] | - | Compare Set emails one PDF per set [S85] | n/a (separate tools) | Drawings log subscription emails [S192] | - (Datagrid agent owned by Procore [S119]) | ACV-based quote [S89] |
| Autodesk Build / ACC | Y, red/blue, drag align [S94] | - | Y, OCR + review grid, "flagged as a new version" [S90][S91] | y markups by sheet name [S191] | - | - | n/a | publish emails [S92] | - | y ~$1,625/user/yr [S189] |
| PlanGrid (legacy) | Y, red/blue, black aligned [S98] | - | Y, title-block OCR, slip-in by issue date [S96][S97] | markups "promote" [S96] | - | full-sheet PDF export [S98] | n/a | - | - | legacy |
| Fieldwire | Y, red/blue/grey, align prompt each time [S104] | - | Y, blocking "resolve version conflicts" banner [S99] | markups slip-sheeted; fail on size change [S100][S102] | - | PNG export only [S104] | n/a | - | - | compare on Pro $39/user/mo; Basic $0 [S105] |
| BuildingConnected | - | - | Bid Board Pro auto-pairs forwarded addendum emails; "Convert to Addenda" [S108] | - | - | - | revised bid keeps original [S109] | **no automatic bidder notification** [S106] | - | quote |
| Beam AI (Attentive) | - | y "Addendum Variance Report" [S202] | Y, "Resubmit and Addendum" service request [S111] | service redoes it | (human) | y by trade | y | email when ready | Y (AI + human QA, 24-72 h) [S112] | not found |
| Handoff | - | - | - | "To reflect revised plans, run a new takeoff" [S110] | - | - | - | - | - | credits |
| Trunk Tools TrunkReview | Y overlay | narrative incl. unclouded changes [S116] | Y, auto-import from Procore/ACC [S116] | n/a | n/a | Y written narrative | - | on upload | Y (Alpha, Jan 2026) [S116] | not found |
| Nomic | Y | prioritised, cited [S117] | set vs set | n/a | n/a | Y | - | - | Y [S117][S118] | from $20/mo [S117] |
| Datagrid (Procore) | marked-up | summary + risk [S119] | set A vs B | n/a | n/a | Y | - | - | Y | not found |
| Mebbian Addenda Agent | - | impact log per addendum [S120] | Y | n/a | n/a | Y | y "changes to the totals" [S120] | - | Y | first job free [S120] |
| **OpenTakeoff today** | Y, Changes / Cross-fade / Align (`RevisionOverlay.jsx`) | Y, numbered vector or raster regions linked to takeoff (noisy, B17) | Paid auto-match only; free pairs by hand by thumbnail (B02) | Y, slip-sheet carry with review | - (old outline kept, B04) | Y, Delta ledger + CSV (unit-grouped, B31) | Y, "Change since", COs at frozen rates (B01, B21-B24) | paid mail ingest only acknowledges (D12) | none in free path; agents via MCP | **free** |

### 2.2 Per-competitor notes

**Bluebeam Revu and Max.** Five separate tools the user combines by hand (Overlay, Compare, Slip Sheet, Sets, Studio), each with its own page matching (Verified [S1][S2][S5][S9]). Compare is a raster grid diff (default 72 DPI) with no text classification or "what changed" wording, and getting its clouds onto an overlay is a seven-step export/import (Verified [S2][S4]). Batch Slip Sheet has Matched/Unmatched tabs, "Stamp Superseded" and a PDF/CSV report (Verified [S5]); a March 2025 fix shows page-label matching still had bugs (Verified [S7]). Sets treat a file whose sheet number already exists as the next revision and can hide, grey or cross out older ones (Verified [S9]), the closest analogue to OpenTakeoff's missing re-issue prompt. Measurements are carried as objects and rescaled to the destination scale; the user fixes shapes by grips and re-points Quantity Link by hand (Verified [S13][S14][S15]). Max's Smart Overlay (Preview) matches sheets by title block within one discipline and scores each sheet, with no alignment before analysis; its FAQ and how-to disagree on whether output is raster or vector (Verified [S10][S11]). Tiers: Compare at Core $330, Batch Slip Sheet at Complete $440, Smart Overlay at Max $590 per user per year (Verified [S12]); Capterra's placing Compare in Basics conflicts with Bluebeam's page, which I take as authoritative.

**On-Screen Takeoff, ConstructConnect Takeoff, Quick Bid.** OST overlays one addendum per page in greyscale with "red is dead, and blue is new" and warns not to take off on the overlay (Verified [S40]). CCTO puts matching **inside the upload dialog, before save**, with a Sheet No. drop-down per plan and a plain warning that unmatched plans become new pages; each revision is a tab on one Page and switching between them does not affect takeoff, unless the revision is rotated differently from the set the takeoff was done on (Verified [S43][S44][S45]). Its own articles contradict each other on which colour is the base (Verified [S40][S42]), an argument for labelling colours with words. Quick Bid's "Update from Takeoff" overwrites conditions and the vendor says to duplicate the bid first (Verified [S50]); change orders are child bids with their own pricing (Verified [S47]). Trimble ProContractor digitizes CO items with Add / Subtract / Replace and posts or retracts them (Verified [S56][S57]); McCormick and Sage are thin (Reported [S58]; Verified comparison report [S60]).

**PlanSwift, STACK, Kreo, Togal, Countfire.** All offer a coloured overlay with manual alignment (Verified [S61][S66][S72][S75]). STACK's own addenda guidance is to copy the whole project to keep the original estimate, then "Move" all measurements with one arrow (Verified [S65]); it added persistent overlays and auto Estimate Snapshots in late 2026 (Verified [S67][S68]). Togal keeps the original takeoffs visible on the comparison view; its "quantity deltas between versions" appears only in marketing (Verified as text [S75][S77]). Countfire's "Replace..." keeps work if size and orientation match (Verified [S80]).

**Procore, Autodesk Build, PlanGrid, Fieldwire, BuildingConnected.** All four document platforms OCR number and title on upload, show a review grid, and flag "becomes a new version" before publishing; Fieldwire will not even open the plan until conflicts are resolved (Verified [S83][S91][S96][S99]). All document the same carry failures: late markups on the old version do not move, a size change shifts everything, wrongly merged stacks cannot be split automatically (Verified [S101][S102][S103]). Procore admits "a slight shift or offset" flags the whole drawing (Verified [S87]) and emails a whole-set compare PDF (Verified [S85]); ACC preselects the same sheet from another version set when you click Compare, and aligns by dragging (Verified [S94]). Fieldwire makes compare its first paid feature (Verified [S105]). BuildingConnected "does not send automatic notifications to your bidders" when a project changes (Verified [S106]).

**AI startups and agents.** Handoff: "To reflect revised plans, run a new takeoff" (Verified [S110]). Beam AI: "Resubmit and Addendum" as a service request with email delivery (Verified [S111]). TrunkReview (Alpha, January 2026) compares each sheet with its predecessor "catching clouded and non-clouded changes" and writes a narrative (Verified [S116]); Nomic sells "prioritized issues instead of raw visual diffs" from $20/month (Verified [S117]); Datagrid filters annotation-only edits (Verified [S119]); Mebbian produces "one impact log per addendum" (Verified [S120]). Document Crunch (contracts) shows the honest-limits model worth copying: per-change Accept/Reject, a reviewed-of-total counter and stated limits (Verified [S122]). No independent accuracy benchmark exists for any of them (D05).

### 2.3 What users praise and complain about

Praise (mostly Reported review snippets, some Verified Capterra JSON):
- Overlay itself: "makes reviewing addenda a breeze with the overlay features" (PlanSwift, Verified [S63]); "Being able to overlay addenda plans onto existing is extremely handy" (STACK, Verified [S71]); Bluebeam reviewers value the overlay "to see what changes, if any, there are to updated plan sets" (Reported [S193]).
- Tools that "highlight the adds/deducts" on a bid set revision (Mike Holt forum, Reported [S180]).

Complaints (first-hand counts from D06's 19 Bluebeam Community threads plus 11 trade-forum and review snippets):
- **Sheet matching breaks** when page order, count or numbering changes (8 sources). "Plan sets rarely have the exact same page count & order until close to the submittal" (Verified [S24]); batch overlay keeps "only the intersection of matched pages" (Verified [S23]); slip sheet cannot add new sheets in the same pass (Verified [S26]).
- **Carrying takeoff and markups** (8 sources): forty-plus saw-cut perimeters to redo after a revision (Verified [S34]); markups that do not resize after alignment (Verified [S31]); metadata lost on paste (Verified [S35]); wanting to check that every old markup was addressed on the new draft (Verified [S37]).
- **Alignment by trial and error** (6): "It takes some trial and error to get there" (Verified [S22]); "may take several attempts" (Verified [S30]).
- **Scale changes and untrustworthy printed scales** (5): "never fully trust the scale that is shown on the page. Trust but verify." (Verified [S33]).
- **Compare does not say what changed** (4): "I just tried for a couple hours ... missing many helpful changes or adding useless ones" (Verified [S25]); spec compare flags a whole section "if even a single word shifted" (Verified [S29]).
- **Revision visibility**: a request for a "Current Revision" label on thumbnails and "a 'previous revision of this sheet' option ... but now I am dreaming too big" (Verified [S27]). OpenTakeoff already has the data for this.
- **Estimate history**: STACK reviewers asked for "real history / snapshot of estimate" and complained that a replaced sheet "automatically gets put into a random place" (Verified Capterra [S71]); another asked for 0.01 rounding instead of ".00000001" decimals, the same failure as OpenTakeoff's "100.80000000000001" (Verified [S71]).
- **Greyscale overlays and buried settings** after Revu 21.1 (Verified [S17]); crashes on big overlays, so contractors overlay "100 at a time" and check sheet order by hand (Verified [S16]).

Coverage gaps: Reddit could not be reached, and G2, Capterra, Software Advice, TrustRadius and ContractorTalk mostly returned 403/402, so trade-forum quotes are Reported from search summaries (D06 §0). No complaint about revision-cloud arcs inflating counts was found in public voice; that problem is specific to OpenTakeoff counting lines.


---

## 3. Estimator workflow findings

### 3.1 What an addendum actually is

- **Contract definition.** A701 §1.3: addenda are "written or graphic instruments issued by the Architect, which, by additions, deletions, clarifications, or corrections, modify or interpret the Bidding Documents" (Verified [S131]). §3.2.3: modifications "made in any other manner shall not be binding", which is why every bidder Q&A answer ends up inside an addendum (Verified [S131]). §3.4.3 (AIA base text): no addendum later than four days before bids, except one that withdraws or postpones; a state owner changed this to five business days (Verified [S132]).
- **Real addenda are mostly narrative.** Of four public addenda read in full (D07): one listed drawing changes by sheet number with lettered sub-items and included a revised bid form [S140]; one was **only** key-date changes plus revised terms, with no drawings [S141]; one itemised spec changes by CSI section and article with ADD/DELETE/REVISE verbs and one sheet's keynote changes [S142]; one was milestone dates, a pre-bid sign-in and RFI answers that changed scope and alternates, with no drawings [S143]. **Two of four contained no drawings at all.**
- **OpenTakeoff records those only as plan files** (Code): `addenda.validate_files` refuses a record that names no uploaded PDF ("name at least one uploaded plan file the addendum delivered", `backend/addenda.py:259-277`, message at `:275`). A dates-only or Q&A-only addendum can be recorded only by uploading its PDF into the project, where its narrative pages then join the plan set as unnumbered "sheets" and are offered as earlier sheets to pair (Measured for narrative pages in H02/H04: B25, B47). An addendum that arrives with no PDF (an e-mailed bid-date change, a bidding-portal notice) has no record, no baseline and no place in the acknowledgement logic (D07, D11 bug 5; code reading only).
- **After award the vocabulary changes.** A201 §1.1.1 counts "Addenda issued prior to execution" as Contract Documents and everything later as Modifications: a written amendment, a Change Order, a Construction Change Directive or a minor change (Verified [S133]). The instruments are RFI (no AIA form), ASI (G710: "additional instructions or interpretations", no change in sum or time [S134]), Proposal Request often under a bulletin number (G709: "not a change order or a direction to proceed" [S136]), CCD (G714: proceed before agreement [S135]) and Change Order (G701, three signatures [S156]). The federal ERDC standard draws the same line: "Amendments are revisions that occur during the contract advertisement period. Modifications are revisions that are made after the award" (Verified [S146]).
- **OpenTakeoff has two vocabularies with no link** (Code): record kinds `addendum, asi, bulletin, sketch, revision, other` (`backend/addenda.py:38`) and change-order request kinds `request, pco, co, ccd` (`backend/change_orders.py:264`), joined only by a free-text `baseline` string (`:278`).

### 3.2 GC bid week

The practice guidance the desk agents could read (vendor and practitioner blogs, Verified as read; opinion as to method) converges on one routine (D07 §5, D08 §2.1):

1. **Log on receipt**: number, issue and receipt dates, page count, source; check for missing predecessors against the plan room ([S125][S144]).
2. **Find the change, not the cloud**: "Addenda don't tell you what changed, they tell you that something changed"; "Drafters don't always cloud every change"; check schedules, general notes and spec text, which are often unclouded ([S125]). ConstructConnect: "Read the change against the drawings and specs, not the cover sheet" ([S144]).
3. **Triage by impact**: no impact, possible impact, clear impact ([S144]). Pelles estimates about 5 min to log, about 10 min to categorise and **15-30 min per in-scope item** to assess impact ([S125]).
4. **Update only what changed**: "Net quantities only ... Update once, let everything else follow ... Adjustments beat rebuilds" (Bluebeam, Verified vendor opinion [S18]).
5. **Re-confirm subs and suppliers**: send affected sheets and get written confirmation that quotes reflect the addendum; "a low number built on a supplier quote that was priced to the old set" is a quiet loss ([S144]). Bidding platforms show "a red indicator beside the bidder name" when a sub has not confirmed all addenda (Verified [S145]).
6. **Keep the base estimate and the per-addendum deltas separate, then reconcile** ([S154]).
7. **Acknowledge last**, on the bid form, as a final-sweep item ([S144]).

Timing pressure is real and documented: addenda "cluster in the final one to two weeks before bid day" ([S161]); one rule of thumb treats under 24 h as "very difficult" and bid day as an "emergency" ([S154], opinion); a forum electrician reports an addendum that "changed 90% of the E sheets" with proposals due the same day (Reported [S178]).

### 3.3 Acknowledgement

- **Legal weight.** FAR 14.405(d): failure to acknowledge is waivable only if the bid "clearly indicates that the bidder received the amendment" or the amendment has no or negligible effect on price, quantity, quality or delivery (Verified [S137]). GAO B-233986: a bid not acknowledging an amendment that added weekly work hours was properly rejected (Verified [S138]). GAO B-250442: "001"-"003" written on the bid envelope counted as acknowledgement because it showed intent to be bound; **the evidence must be the bidder's own act** (Verified [S139]).
- **Bid forms print it.** "acknowledging all Addendum(a) as follows: Addendum(a)# ___" and "BIDDERS SHALL ACKNOWLEDGE RECEIPT OF ADDENDUM ON BID FORM" (Verified [S140]); "Failure to do so will result in rejection of the bid" (Verified [S142]).
- **OpenTakeoff writes it for the user** (Measured in all 9 scenarios, B07): recording calls `addenda.acknowledge(cur, label)` inside the record write (`main.py:20262`, spot-checked), the line prints under "ADDENDA ACKNOWLEDGED" on the proposal, it was ticked even on a bid sent before the addendum (H06), it survives Delete record (H04, `shots/20-proposal-acknowledges-deleted-addenda.png`), and the agent's `record_addendum` does the same (H08). Email ingest does it too for any message classed as an addendum, without creating a record (Code, `mail_ingest/apply.py:136-144`).
- **Substring collision** (Code only, not hands-on tested): `acknowledge()` tests `key in line` (`addenda.py:254`, spot-checked) and the Bid tab uses `x.includes(label)` (`BidTab.jsx:309,312`), so "Addendum 1" reads as acknowledged when "Addendum 10" is listed, and unticking "Addendum 1" removes Addendum 10-19 (D07).

### 3.4 Trades

- **Electrical**: counts and circuits change; labor units from the NECA manual (Reported [S194]); Trimble cites 19.16 % average overhead (Verified citation [S159]). Hands-on: after Addendum 2 added 6 fixtures the ledger read "EA 45 -> 45, change 0 ✓" (Measured B15, `shots/29`).
- **Drywall**: driven by partitions and heights; changed jobs need more supervision hours (Reported [S160]). Hands-on: `sides = 2` was ignored, halving every drywall delta (Measured B38).
- **Flooring**: a revised finish schedule means re-tagging rooms, not re-measuring (Reported, D08 recorded no URL). Hands-on: compare never named room 104's VCT-1 -> LVT-1 change ("0 removed, 2923 added", Measured B18, `shots/12`). Schedule-only addenda move money with no geometry change.
- **Concrete**: a Volume condition reads "Needs quantity" in the Estimate, so CY deltas cannot appear (Measured B14).
- **Mechanical and plumbing**: MCAA productivity factors and three-layer pricing (Reported [S195]). **Painting**: PCA P18 valuation methods agreed in advance (Verified [S155]). **Doors**: addenda often re-issue whole hardware sections (Reported [S196][S197]); OpenTakeoff reads the door schedule and hardware sets free, so a per-addendum door diff is a free money signal (Opinion).
- No trade association publishes an addendum delta-takeoff procedure (Not found, D08).

### 3.5 Post-award chain: RFI -> ASI -> bulletin/PR -> CCD -> CO

- A201 §7.3.3 lets a CCD adjustment be priced by "Unit prices stated in the Contract Documents or subsequently agreed upon", so **unit price times changed quantity is a contractual method** (Verified [S133]). OpenTakeoff's change orders already price changed quantities "at the original bid rate, never the live feed" (`change_orders.py:314`, Code), net out quantities already approved (`:327-347`) and seal submissions (`:415-419`) (D08).
- A201 §7.3.8: with mixed additions and credits, OH&P is figured on the **net increase** (Verified [S158]); whether OpenTakeoff follows that on mixed or deductive COs is unverified (D08 gap 10).
- A201 §7.4: a minor change cannot change sum or time, and a contractor who proceeds without notice "waives any adjustment" (Verified [S133]), so a tool should ask "does this ASI change cost or time?" before the work is done (Opinion).
- G701 shows original sum, net prior COs, sum prior, this change, new sum, and **contract time in days** (Verified [S156]); OpenTakeoff's CO PDF has none of the contract-sum chain and no time field (Code, `ledger_api.py`, D08 gap 9), and prints raw floats (Measured, B24).
- **The critical gap** (Measured, B01): the addendum entry point creates a CO from the pre-addendum baseline even after the award froze a bid that already includes that addendum. Purchasing's own "Create from takeoff change" correctly computes against `bid:1` and returns $0 (H06). The two entry points disagree.

### 3.6 Jobs to be done (from the voice and the workflow)

1. When an addendum lands, tell me in minutes which of my measured sheets changed and which did not.
2. Pair old and new sheets by sheet number whatever the page order, count or file, and show new, removed and renumbered sheets.
3. Line them up without fiddling, handle a scale change, and tell me how confident the alignment is.
4. Show what changed in plain words, ignoring clouds, delta tags and title-block noise, and rank changes outside any cloud first.
5. Keep my takeoff where nothing changed, flag what needs re-measuring, never keep stale numbers silently.
6. Show the quantity and dollar delta per addendum, ready to send as an add/deduct or change order.
7. Keep one current set, with the previous revision one click away and the history kept as evidence ("Do not discard your old revision copies. They are your evidence", Reported [S179]).
8. Log narrative and spec items, not only drawings, and track each as read / priced / acknowledged.
9. Acknowledge every addendum on the bid form, deliberately, before I submit.


### 3.7 Spec-book addenda (added by the fact-check)

- **What arrives.** Addenda revise the project manual by CSI section and article with ADD / DELETE / REVISE verbs ("Section 088000 – GLAZING a. ADD Article 2.3(A)(7) Laminated Glass Acceptable", Verified [S142]), or re-issue whole sections, which the OAA notes moves the burden of transferring mark-ups onto the contractor (Verified [S151], D07 §6.4). The Henderson addendum lists a spec section (012300) among its enclosures (Verified [S140]). Pelles warns that spec text and schedules change without clouds (Verified [S125]).
- **What the market does.** Countfire sells a spec compare that highlights "every addition, deletion and amendment" between two PDF versions (Verified in D03 [S81]); Bluebeam users complain that Compare flags a whole section "if even a single word shifted" (Verified [S29]). None of the takeoff tools links a spec change to a quantity.
- **OpenTakeoff today** (Code): a spec-book PDF *may* be an addendum's file, but is kept out of the prior-page pool because its pages carry no sheet numbers (`backend/addenda.py:64-69`). There is no field for "spec sections affected", and AGENTS.md makes spec books a paid read except the door hardware sets (spec 08 71 00), which are free. Not hands-on tested: no scenario recorded a spec-only addendum, so whether its pages also flood the Plan set (as narrative pages did, B25/B47) is unknown.
- **Recommendation (Opinion).** Recording *which* sections an addendum touched is free bookkeeping and needs no reading (plan item 1.6: six-digit section multi-select, pre-filled by a regex over the addendum's own page text). A section-to-section text diff is a spec-book read and belongs behind `plan_reading.require()`, except a free diff of the 08 71 00 hardware sets that the open-source Doors Suite already reads (fits item 3.4). Linking a revised section to the conditions that cite it (e.g. VCT-1 to 09 65 19) is a later paid step.

### 3.8 Alternates inside addenda (added by the fact-check)

- **Addenda add and change alternates.** The Henderson Addendum 2 revises the bid form "to include Alternate 2" and changes details 4/A301 and 6/A301 for it (Verified [S140]); the Providence Addendum 2's Q&A answers change scope and the alternates structure without any drawing (Verified [S143], D07). Bid forms price base and alternates separately, and estimators list "base, add alternates and voluntary alternate lines" (Reported, a Mike Holt forum thread summarised in D06 T8; no source ID). OST and Quick Bid model alternates as child bids that add to or deduct from the base when accepted (Verified [S48][S47]).
- **OpenTakeoff already has alternates** (Code): `backend/modules/estimator_guide/alternates.py` prices each alternate as "the bid total with X accepted minus the base bid total", with membership on add-ons, conditions or single shapes, and `estimate_diff` keys lines by alternate (`backend/estimate_diff.py:25, 112`). But the "Change since Addendum N" table shows only Item / Qty before / Qty now / Qty change / Cost change (`AddendaPanel.jsx:93-94`), so a base line and the same item in an alternate render as two identical rows (compare B21's "two identical VCT-1 rows"). **No scenario tested an addendum that adds or edits an alternate**, so whether the bid total in "Change since" mixes alternates into the base is unverified.
- **Recommendation (Opinion).** In the per-addendum money ledger (3.1) keep alternates in their own block ("Alternate 2 added by Addendum 2: +$X; base unchanged"), add an `alternate` column to the Change-since and CO tables, and let an addendum item of kind `bid_form` (1.6) create or rename an alternate. A fixture with "Alternate 2 added by Addendum 2" belongs in the 3.1 acceptance set.

### 3.9 Several addenda on one bid (added by the fact-check)

- **How they stack.** Addenda are numbered in sequence and the bid form lists each one (Verified [S140]); public bids are rejected for a missed material one (Verified [S137][S138]); a delta number on a sheet need not equal the addendum number (Verified [S148][S149], §4.4). A sheet can be re-issued by Addendum 1, again by Addendum 2, and again by a full revision.
- **What the hands-on runs showed** (Measured, H02, H04): lineage is correct when records are added in order (rev 1-4 with a common root) and the Compare "earlier" picker offers the whole chain; but carry does not follow a chain (B05: takeoff stranded two issues back), "Open the new sheet" walks one hop at a time (B49), re-recording a deleted addendum appends it last and breaks the chain (B09), unlinking mid-chain is allowed while Delete is refused (B10), and every record is auto-acknowledged (B07). "Change since Addendum 1" is an open window to the live estimate, so once Addendum 2 is priced it also contains Addendum 2's changes (Code, `AddendaPanel.jsx:63-68` diffs `estimate_baseline` against the live estimate; D08 §6). Nothing checks for a gap in numbering ("1 and 3 recorded; 2 missing", D07).
- **Where the plan covers it.** 0.2 (gap check in the send gate), 0.10 (chain integrity), 1.3 (tip-of-chain banner), 2.4 (carry through chains), 3.1 (closed, chained windows that sum to the cent: D08 test 3). Acceptance for the stack as a whole (Opinion): on the clinic fixtures, Addenda 1 and 2 plus Revision 2 recorded in order and priced one by one give three ledger windows whose deltas plus "unattributed" equal current minus bid-set baseline to the cent, and deleting Addendum 2 leaves Addendum 1's window unchanged.

### 3.10 Bid-day time pressure (added by the fact-check)

- **The clock.** A701 bars addenda later than four days before bids except to withdraw or postpone (AIA base text, struck through in the owner redline, which substitutes five business days; Verified [S132]). In practice addenda "tend to cluster in the final one to two weeks before bid day" (Verified [S161]); ConstructionBids.ai calls under 72 h "challenging", under 24 h "very difficult" and bid day an "emergency" (Verified vendor rule of thumb [S154], via D08); a forum electrician reports an addendum that "changed 90% of the E sheets" with proposals due the same day (Reported [S178]). Addenda also move the clock: the Chicago school Addendum 2 is nothing but a rescheduled bid opening and pre-award meeting plus a terms change (Verified [S141]).
- **The cost of a miss.** Pelles' example: an estimator assumed minor revisions and missed two added air handlers worth $85,000 until after award; its bid-day advice is to request an extension, qualify the bid with the addenda reviewed, and price scope-affecting changes before cosmetic ones (Verified [S125]). Pelles budgets about 5 min to log, 10 to categorise and 15-30 min per in-scope item (§3.2).
- **OpenTakeoff today.** The machine side is fast enough for bid day (Measured, §5.5: record 0.13-1.0 s, compare under 1 s per sheet pair, carry of 15 pairs 13 s), but the human side is not: 15 hand pairings for a 15-sheet re-issue (B02, H09), noisy compares to read (B17), and stale quantities that look current (B04, B23). The project has a `bid_due_date` (`backend/main.py:1234`), but an addendum record has no "changes bid date to" field and nothing relates an addendum's arrival to the time left (Code).
- **Recommendation (Opinion).** On record, show "Addendum 3 arrived 2 days before bid" from `bid_due_date`; let a date-change item (1.6) update `bid_due_date` with the old date kept; give the dashboard card (3.3) a countdown and an "unpriced items" count; and make "qualify the bid with the addenda reviewed" a one-click proposal clarification that lists exactly the acknowledged and priced addenda. Time-to-ready for a 15-sheet addendum (drop file to priced delta) is the right product metric; today it is dominated by hand pairing, which item 1.1 removes.

---

## 4. Technical approaches

This section is mostly D09 and D10 (desk plus code), with hands-on measurements where a scenario touched the mechanism. External algorithm and tool claims are cited; everything marked Code refers to `c3adf30`.

### 4.1 Vector diff: objects, not loose chords

- **Two camps.** Mature PDF diff tools either render and compare pixels (diff-pdf, Bluebeam Compare Documents, DraftSight) or compare objects (i-net PDFC, Bluebeam Overlay). i-net says plainly that "Technical drawings will compare each line separately, parts and components cannot be identified" (Verified [S166]); diff-pdf renders pages and writes a highlighted diff PDF (Verified [S165]).
- **OpenTakeoff today** (Code, D09): canonical segment keys, an exact-hash fast path, a 25 px grid, 1 px endpoint tolerance, a "covered" pass for split or re-flattened lines and a collinear-trim pass (`revision_compare.py:372-448`). This is better than anything an AI takeoff startup documents (D05). The weakness is that every Bezier is flattened to 8 chords (`sheet_image.py:485`, `CURVE_STEPS = 8`), and `_vectors` keeps only the chords, dropping the per-chord curve flags and the source drawing id (`revision_api.py:78-87`) that `page_segments` already returns.
- **Recommendation (Opinion).** Keep one `PathObj` per PDF drawing: id, bbox, chords, curve count, stroke width, colour, dash, OCG layer, closed/filled, `seqno`. PyMuPDF's `get_drawings()` returns exactly these fields per path, and `get_cdrawings()` is documented as much faster (Verified [S164]); OpenTakeoff already walks drawings with `extended=True` (`sheet_image.py:609`). Match curves by control points before flattening, so a re-export cannot create noise; report changed **length**, not chord count; fold duplicate chords; treat a pure stroke-width change as "restyled", not removed plus added.

### 4.2 Noise suppression: classify before matching

D09 reproduced problem 7 in pure geometry: a 12-line sheet and a re-issue with one moved wall wrapped in a cloud gave `added_count 1471` of `incoming_count 1484`, one `modified` region with no cloud flag, the "misaligned" test firing, and the delta "1" attached as the region's only label (script `rev/exp/cloud_exp.py`). Hands-on numbers on the real fixtures were 352, 940, 231 and 2,923 added lines (Measured, B17, B18).

Causes (Code, confirmed in BUGS.md):
1. Cloud detection runs only on a finished cluster that is purely `added` (`revision_compare.py:606-609`). A cloud exists to wrap a change, so in the usual case it merges with removed and added wall lines into one `modified` cluster within 30 px (`CLUSTER_PX`, `:38`) and is never recognised.
2. `stats.added_count = len(added)` counts every chord (`:682-684`).
3. The UI passes a linework region with text changes to `entrySummary` as kind `"ink"`, which returns only the text phrase and drops "N changed lines" (`RevisionOverlay.jsx:425-426`, `revisionLedger.js:62-74`).
4. A text item joins the **first** region within 18 px (`attach_text_changes`, `revision_compare.py:1212-1236`).

Proposed classes (D09 §3.3; Opinion, built on the conventions in §4.4):

| Class | Deterministic signal | Treatment |
|---|---|---|
| Revision cloud | one path (or chained paths) mostly of curve items, closed or nearly closed loop, regular scallop chord length (CV under about 0.35-0.5), empty interior; often a REV/CLOUD layer | out of added/removed counts; emitted as a `hint` polygon; changes inside are tagged "inside cloud Δn" |
| Delta tag | small closed triangle (3 segments, sides within 20 %) under about 40 px with a 1-2 character run inside | read as the revision label; attach to the nearest cloud; never a text change |
| Title block / revision table | largest edge-touching box with REV/DATE/SHEET labels | diff as "sheet issue info"; excluded from linework regions and from the misalignment test |
| Dimension | feet-inch text pattern plus extension lines or ticks | "dimension 20'-0" -> 26'-0"" with before and after |
| Hatch | many parallel short segments in a clip path | compare as one object by bbox, angle and spacing |
| Text | glyph runs (already `diff_text`) | NFKC, "same string, shift under 0.5 em" rule; row-aware diff for schedules |
| Linework | everything else | the real change set, reported by length |

No paper or public dataset targets revision-cloud detection; the closest literature is general engineering-drawing symbol detection (Reported [S198][S199]). Deterministic rules suffice for vector PDFs; a learned detector only makes sense for scans (D09, D10). CAD clouds are polylines of arcs with near-uniform chord length controlled by `REVCLOUDARCVARIANCE` (Verified [S153]); in PDF they arrive as Bezier paths or many short chords (Opinion, consistent with the measurements).

**"Outside any cloud" is a feature.** Architects do not always cloud changes ([S125]), later issues often drop earlier clouds (Reported [S200]), and TrunkReview and Nomic sell detection of unclouded changes ([S116][S117]). Rank changes outside clouds first.

**Schedules.** The text diff is positional and gives up above `TEXT_MAX_CHANGES = 40` or a text fraction (`revision_api.py:38, 295`); one inserted schedule row shifts every row below it (Measured B18; Code). A row-aware diff that matches table rows by their first cell (room number, door mark) would name "104 FLOOR VCT-1 -> LVT-1" and "row 111 added" (Opinion).

### 4.3 Alignment and confidence

| Method | Good for | Status in OpenTakeoff (Code / Measured) |
|---|---|---|
| Frame or border extent | same plot, shifted | `auto_align` (`revision_compare.py:126-149`); confidence is a fixed constant per branch, 0.9 for the drawing frame and 0.8 for border lines (`:138, :147`), not a measurement |
| Translation refine on endpoints (±4 px, 0.5 px step) | sub-pixel polish | `refine_alignment` (`:190`); its "best of N sampled lines" is a ready confidence measure |
| ICP + Umeyama similarity | scale and rotation after a pick | `refine_similarity` (`:252`); Umeyama 1991 closed form (Reported [S201]); ICP needs a rough start (Verified [S172]) |
| Phase correlation (FFT) with upsampling | scans, large translations | `estimate_shift` (`:706`) is whole-pixel translation only; skimage registers "within 1 / upsample_factor of a pixel" (Verified [S167]) |
| ECC | dense subpixel affine on rasters, needs a start | not used; Evangelidis and Psarakis 2008 (Reported [S168]) |
| Two- or three-point manual | last resort | two-point exists; Bluebeam uses three points and recommends Snap to Content (Verified [S20]) |

Hands-on (Measured, H03): scan auto-alignment reported "offset -41, -36 px" and produced one 84,937 px region over the whole sheet hitting all 8 takeoffs, while the true distortion was 0.85° and 1.5 % (B12, `shots/25`). Two-point alignment then recovered 0.82° and scale 0.9857 against truth 0.85° and 0.9852, and Compare found 4 regions with room 101 correctly unflagged; but that alignment is **forgotten on reopen and after carry** (B13). Mixed vector-vs-scan pairs stayed noise-dominated even when exactly aligned (1 whole-plan region, or 17-72 speck regions; B19) because `diff_raster` compares absolute grey levels with no ink normalisation and `min_blob=4` (Reported in BUGS.md, not re-checked line by line).

**Misalignment note.** The test is `removed_count > 0.6*base_count or added_count > 0.6*incoming_count` (`revision_api.py:362-370`), raw counts including cloud chords. A contradiction worth resolving explicitly: the earlier hands-on run reported the false note on Addendum 1 A2.1, but this run did **not** see it there (H01, H05) while seeing it on Add 2, Rev 2 and all 15 H09 sheets. The numbers explain it (my arithmetic, Opinion): H01's A2.1 had 352 added and 265 unchanged, so added/incoming = 352/617 = 0.57, just under 0.6; Add 2 A1.1 had 940 added against 395 unchanged (0.70). The rule is a coin toss on cloud size. Replace it with three measures under the final transform (D09 §3.6): matched linework length fraction excluding annotation, anchor residual on border/grid/title-block endpoints, and refinement agreement; say "may be misaligned" only when matched length is under about 0.4 **and** the anchor residual is over 3 px; otherwise say "most of this sheet was redrawn". Show the confidence and method in the Alignment section, and put "Align by 2 points" inside the warning.

### 4.4 Drawing conventions that are machine-readable

- **Sheet identifier** (NCS/UDS): discipline, type digit, sequence (A-101), with gaps left for additions (Verified [S147]); the sheet index, not "Sheet X of Y", holds the order (Verified [S146]). OpenTakeoff's normaliser keeps the dot and folds case, space and dashes (`sheet_index.py:39-43`), which is right.
- **Delta and cloud**: an equilateral triangle with numbers for amendments and letters for modifications, next to a cloud (Verified [S146] §7.2). **Revision block**: MARK / DESCRIPTION / DATE, oldest rows may be dropped, so lineage must come from the project record (Verified [S146] §7.3). Revit can number per sheet, so **a delta number is not a global addendum number** (Verified [S148][S149]).
- **Conformed sets** can miss official changes or contain unofficial ones (Verified [S151]); comparing one against bid set plus addenda is a useful later check (Opinion).

### 4.5 Title-block parsing and sheet matching

- **Incumbents**: Procore fills number, title and discipline by OCR, with a filename mode "for higher accuracy" and a confirm-one-sheet "auto-label" step for uploads of 8 or more sheets (Verified [S82][S83]); Autodesk reads numbers plus template-defined attributes and tells authors to put the current revision in the title block (Verified [S175]).
- **Research**: detect the title block, then read a crop with a vision-language model or a document transformer. Khan et al. 2025 (YOLOv11 detection plus a Donut parser on 2D *mechanical-style* engineering drawings, of which title blocks are one of nine categories) report F1 97.3 % and a **hallucination rate of 5.23 %** (Verified abstract [S170]; not a construction title-block benchmark); Lombardi et al. 2025 detect building-drawing title blocks and describe an expert-annotated dataset, though the abstract does not say it is publicly released (Verified abstract [S169]); Cao, Li and Liang 2005 extracted version information from the drawing frame by keywords (Verified abstract [S174]). Opinion: keep models out of geometry and cross-check every read (delta numbers on the sheet must appear as revision rows; dates must be monotonic).
- **Matching as assignment**: cost = number edit distance + (1 - title similarity) + size mismatch + (1 - aligned vector match share), solved with the Hungarian algorithm (Verified algorithm [S171]); splits and merges by comparing against crops (D10, Opinion). `sheet_index._renumber_twin` (`:179-187`) already starts this.
- **OpenTakeoff today, free path** (Code, Measured): `plan_index.summary` takes each page's number from the open-source reader (`plan_index.py:1213-1231`) and the Plan set shows them within about 2 s (Measured), but `addenda.file_pages` falls back to bare pages with `sheet_no: None` on `PaidFeatureLocked` (`addenda.py:80-118`), `revision_api._pages` reads numbers only from the Plan Indexer (`:438-456`), and `_addenda_payload` with `keep_numbers=True` writes the unread `None` back (`main.py:20194`, `plan_index.py:1065-1068`). `os_reading.sheet_numbers()` (`os_reading.py:502-505`, spot-checked) is never consulted.

### 4.6 Narrative addendum parsing

No peer-reviewed work was found (D10). The useful structure is already visible in real addenda: drawing changes itemised by sheet number and detail or keynote ("A-111 - Revised Keynote 6"), spec changes by CSI section and article with ADD/DELETE/REVISE verbs (Verified [S140][S142]). A regex pass over the page text (free, AGENTS.md "page text") can pre-fill "affected sheets" and "affected spec sections" as suggestions; a model pass that turns the narrative into items with kind, sheets, sections and text belongs behind the paid gate (`kentucky_ai.call`), with deterministic validation (every sheet number must exist; every section must be MasterFormat-shaped) (D10 §6, Opinion).

### 4.7 Carry with re-fit

No competitor or paper surveyed re-fits carried takeoff to moved linework (D10 §1(f), Verified for Bluebeam, OST, Togal, Groundplan; Reported for STACK and Tally [S3][S43][S75][S130]). A zzTakeoff user reported the opposite failure: after copying takeoff to a revision set "the quantities on the new sheets are coming in higher than the original takeoff", which the vendor's reply traced to the new set's different DPI (Verified [S129]). OpenTakeoff guards that case already (`_same_drawing_scale`, `revision_api.py:152-163`), but the guard is too strict: after any earlier cloud it fails and stores the scale unconfirmed, which then blocks the estimate (Measured B03).

Why problem 9 happens (Code, D10 §4): the carry is one sheet-wide similarity transform (`revision_compare.py:979-983`); the suggestion is a deep copy including the old `computed` quantity (`revision_api.py:686-712`); and the ledger sets `after = before` for pending lines by design (`revision_compare.py:1359-1360`).

Proposed algorithm (D10 §5, Opinion; all free, on-device, deterministic):

1. **Global alignment** as today, recording a residual; below a threshold, ask for two points before carrying.
2. **Support test per shape**: sample edges every ~0.25 ft; an edge is *anchored* if at least 80 % of samples lie within a real-world tolerance (e.g. 3 in) of base linework, *orphaned* if anchored before and not after the transform.
3. **Re-fit by kind**: areas by edge-offset search for parallel incoming segments within a capped band (e.g. 12 ft), rebuilding vertices by intersecting edge lines, then a One-click flood seeded at the old pole of inaccessibility as a cross-check (IoU at least 0.9 = confident; disagreement = uncertain; leak plus failed refit = lost); linear runs by snapping legs to collinear or parallel segments; counts by a chamfer match of the symbol's vector neighbourhood within a radius, plus Symbol Sweep inside changed regions for possible new marks.
4. **Quantities** always recomputed by the shared ruler (`canvas_metrics.recompute`), never copied; if the ruler is unavailable the status is "unverified" and no number from the original is shown.
5. **Fit states**: `moved`, `refit` (one-click "Keep 739 SF (was 781)"), `uncertain` (pick one), `lost` (redraw task, old keeps counting), `removed` (counts), `new`.
6. **Provenance** stays in three separate fields: authorship in `origin.actor`, review state in `reviewed`, carry provenance in `carried` plus `proposal_id: "revision-check"`. Conflating review state with authorship is the root of the "AI draft" label (Code, `overlap_api.py:110`, `overlap_guard.py:530`).

### 4.8 Delta quantities and the ledger

- **Unit grouping is wrong for estimating** (Measured B31): the ledger groups by the shape's measured unit, so sloped roof and floor SF are summed (10,166.56 = 5,366.56 + 4,800), drywall shows in LF not wall SF, a slab in SF not CY, and two fixture types share one EA row (`shape_quantity`, `revision_compare.py:1255-1273`). Group by condition in the condition's priced unit.
- **Three quantity functions** disagree (Code, D11): `revision_api._qty`, `revision_compare.shape_quantity` and `revisionView.revisionReviewItems`. Use one.
- **Rounding**: display per unit (SF and LF to whole units at or above 100, EA as integers), keep raw values in exports; `quantityQa.n1` already does this (D10).

### 4.9 Performance and where to run it

Measured numbers are in §5.5. The two hot spots are the sequential slip-sheet apply (12.9-13.5 s for 15 pairs, `revision_api.py:612-622`) and Changes-mode zoom re-rendering on every wheel step (14-27 fps at 1920 px, `RevisionOverlay.jsx:151`). Keep compare in Python on the local backend (numpy and PyMuPDF are present); run raster work on a pyramid (`RASTER_PX = 2000`); WASM OpenCV is not needed for vector PDFs (D09).

### 4.10 On-device versus platform

| Piece | Where (Opinion) | Why |
|---|---|---|
| Vector and raster diff, cloud and delta geometry, alignment, ledger, carry and re-fit | on-device, free | geometry over the user's own files; AGENTS.md puts snapping, One-click flood, Symbol Sweep, compare and page text in the free set |
| Sheet numbers for pairing | on-device, free (`os_reading`) | AGENTS.md lists sheet numbers as free |
| On-device OCR for scanned title blocks | on-device, free | AGENTS.md lists the on-device text reader as free; whether it numbers scanned sheets is **unknown** (H03's run hit its 280 s cap before reporting) |
| Sheet titles, revision-table rows, issued-for stamps, server OCR, Hungarian set matching with titles | Plan Indexer (paid, `plan_reading.require()`) | AGENTS.md: sheet titles and the server's OCR are paid |
| Narrative addendum to items, "what changed for my trade" narrative | Kentucky AI (paid) or the user's own AI via MCP (free) | AGENTS.md AI rule |


---

## 5. Hands-on audit of OpenTakeoff

### 5.1 How it was run

- **Build.** Repo `c3adf30`, frontend built into `backend/static` (gitignored), nothing tracked changed; `git status` clean at the end (SETUP.md, every scenario report).
- **Free user.** Each scenario ran its own `backend/local_server.py` (`OTP_LOCAL=1`, 127.0.0.1 only) with its own workspace and HOME, a random local token, `KENTUCKY_AI_URL` pointed at a dead address and every `*_API_KEY`, `KENTUCKY_*`, `OTP_TEST_*` and `DATABASE_URL` removed, so no Plan Indexer and no sign-in were possible. H08 additionally ran with `OTP_REQUIRE_SIGN_IN=0` so the MCP sign-in gate was off, as on a developer or self-host install. All servers were stopped (`stop_app.sh`).
- **Driver.** Chromium through Playwright, deviceScaleFactor 1, light theme; viewports 1280x800 (H01, H09), 1440x900 (H03), 1600x1000 (H04-H08), 1920x1080 (H02, H09). The API was used only to seed takeoff where the e2e script does, and to read state back for checking.
- **Fixtures (all fictional).** "Maple Street Clinic" by "Example Architects": a 6-sheet bid set (A0.1, A1.1, A2.1, A5.1, E1.1, S1.1; 36x24 in at 1/8" = 1'-0"), Addendum 1 (A2.1: the 104/105 wall moved 6 ft east inside a cloud), Addendum 2 (A2.1, A1.1, E1.1, new A2.2), Revision 2 (full 7-sheet set; A5.1 finish change, footing F2 -> F3), ASI 001, a renumbered sheet (A2.01), scanned bid and revision (rotated 0.7°, scaled 1.015, offset); plus a procedural 60-sheet "Harbor Point Offices" set with a 15-sheet re-issue. Ground truth in `handson/fixtures/out/ground_truth.json` (e.g. 104 = 416 SF and 105 = 224 SF after Addendum 1).
- **Errors.** Unless a bug says otherwise every session logged 0 console errors, 0 page errors and 0 failed requests. The HTTP errors seen were 422 on `/canvas/commit` and `/priced-estimate` (B03), intended 409/404 on links and deletes (B09, B51), 503 on `/api/assistant/stream` and `/api/account/start` (B62 and the dead sign-in address), and one 500 on `PUT /canvas/annotations` (B64).

| Scenario | Focus | Viewport |
|---|---|---|
| H01 | single sheet: record, pair, compare, align, carry, ledger, double counts, e2e script | 1280 |
| H02 | multi-sheet Addendum 2 then a full Revision 2; chained carry; gate | 1920 |
| H03 | scans and mixed vector/scan; auto and two-point alignment; OCR attempt | 1440 |
| H04 | addenda chain (Add 1, Add 2, ASI, renumbered Add 3); delete, undo, re-record | 1600 |
| H05 | carry of every takeoff kind; undo; ledger units | 1600 |
| H06 | money: snapshot, freeze, reprice, proposal, award, change order, empty baseline | 1600 |
| H07 | trades (drywall, flooring, electrical, concrete, roofing) and es/de locales | 1600 |
| H08 | Assistant (signed out) and MCP `compare_sheets`, `record_addendum` | 1600 |
| H09 | 60-sheet set, 15-sheet re-issue, performance at 1280 and 1920 | 1280/1920 |

### 5.2 Capability map (what exists, where, and how it behaved)

| Capability | Where (Code) | Tier today | Hands-on verdict |
|---|---|---|---|
| Record addendum (kind, number, dates, files) | `POST /addenda`, `main.py:20214-20270`; `addenda.py` | free | Works, 0.13-1.0 s; requires a plan PDF (narrative-only impossible); auto-acknowledges (B07) |
| Pair pages (link / unlink / mark new / void) | `/sheet-revisions/link`, `main.py:20391-20418`; `SheetLinkPicker.jsx` | free (hand), paid Auto-match (`main.py:20280`) | Works by thumbnail only; no sheet numbers (B02); search fails (B34); unlink breaks chains (B10) |
| Lineage and superseded state | `addenda.lineage()`, `addenda.py:279-312`; `page_revisions` on `/canvas/sheets` | free | Correct in order (rev 1-4); breaks on re-record (B09); not merged into the Plan set (B06) |
| Superseded banner with Open / Compare | `TakeoffCanvas.jsx:14600-14611` | free | Works, one hop at a time (B49) |
| Gallery chips (rev N, superseded, new) | `SheetGallery.jsx:448, 599-605` | free | Works; "rev 2" for Add 1 and wrong tooltip (B48); icon-only below ~1450 px |
| Compare (vector/raster) with regions and hits | `GET /canvas/sheet-compare`, `revision_api.py:414-428`; `revision_compare.py` | free | Finds the real changes (H08: hits 104/105 correct, 108/109 correctly not hit) but noisy (B17, B18, B19) |
| Cross-fade | `RevisionOverlay.jsx` | free | 60 fps; blurry at region zoom (B55) |
| Align by 2 points | `RevisionOverlay.jsx:184-196`, `revisionView.js:32-49` | free | Accurate (0.82° vs 0.85°); forgotten on reopen and carry (B13) |
| Slip-sheet carry | `/canvas/slip-sheet/plan` and `/apply`, `revision_api.py:533-827` | free | Moves unchanged takeoff accurately; suggestions keep old geometry (B04); chains strand (B05); scale unconfirmed (B03); no undo (B30) |
| Check after revision / suggestions | `origin.reviewed:false`, `revision_api.py:686-712` | free | Flagged correctly; false double counts and "AI draft" (B20); "Keep all" keeps nothing (B33) |
| Delta ledger and CSV | `build_ledger`, `revision_compare.py:1284`; `revisionLedger.js` | free | Honest about pending, but unit-grouped (B31), hides added counts (B15), +640 after redraw (B32) |
| "Before Addendum N" snapshots | `main.py:20238-20250` | free | Created correctly; hint copy wrong (B42) |
| Change since Addendum N | `AddendaPanel.jsx:53-105`, `estimate_diff.py` | free | Correct $0 when priced and unchanged; raw floats, English headers, wrong counts (B21); empty baseline (B22); blind to pending state (B23) |
| Reprice bid | `bid_freeze.py:170-190` | free | Works; can freeze an identical bid #2 (B23) |
| Change orders at frozen rates | `change_orders.py:313-377`; Purchasing | free (needs award) | Purchasing path correct; addendum path re-bills (B01); float noise in PDF (B24) |
| Proposal acknowledgement | `BidTab.jsx:308-313, 441-451`; `addenda.acknowledge` | free | Auto-ticked, survives delete (B07) |
| Send gate "takeoff on replaced sheets" | `bid_gate.py:116-153` | free | Correct flag, file/page names not sheet numbers (B02) |
| Upload re-issue detection | `_link_revision`, `main.py:1963` (same file name only) | free | No prompt on re-issued sheet numbers (B26) |
| Foreman guide mission | `setup_guide_flow.json` | free (signed in) | None for addenda; guide off when signed out (B26) |
| Agent tools `list_sheet_revisions`, `compare_sheets`, `record_addendum`, `link_sheet_revision` | `agent_tools.py:2405-2485`; MCP `oscompat.js` | MCP free (sign-in gated by default); in-app paid | Work; drop text changes (B16), ambiguous numbers (B39), no after-quantities (B40), no lineage check (B63) |
| Mail ingest of addendum emails | `mail_ingest/apply.py:136-144` | paid | Only appends an acknowledgement; no record (Code, D12); not hands-on tested |

### 5.3 The 14 known problems on `c3adf30`

| # | Problem | Status | Evidence (scenario · screenshot) | Root cause (file:line) |
|---|---|---|---|---|
| 1 | Plan Indexer upsell covers canvas and Documents | **REPRODUCED** | All 9 scenarios; also over the Revisions table (H01) and untranslated in es/de (H07) · `shots/01`, `shots/28` | `DocsTab.jsx:460` (`showRead ... \|\| idx?.locked`), `:470`, `:242`; `PlanIndexProgress.jsx:73-81` → B27 |
| 2 | Addendum upload joins the plan set before record; bid set tickable | **REPRODUCED** | Plan set 6 -> 8 / 11 / 18 and 60 -> 75 before Record; bid set tickable even after recording; tick lost on reload with Record disabled and no reason · `shots/02`, `shots/08` | `AddendaPanel.jsx:138, 144-155`; `addenda.py:259-276` → B25, B47 |
| 3 | Pairing shows file names, Sheet no./Title "—" | **REPRODUCED** | Every recording scenario, MCP (H08), 60-sheet set (15 hand pairings, H09); picker search fails · `shots/03`, `shots/04`, `shots/05` | `addenda.py:80-98, 107-118, 166-168, 193-198`; `revision_api.py:438-456`; `main.py:20194` + `plan_index.py:1065-1068` → B02, B34, B51 |
| 4 | No revision badge in Plan set; gallery behind unlabeled icon | **REPRODUCED** (icon part only below ~1450 px) | No badge in Plan set (H01, H02, H04, H07, H09); icon unlabeled at 1280 (H01) but labelled "Sheets" at 1600-1920 (H02, H05) · `shots/06`, `shots/07` | `DocsTab.jsx:375` (`SheetIndexTable` never rendered), `:508`; `plan_index.py:1206/1232/1253` (file-level supersession only); `canvas.css:1025-1026` → B06, B50 |
| 5 | "Before Addendum" hint stale; "1 pages" | **REPRODUCED** | Hint ignores number and kind (Revision, ASI); "1 pages" (H03), "1 document pages", "1 supersede nothing" · `shots/02`, `shots/08` | `AddendaPanel.jsx:361, 213, 219` → B42 |
| 6 | Compare easy to miss | **PARTLY** | Still only in the new sheet's dock; the old sheet's superseded banner now has Compare (improvement); none in Addenda, picker, Plan set or gallery. H03 called it not reproduced because of the banner; H01/H04/H05/H09 said partly | `CanvasDock.jsx:63-66`; `TakeoffCanvas.jsx:14608, 15266` → B45 |
| 7 | Compare noise: cloud arcs as lines, false misaligned, confusing labels | **REPRODUCED** | 352 / 940 / 231 / 2,923 added lines; false misaligned at offset 0,0 on Add 2, Rev 2, 4 of 5 chain compares, all 15 H09 sheets; not on Add 1 A2.1 (see §4.3 for why); "text added: '1'" · `shots/09`-`12` | `revision_compare.py:606-609, 682-684`; `revision_api.py:362-370`; `RevisionOverlay.jsx:425` → B17, B18, B19, B54 |
| 8 | False double counts, "AI draft · measured twice", "Trim the newer" | **REPRODUCED** | H01, H02, H04, H05, H06, H07, H09 (counts 2 to 19); not in H03 because its unconfirmed scale left suggestions without areas · `shots/13` | `overlap_guard.py:530, 585`; `overlap_api.py:110`; `quantityQa.js:67`; `CanvasQualityLayer.jsx:304` → B20 |
| 9 | Carried suggestions keep old geometry | **REPRODUCED** | 104/105 320/320 (truth 416/224), 109 540 (270), 101 480 (400), footing 16 SF (25); ledger 320 -> 320 · `shots/14` | `revision_api.py:686-712`; `revision_compare.py:979-983, 1359-1360` → B04, B05, B40 |
| 10 | Change since: unrounded, English headers, whole takeoff counted, count ≠ rows | **REPRODUCED** (not when priced at record and unchanged) | $0 -> $4,782.40 on a $0 estimate (H06); "100.80000000000001", "161.99993700000005"; English headers in es/de; "4 measure changes" over 3 rows (H07). Correct $0 in H01, H02, H04, H05 · `shots/15`-`17` | `AddendaPanel.jsx:63, 92-94`; `estimate_diff.py:118`; `main.py:20243-20250` → B21, B22, B24 |
| 11 | Unexpected toasts | **REPRODUCED, intermittent** | "Scale changed" after carry in H01 only (`shots/18`), not in H02, H05, H06, H07; "640 SF · 144 LF" on every autosend in H06 (`shots/19`) | `TakeoffCanvas.jsx:6117` (probable); `autosend.js:146-150` (confirmed) → B43, B44, B61 |
| 12 | Recording silently acknowledges | **REPRODUCED, worse** | Every scenario, including the agent's `record_addendum` (H08); survives Delete record and prints for deleted records (H04) · `shots/20` | `main.py:20262`; `addenda.py:249-256`; `main.py:20303-20305` → B07 |
| 13 | e2e looks for a /Sheets/ button that no longer exists | **PARTLY** | /Sheets/ matches at the script's 1600 px viewport, would not below ~1450 px; the script still fails on `/api/login` 401 locally (`:45-46`) and on 5 regions vs 3 (`:168`) | `e2e/free-addenda.mjs:45-46, 60, 168`; `canvas.css:1025-1026` → B46 |
| 14 | No prompt on re-issued sheet numbers; no Foreman mission | **REPRODUCED** | Silent upload (11 -> 18, 60 -> 75); guide `{enabled:false, reason:"signed_out"}`; 19 missions, none on addenda · `shots/21` | `main.py:1963` (name collisions only); `setup_guide.py:82-83`; `setup_guide_flow.json` → B26 |

**Contradictions resolved.** (a) Problem 13: the static audit (D11) concluded the button's accessible name falls back to its title and never contains "Sheets"; the hands-on run (H01) showed the word is visible and matches at 1600 px and hidden below about 1450 px. Hands-on wins: partly reproduced. (b) Problem 4's "unlabeled grid icon" is viewport-dependent, same cause. (c) Problem 7's "1,580 lines" is fixture-specific; the mechanism reproduces with 231-2,923. (d) Problem 6 is improved by the banner, not fixed.


### 5.4 Full bug list (deduplicated, severity-ranked)

Entries here are condensed; the numbered repro steps, expected, actual, errors and full screenshot list for every bug are in `BUGS.md` (fact-check: all 64 entries there carry Repro, Expected, Actual and Screenshots, and every screenshot path cited there or here exists). Each entry: scenarios · known problem (KP) · repro · expected → actual · screenshot (`shots/` unless prefixed `H0N:`) · cause (**confirmed** = re-opened in code by the consolidator; otherwise as marked). All data fictional.

#### Critical

**B01 — Change order from "Change since Addendum N" after award re-bills an addendum the awarded bid already contains.** H06 · new.
Repro: price VCT-1 on 104 and SV-1 on 105 ($8,200 bid); record Addendum 1, carry, keep, redraw 104/105 (estimate $7,600); record the bid as sent (Bid #1 $7,600 includes Add 1); Mark won; Addenda > Change since Addendum 1 > Create change order; Submit; Approve.
Expected $0, or no button when the addendum predates the frozen bid (Purchasing's "Create from takeoff change" correctly computes against `bid:1`) → Actual CO-001 from the pre-addendum baseline, 4 lines, **-$616.62**, approvable; on a $0-at-record project it would bill the whole takeoff ($4,782.40).
Shot `22-change-order-rebills-addendum-after-award.png`. Cause (confirmed, spot-checked): `AddendaPanel.jsx:75` always sends `from: record.estimate_baseline.id`; `:97` offers the button whenever `ledger.awarded`; `change_orders.py:315` takes `body.get("from") or f"bid:{frozen['number']}"` with no check that the frozen bid predates the baseline.

#### High

**B02 — The free tier never shows or uses sheet numbers in the addenda flow.** H01-H09 · KP3.
Repro: project from the bid set (Plan set reads A0.1-S1.1 in about 2 s); Addenda: drop addendum_02.pdf, record; look at picker, Details, Slip-sheet; click Auto-match.
Expected "A2.1 · addendum_02 p.2" vs "A2.1 · clinic_bid_set p.3", equal numbers at least suggested → Actual file/page only; Details "—"; Slip-sheet "? · clinic_bid_set p.N" plus "The Plan Indexer has not read every page"; API `sheet_no: null` while `/plan-index?sheets=true` and MCP `name_sheets` have A2.1; 15 hand pairings on the 60-sheet re-issue; send gate names "clinic_bid_set.pdf p.2".
Shots `03`, `05`, `27`, `H09:83`. Cause (confirmed): `addenda.py:80-98` (`_bare_pages`), `:107-118`, `:166-168`, `:193-198`; `revision_api.py:438-456`; `main.py:20194` + `plan_index.py:1065-1068`; `os_reading` never consulted.

**B03 — A carry stores the new sheet's scale unconfirmed; carried takeoff loses quantity; estimate sync 422s blaming "an agent".** H02, H03, H04, H09 · related KP7/11.
Repro: carry Add 1 then Add 2 over Add 1's A2.1 (or Rev 2 over Add 2), or carry a two-point-aligned scan pair at another scale; open Estimate.
Expected a person's same-scale carry is confirmed, otherwise flagged honestly → Actual "scale carried ... confirm it on the sheet" with a false "misaligned"; `confirmed: false`; no `computed.area_sf`; H03 ledger 1,668.23 → 1,185.54 SF with "from changes 0"; `POST /canvas/commit` 422 "an agent set this sheet's scale"; H09 `/priced-estimate?optional=1` 422 x16; Scale chip shows nothing.
Shots `23`, `24`, `26`, `H02:48`. Cause (confirmed): `revision_api.py:152-163` (≥50 % unchanged base lines at scale 1, failed by any earlier cloud or re-scan), `:657-672`; `agent_runtime/calibration.py:139-145`.

**B04 — Carried suggestions keep the old geometry.** H01-H08 · KP9.
Repro: rooms 104/105 on bid A2.1 (320 SF each); record Addendum 1 (wall +6 ft east); carry.
Expected 416 / 224 SF, or "old outline, re-trace" → Actual 320/320, wall run still at x = 80, ledger "320 → 320"; 109 stays 540 (truth 270), 101 stays 480 (400), footing 16 SF (25).
Shots `14`, `H06:52`, `H01:77`. Cause (confirmed): `revision_api.py:686-712` deep-copies the transformed shape and uses it as `proposed_verts_norm`.

**B05 — Chained re-issues strand takeoff two issues back.** H02, H04 · new.
Repro: takeoff on bid A1.1/A2.1/E1.1; carry Addendum 2 leaving 7 suggestions; record Revision 2, pair 7 pages, carry.
Expected the bid-sheet takeoff reaches Rev 2, or a warning → Actual "5 moved; 0 cross changed linework; 3 left where they were (a suggestion still waiting)"; 7 counted takeoffs stay on twice-superseded sheets, 7 suggestions on superseded Add 2 pages; the send gate flags it but nothing clears it.
Shots `26`, `H02:32`, `H02:37`, `H02:42`. Cause (confirmed): `revision_api.py:482-485`, `:488-490`, `:632-638`.

**B06 — Plan set never hides or marks superseded sheets.** H01, H02, H04, H07, H09 · KP4.
Expected 7 current sheets with Rev badges → Actual "Plan set 18", A1.1/A2.1/E1.1 three times each, ordered by file name; only the canvas gallery has chips (icon-only button below ~1450 px).
Shots `06`, `07`, `H01:63`. Cause (confirmed): `DocsTab.jsx:375` (`SheetIndexTable` never rendered), `:508`; `plan_index.py:1206/1232/1253` (file-level supersession only); `canvas.css:1025-1026`.

**B07 — Recording silently acknowledges on the proposal; deleting the record leaves it.** All scenarios incl. agent · KP12.
Expected acknowledgement is the estimator's act; deleted records are not printed → Actual `acknowledged: ["Addendum 1"]` on Record, pre-ticked even on a bid sent before the addendum (H06); after deleting all four records the preview prints "ADDENDA ACKNOWLEDGED: Addendum 1, Addendum 2, ASI 001, Addendum 3" beside "None recorded".
Shots `20`, `H06:85`. Cause (confirmed, spot-checked): `main.py:20262`; `addenda.py:249-256` (substring match); `main.py:20303-20305`; asserted by `tests/test_addenda.py:202, 334`.

**B08 — Slip-sheet dialog opened from Documents > Addenda is transparent.** H02, H03, H07, H09 · new.
Expected opaque → Actual `.slp-dialog` background `rgba(0,0,0,0)`, page text interleaves with rows and result (1280-1920 px); the canvas path is fine.
Shots `05`, `26`, `H09:78`. Cause (confirmed): `workspace.css:230` matches because `AddendaPanel.jsx:368` renders the dialog as the panel's last child.

**B09 — Re-recording a deleted addendum appends it last; the chain cannot be rebuilt.** H04 · new.
Repro: record Add 1, Add 2, ASI, Add 3; undo Add 2's A2.1; delete Add 1; record Add 1 again; open Add 2's picker.
Expected order by issue → Actual Add 1 becomes newest and is offered later documents; Add 2 cannot pair over it (404); bid p.3 shows "Unchanged so far" but returns 409.
Shots `27`, `H04:56`, `H04:58`. Cause (confirmed): `addenda.py:143-149` (list position); `main.py:20261`.

**B10 — Undo (unlink) is allowed mid-chain while Delete is refused.** H04 · new.
Repro: Add 2 A1.1 over bid; ASI A1.1 over Add 2; Undo Add 2's pairing.
Expected refused like Delete → Actual silent; bid A1.1 and ASI A1.1 both current; carry not undone.
Shots `H04:52`-`54`. Cause (confirmed): `addenda.py:340-350` ignores later records; `main.py:20313-20319` checks them; unlink never calls `undo_carries` (`main.py:20330`).

**B11 — Canvas Revisions compare counts unkept suggestions (640 → 1,280 SF).** H01 · new.
Expected no change, as in the Estimate → Actual "+640 SF · 3 conditions moved". Shot `28`. Cause (confirmed): `lib/revisions.js:136-139`, `lib/totals.js:273` never filter `origin.reviewed === false`.

**B12 — Scan auto-alignment is translation-only but reported as success.** H03 · new.
Expected rotation/scale estimated or an honest failure → Actual "offset -41, -36 px", one 84,937 px region hitting all 8 takeoffs; the correct warning sits at the bottom. Shot `25`. Cause (confirmed): `revision_api.py:116-122` (`estimate_shift` only).

**B13 — Two-point alignment is forgotten on reopen and after carry; Addenda carry ignores it.** H03 · new.
Expected stored per pair and reused → Actual reopen shows one whole-sheet region; the Addenda carry turned 8 takeoffs into suggestions, room 101 off ~0.7 ft and mis-rotated, scale ×1.015 off and unconfirmed.
Shots `H03:181`, `H03:161`, `H03:162`. Cause (confirmed): `RevisionOverlay.jsx:62, 77`; `SlipSheetDialog.jsx:51`.

**B14 — Conditions with a second measure read "Needs quantity" (volume with depth; wall-area run on an Area condition).** H07, H05 · new, blocks CY and wall deltas.
Expected 8.89 CY and 208 SF lines → Actual "Add qty", typed prices ignored. Shots `H07:20`, `H05:29`. Cause: confirmed for volume, `engines/takeoff.py:1442-1464` needs exactly one measure while `main.py:22489-22500` adds `volume_cy` to `area_sf`; wall area unconfirmed (`main.py:22451-22457`).

**B15 — Delta ledger hides added fixtures ("EA 45 → 45 ✓").** H07 · new.
Expected "fixtures added, no takeoff yet", no check mark → Actual added regions behind "show the 8 changes that touch no takeoff"; "CORRIDOR → CORRIDORB"; after counting, one EA row mixes both types. Shots `29`, `H07:117`. Cause (unconfirmed): `revisionLedger.js` default filter.

**B16 — The agent's `compare_sheets` drops every region's text change.** H08 · new.
Expected 20'-0" → 26'-0", F2 → F3 → Actual regions with id, type, bounds, segment_count, shape_ids only. Evidence `H08:mcp-out/11`, `/35`. Cause (confirmed): `agent_tools.py:4617-4626`.

#### Medium

**B17 — Compare noise: cloud arcs as lines, false "misaligned", text-only labels for moved linework.** H01, H02, H04, H05, H07, H08, H09 · KP7.
Repro: Compare on Add 1 A2.1, Add 2 A1.1, Add 1 → Add 2 A2.1, or any H09 sheet.
Expected a handful of regions labelled by what changed; no misaligned note at offset 0,0; clouds and deltas apart → Actual 13 removed / 352 added (one cloud); 17 / 940 (Add 2 A1.1); 4 / 231 for one box move (all 15 H09 sheets); 431 / 154 for a door swing (Rev 2 A2.1); false misaligned on Add 2 A1.1 and A2.1, Rev 2 A1.1, 4 of 5 chain compares, all 15 H09 sheets, not on Add 1 A2.1; labels "text removed: 20′-0″ (+4 more)" for the wall, "text added: '1'" for the delta, "text removed '2'" for a door swing, "removed 104 / added 104" for moved tags; dimension changes repeated as extra regions.
Shots `09`, `10`, `11`, `H02:36`. Cause (confirmed): `revision_compare.py:606-609`, `:682-684`; `revision_api.py:362-370`; `RevisionOverlay.jsx:425`.

**B18 — Schedule compare gives up (A5.1 "2923 added", "text changes are not listed").** H07, H08 · KP7.
Expected "104 FLOOR VCT-1 → LVT-1", "row 111 added" → Actual "0 removed, 2923 added", regions "11 lines", "Revision cloud" x2, "1 lines" x2; false misaligned note.
Shot `12`. Cause (confirmed): `revision_api.py:38` `TEXT_MAX_CHANGES = 40`, `:295` gives up; positional text diff.

**B19 — Vector sheet revised by a scan (or reverse) gives a noise-dominated raster compare even when aligned.** H03 · KP7.
Expected the same clean 4 regions as scan-to-scan → Actual vector→scan 1 region over the plan hitting 7 of 8 takeoffs; scan→vector 17 regions, 15 of them 4-8 px specks; 72 with exact alignment.
Shots `H03:140`, `H03:100`. Cause (reported, not re-checked line by line): `revision_compare.py:737-766` absolute grey levels, `min_blob=4`.

**B20 — False "N possible double counts" after carry, labelled "AI draft · measured twice", with "Trim the newer".** H01, H02, H04, H05, H06, H07, H09 · KP8.
Expected a pending suggestion against its own original is not a double count; no "AI draft" without AI → Actual "4 possible double counts · about $4,210" (also 2, 5, 6, 7, 13, 15, 19); "Trim the newer" / "Remove the newer" would delete the suggestion; flags clear only after every suggestion is kept.
Shots `13`, `14`. Cause (confirmed): `overlap_guard.py:530` `ai = origin.reviewed is False`; `find_overlaps` (`:585`) has no `replaces_shape_id` exclusion; `overlap_api.py:110`; `quantityQa.js:67`.

**B21 — "Change since" table: unrounded floats, English headers, no role or units, count ≠ rows.** H06, H07 · KP10.
Expected rounded quantities with units, material/labor labels, translated headers, matching count → Actual "100.80000000000001", "3527.999748 → 3689.999685 · 161.99993700000005"; two identical VCT-1 rows with no role; ITEM / QTY BEFORE / ... in es and de; "4 measure changes" over 3 rows.
Shots `15`, `17`. Cause (confirmed): `AddendaPanel.jsx:92` (`diff.measures.length`), `:93` (literal headers), `:94` (raw values, "Needs quantity", "Unpriced"); `estimate_diff.py:118`.

**B22 — A $0 estimate at record time makes "Change since" present the whole later takeoff as the addendum's change.** H06 · KP10.
Expected "the estimate was empty when this was recorded" → Actual "Bid $0.00 → $4,782.40 · 2 measure changes" (rows 0 → 672, 0 → 640). With no estimate at all no baseline is banked, which is fine.
Shot `16`. Cause (confirmed): `main.py:20243-20250` banks a baseline whenever model bytes exist; `AddendaPanel.jsx:63`.

**B23 — "Change since" says "$0.00 · 0 measure changes" while suggestions are pending, takeoff counts on replaced sheets, or a locked bid has unsent changes; offers Reprice.** H02, H06 · new.
Expected "quantities not updated yet: N suggestions pending, N takeoffs on replaced sheets, N canvas changes not in the locked estimate" → Actual empty table; on a locked bid Reprice saves an identical Bid #2.
Shots `H02:39`, `H06:57`. Cause (confirmed): `AddendaPanel.jsx:63-68` diffs the estimate model only.

**B24 — Change-order lines, editor and PDF carry float noise and no currency format.** H06 · KP10.
Expected 100.8 sf and $6.10 → Actual editor "100.80000000000001", "96.0", "-105.6"; PDF "100.80000000000001 sf 3.25 327.60", "-105.6 sf 6.1 -644.16".
Shots `22`, `H06:C-CO-001-pdf-page1`. Cause (confirmed): `ledger_api.py:59-63` prints raw fields; quantity from `estimate_diff.py:118`.

**B25 — The addendum file joins the plan set before it is recorded; the bid set stays tickable; the tick is lost on reload.** H01, H02, H03, H05, H06, H07, H09 · KP2.
Expected pages held "to be recorded"; only dropped and unclaimed non-base files offered → Actual Plan set 6 → 8 (11, 18; 60 → 75); narrative page joins as a sheet; clinic_bid_set.pdf tickable even after recording and accepted by the server; after reload the dropped file is unticked and Record is disabled with no reason.
Shots `02`, `08`, `H01:41`. Cause (confirmed): `AddendaPanel.jsx:144-155` plain `api.uploadDocuments`; `:138` `unclaimed` includes the bid set; `:153` tick in React state only; `addenda.py:259-276` does not refuse the base set.

**B26 — No prompt when an upload re-issues existing sheet numbers; no Foreman addenda mission (and the guide is off when signed out).** H01, H02, H04, H09 · KP14.
Expected "7 sheets in this file re-issue A0.1, A1.1 ... Record it as an addendum/revision?" → Actual nothing; Plan set grows silently (11 → 18, 60 → 75); `/api/guide/flow` `{enabled:false, reason:"signed_out"}`.
Shots `21`, `H02:24`. Cause (confirmed): `main.py:1963` `_link_revision` only on a file-name collision (callers `:2195, :2242, :2347, :2488`); `setup_guide.py:82-83`; 19 missions, none on addenda; the `documents` mission promises "the changed sheets are marked" (`setup_guide_flow.json:1695`), which is untrue for a differently named file (D11).

**B27 — Plan Indexer upsell covers the free flow (Documents, canvas, Revisions table).** All 9 · KP1.
Expected no upsell over a free workflow, or dismissible and stays dismissed → Actual "Add Plan Indexer" card at the top of Documents (also Addenda) and floating over the lower middle of the canvas; covered rooms during review (H06) and the Revisions table (H01); untranslated in es/de.
Shots `01`, `28`. Cause (confirmed): `DocsTab.jsx:460, 470, 242`; `PlanIndexProgress.jsx:73-81` (exact floating mount not pinned).

**B28 — Plan set does not refresh when the free reader finishes numbering.** H01, H09 · new.
Expected cards regroup once `/plan-index` has numbers (API had all 60 at 1.98 s) → Actual "Unnumbered 60 sheets · Scale not read" after 240 s until reload; after an upload the tab says 75 while groups list 60.
Shots `H09:09`, `21`. Cause (confirmed): `DocsTab.jsx:438-444` re-fetches only on `[id, sig, planIndex?.state, docs.length]`, none of which change.

**B29 — New takeoff can be drawn on a sheet an addendum superseded, and it counts.** H02 · new.
Expected refused or warned, as for page-edit supersession → Actual a 346 SF VCT-1 rectangle saved and counted; only the existing banner hints.
Shot `30`. Cause (confirmed): `page_tools_api.py:99-106` checks only `superseded_reason == "page_edit"`.

**B30 — A carry cannot be undone on the canvas; only Delete record reverses it.** H05 · new.
Expected one undo step → Actual "Nothing to undo"; Delete record restores exactly but discards the record and pairing.
Shots `H05:54`, `H05:52`. Cause (confirmed): `SlipSheetDialog.jsx:48-58` pushes no history entry; `undo_carries` wired to delete only (`main.py:20330`).

**B31 — Delta ledger totals by measured unit, not condition or priced unit.** H05, H07 · new.
Expected per-condition before/after/change in priced units → Actual "SF 10,166.56" = 5,366.56 roof + 4,800 floor; drywall in LF not wall SF; slab in SF not CY; FIX-A and FIX-B one EA row.
Shots `H07:53`, `H05:42`. Cause (confirmed): `revision_compare.py:1255-1273` `shape_quantity` uses `measure_role` only.

**B32 — Ledger shows +640 SF new flooring after 104/105 are redrawn; true and estimate change 0.** H07 · new.
Expected VCT 640 → 640 → Actual "SF 9,526.56 → 10,166.56 +640", rows "0 → 416", "0 → 224". Shot `H07:113`. Cause (unconfirmed): "before" built from the `replaces_shape_id` chain, so deleted carried shapes drop out (deleted through the API in this run).

**B33 — Estimate "Keep all · N suggestions" keeps nothing when suggestions are revision-flagged.** H05, H07 · new.
Expected kept, or the button explains review on the canvas → Actual toast "Only flagged suggestions are left: look at them on the canvas before keeping them."; label unchanged.
Shots `H05:59`, `23`. Cause: confirmed `components/assistant/keepSuggestions.js:18`; label count reported (`lib/proposalReview.js:101`).

**B34 — Picker search finds nothing for a sheet number or the label it displays.** H01, H04, H09 · KP3.
Expected A1.03 or "p.3" finds the earlier sheet (placeholder promises it) → Actual "No earlier sheet matches"; only "large_set_60.pdf#3" matches.
Shots `04`, `H01:51`. Cause (confirmed): `lib/sheetLinkPicker.js:54-58` matches `${sheet_no} ${title} ${sheet_id}`; `sheet_no` null, "p.N" absent.

**B35 — Proposal "Date of Plans", architect and owner read from addendum files.** H04 · new.
Expected Nov 2, 2026 and the bid set's parties → Actual "Date of Plans Nov 16, 2026", BID REQUESTOR "—". Shot `20`. Cause (confirmed): `title_block.py:262-277` reads the first `MAX_FILES = 2` PDFs by name (`:22`), addenda not excluded.

**B36 — Changes-mode zoom re-rasterises on every wheel step.** H09 · new.
Expected smooth zoom (Cross-fade is 60 fps) → Actual vector 51 fps at 1280, 27 at 1920; raster 28 and 14 fps (p95 200 ms, 19 long tasks). Shot `H09:61`. Cause (confirmed): `RevisionOverlay.jsx:151` `view.s` in draw deps; raster reloads images and re-runs the pixel compare (`:126-148`).

**B37 — i18n gaps across Addenda, Compare, Slip-sheet, ledger and canvas (es, de).** H07 · KP10 (headers), else new.
Actual untranslated view tabs, paid card, picker summary, server-generated record labels and snapshot names, "linked", region kinds, "N lines", compare notes, slip-sheet "addendum link" and footer, canvas toolbar; plurals "6 cuantificacións" / "6 Mengenermittlungs"; ledger "Change" as a verb ("Cambiar" / "Ändern"); "$29,146" next to "29.146 US$"; clipped "Aufmaßpositionen".
Shots `17`, `H07:72`, `H07:127`, `H07:147`. Cause: confirmed `RevisionOverlay.jsx:425-427`, `SlipSheetDialog.jsx:15`, `AddendaPanel.jsx:93-94`; reported `es.json:2135`, `sheetLinkPicker.js:27-40`, `DocsTab.jsx:461-466`, server labels in `addenda.py` and `main.py`.

**B38 — Drywall `sides = 2` stored and shown but ignored.** H07 · new.
Expected 7,056 SF and +324 SF for the Add 2 wall → Actual 3,528 SF and +161.999937 SF. Shots `H07:07`, `H07:14`. Cause (confirmed): `main.py:22447-22450` `wall_sf += perimeter_lf * height * mult`; `params.sides` read only by an assembly formula.

**B39 — MCP `compare_sheets` resolves an ambiguous sheet number to the first page silently.** H08 · new.
Expected an ambiguity error listing candidates, or the latest issue → Actual 422 "pick two different sheets" for A2.1/A2.1; `E1.1` resolves to the older bid page, reversing the compare. Evidence `H08:mcp-out/12`, `/43`. Cause (confirmed): `mcp/app/oscompat.js:240` `.find` on the first match.

**B40 — `compare_sheets` gives "before" quantities only; exposure counts untouched takeoffs.** H08 · KP9.
Expected 104: 320 → 416, 105: 320 → 224 → Actual `after: null`, `delta: null`; SF exposure 1,720 includes 108 and 109. Evidence `H08:mcp-out/11`. Cause (reported): `build_ledger` via `revision_api.py:391-393`; no re-measure (root of B04).

**B41 — Free user's Assistant "Open AI takeoff" waits for reading that never happens instead of a paid lock.** H08 · new (against "never degrade silently").
Expected `PaidFeatureLocked` → Actual "The plans aren't read yet ... starts once reading finishes." Shot `H08:08`. Cause (confirmed): `ai_takeoff_api.py:183-184` returns `ready: False` without checking the lock.

#### Low

**B42 — Copy slips: "Before Addendum" hint ignores number and kind; plurals.** H01-H07 · KP5. Expected "Before Addendum 1", "Before Revision 2", "Before ASI 001", "1 page" → Actual always "Before Addendum" (snapshot saved as "Before ASI 001 (auto)"); "1 pages", "1 document pages", "1 supersede nothing", "1 lines", "Moves 1 takeoffs", "1 takeoffs wait"; volume card in SF/SY; "replaced by the fix". Shots `02`, `08`, `10`. Cause (confirmed): `AddendaPanel.jsx:361, 213, 219`; `RevisionOverlay.jsx:425`.

**B43 — Autosend receipt reports room perimeters as LF ("640 SF · 144 LF").** H06 · KP11. Expected "estimate now 640 SF". Shot `19`. Cause (confirmed): `lib/autosend.js:146-150` adds `perimeter_lf` for every item.

**B44 — Unexpected "Scale changed" warning toast after a carry.** H01 only (not H02, H05, H06, H07) · KP11. Actual the toast next to "4 takeoffs need a check" while the result says the same scale holds; H03 saw "Calibration changed — updated 4 takeoffs" twice. Shots `18`, `24`. Cause (probable): `TakeoffCanvas.jsx:6097-6117` fires on a scale-origin or calibration signature change with no quantity move; why only H01 not determined.

**B45 — Compare reachable only from the new sheet's dock and the old sheet's banner.** H01, H04, H06, H09 · KP6. Expected Compare next to pairing and on Plan set cards → Actual dock and banner only; picker offers View and Side by side, which opens only the old sheet. Shots `14`, `H01:62`, `H01:64`. Cause (confirmed): `CanvasDock.jsx:63-66`; no Compare in `SheetLinkPicker.jsx`, `AddendaPanel.jsx`.

**B46 — `e2e/free-addenda.mjs` no longer runs against the local app.** H01 · KP13. Actual fails at `:46` (`/api/login` 401 locally); a copy without the assert timed out at `:61-63`, then failed at `:168` "5 !== 3"; /Sheets/ matches at 1600 px. Evidence `H01:free-addenda*.out`, `H01:121`. Cause (confirmed): `e2e/free-addenda.mjs:45-46, 60, 168`; `canvas.css:1025-1026`.

**B47 — Narrative and ASI form pages offered as earlier sheets and listed as plan sheets.** H02, H04 · KP2. Actual "addendum_02 p.1 Unchanged so far" as a target, an Unnumbered card and a gallery tile. Shot `07`. Cause (confirmed): `addenda.py:155-168` `prior_pool` keeps `document` pages.

**B48 — Gallery calls the Addendum 1 sheet "rev 2"; tooltip says "matched by sheet number" for a hand pairing.** H01. Cause (confirmed): `addenda.py:305` (bid = rev 1); `SheetGallery.jsx:599`. Shot `07`.

**B49 — "Open the new sheet" on a twice-superseded sheet opens another superseded sheet.** H02. Expected the current issue (Rev 2) → Actual Add 2 A2.1 with another banner (works hop by hop). Shots `H02:32`, `H02:33`. Cause (unconfirmed): one-hop `superseded_by`.

**B50 — Canvas header sheet picker lists current and superseded sheets with the same numbers, unmarked.** H02 · KP4. Shot `H02:22`. Cause (unconfirmed): header picker ignores `pageRevs`.

**B51 — Refusal messages show raw sheet keys and say "unlink", far from the clicked button.** H04 · KP3. Actual "Addendum 2 links addendum_02.pdf#2 over addendum_01.pdf#2 — delete or unlink that first" at the panel top. Shot `H04:49`. Cause (confirmed): `main.py:20318-20319`.

**B52 — Compare panel offers to carry takeoffs the Slip-sheet then refuses.** H02 (also H01 "Moves 8" with 4 takeoffs). Shots `09`, `H02:36`. Cause (reported): overlay counts every base shape; `revision_api.py:482-485` counts reviewed only.

**B53 — Slip-sheet apply ~13 s for 15 pairs with one "Carrying…" state.** H09. Actual 12.9 s vector, 13.5 s raster; RSS 345/527 MB; ~0.85 s per sheet. Shot `H09:26`. Cause (confirmed): `revision_api.py:612-622` sequential `compare()` in one request.

**B54 — Raster compare says "changed lines" for pixels and lists page-edge and title-block crop as changes.** H03 · KP7. Actual "84937 changed lines"; region 1 title-block column, region 4 bottom strip. Shots `24`, `H03:40`. Cause (reported): `revisionLedger.js:74`; `revision_api.py:113-117` (`fillcolor=255`, unmasked).

**B55 — Cross-fade blurry when zoomed into a region.** H01. Shot `H01:68`. Cause (unconfirmed): one fixed-resolution image scaled by CSS.

**B56 — Cover sheet A0.1 gets 1/8" from a general note although its title block says NONE.** H01, H02. Shot `H01:02`. Cause (reported): verbatim open-source reader in `frontend/src/lib/os`, kept verbatim per AGENTS.md, so any fix belongs outside `lib/os`.

**B57 — Canvas top bar overflows at 1280 px once revision chips appear.** H09. Actual Notifications at x 1274-1308; header `scrollWidth` 1244 vs `clientWidth` 1216. Shot `H09:80`. Cause (unconfirmed): `.cv-bar-side` has no overflow handling.

**B58 — "Create from takeoff change" with nothing changed creates an empty $0.00 draft CO.** H06. Shot `H06:99`. Cause (reported): `change_orders.py` `create()` writes an order with no lines.

**B59 — Frozen-bid and baseline snapshots tagged pricing source "stub" with a "$1.00 placeholder" note although lines are priced from the cost library.** H06 (API only, not in UI). Cause (reported): `pricing.py:47-58`, `bid_freeze.py:151`.

**B60 — An award with no amount leaves the CO ledger without a contract value and nowhere to enter one.** H06. Actual "No award total recorded". Shot `22`. Cause (reported): `change_orders.py` `contract_value()`.

**B61 — Ledger "Approve" marks a change approved while it says "waiting for your review", keeps nothing, stamps APPROVED seals on the plan, toasts "Not in estimate yet".** H07 · KP11. Shot `H07:103`. Cause (confirmed text): `lib/suggestions.js:477`; approve/keep split not traced.

**B62 — Signed-out Assistant turn answers 503 `no_key` instead of 402 `paid_feature_locked`.** H08. The UI itself shows the correct locked composer. Cause (confirmed): `main.py:26495-26499` `_assistant_gate`.

**B63 — `compare_sheets` compares unrelated or reversed pairs without warning.** H08. Actual 52 regions for bid A1.1 vs E1.1; bid takeoffs reported "new 0 → 320" on the reversed pair. Evidence `H08:mcp-out/38`. Cause (reported): `revision_api.py:316-330` refuses only identical keys.

**B64 — `PUT /canvas/annotations` with a `sheets[]` entry missing `sheet_id` answers 500.** H08. Expected 422 → Actual 500 KeyError, next request reset. Shot `H08:02`. Cause (confirmed): `agent_runtime/candidates.py:42`.

**Also found by code reading only (D07, D11; not hands-on tested, not in the 64):** acknowledgement substring collision ("Addendum 1" vs "Addendum 10", `BidTab.jsx:309,312`, `addenda.py:254`); a void through an addendum link never refreshes the estimate (`addenda.py:358-364` vs `main.py:20369-20388`); narrative-only and spec-only addenda cannot be recorded (`addenda.py:268-277`); `GET /addenda` reopens every page box of every file on each call in free mode (`main.py:20185`, `addenda.py:89-96`); three disagreeing quantity functions; RevisionOverlay has no `aria-modal`, focus trap or Escape handler; the design doc `docs/design/REVISIONS_P0_ADDENDA.md` cited in code does not exist.

### 5.5 Performance (measured)

| Step | 1280x800 | 1920x1080 | Scenario |
|---|---|---|---|
| Create project + upload 60 sheets (0.86 MB) | 192 ms | 200 ms | H09 |
| Free reader numbers 60 sheets (API) | 1.98 s | — | H09 |
| Plan set shows numbers without reload | never within 240 s (B28) | never within 120 s | H09 |
| Addenda upload of 15-sheet re-issue | 144 ms (raster 3.7 MB: 219 ms) | — | H09 |
| Record → picker | 140 ms (raster 120 ms); clinic 0.13-1.01 s | — | H09, H01-H08 |
| Hand-pair one sheet, median of 15 | 167 ms (max 360); raster 162 ms (max 1,050) | — | H09 |
| GET addenda (15 pages, 60 targets) | 19 ms, 18 KB | — | H09 |
| Slip-sheet plan API (15 pairs) | 9-14 ms | — | H09 |
| **Slip-sheet apply, 15 pairs / 30 takeoffs** | **12.9 s vector, 13.5 s raster; RSS 345 / 527 MB** | — | H09 |
| Slip-sheet carry, clinic | 0.07-7.9 s (H01 1.55, H02 5.4/3.9, H03 2.9/4.9/7.9, H04 1.36/3.4/1.9, H05 0.95, H06 ~2.3, H07 3.87/3.39) | — | H01-H07 |
| Compare API per pair, median/max | vector with segments 810/944 ms; without 655/767 ms; raster 904/971 ms | — | H09 |
| Compare dialog click → regions | vector 132 ms, raster 174 ms | 152 / 209 ms | H09 |
| Compare first result, clinic | 0.15-3.0 s (A5.1 schedule 3.8 s) | — | H01-H08 |
| Compare, scan pair, open → result | 6.6-9.6 s (9.6-12.6 s with client pixel layer) | — | H03 |
| Align by 2 points incl. clicks | 15.0-18.6 s | — | H03 |
| Changes-mode 12-step wheel zoom | vector 51 fps; raster 28 fps | **vector 27 fps; raster 14 fps** (B36) | H09 |
| Changes-mode drag-pan | vector 60, raster 58 fps | 35 / 36 fps | H09 |
| Cross-fade sweep / zoom | 60 / 60 fps | 60 / 60 fps | H09 |
| Open Delta ledger tab | ~850 ms | ~850 ms | H09 |
| Canvas cold open, 75-sheet project | 1.10 s element / 3.12 s settled | 0.75 / 3.08 s | H09 |
| Canvas sheet switch, median of 10 | 420 ms (max 862) | 551 ms (max 717) | H09 |
| Gallery open → 75 thumbnails | 3.51 s | 3.15 s | H09 |
| MCP `compare_sheets` per pair | 0.7-4.3 s | — | H08 |
| First autosend after drawing | ~6-8 s of canvas idle | — | H06 |

**Not exercised by any scenario:** the in-app Assistant's `compare_sheets` (needs sign-in; H08 used MCP with the gate off), One-click fill against new walls (H05 could not find its entry point), the Foreman guide UI (off when signed out), keeping suggestions on a $0-baseline project, and whether the free on-device OCR numbers scanned sheets (H03's run hit its 280 s cap; the model download dialog offers "up to 39.5 MB").


---

## 6. Ranked build plan

Effort: **S** = up to 2 days, **M** = 3-7 days, **L** = 8-20 days, for one engineer who knows the codebase, including tests. Tier follows AGENTS.md (section 7). Every item's tests use fictional fixtures (the clinic set and the 60-sheet set already exist under `handson/fixtures`; they should move into `e2e/revision-fixtures.py` style generators in the repo). "e2e" means a Playwright script under `e2e/` run in CI against a free local build.

### Phase 0 — quick fixes (about 3-4 weeks in total; ship in this order)

**0.1 Stop the change-order re-bill (B01).** S, 1-2 d. Free.
- What: in `change_orders.create`, when `from` is an addendum baseline and the latest frozen bid was taken after that baseline, use `bid:N` as the baseline (or refuse with "Bid #1 already includes Addendum 1"); in `AddendaPanel.jsx:75,97` hide "Create change order" for such addenda and link to Purchasing's "Create from takeoff change". Refuse an empty CO (B58).
- Why: H06 CO-001 -$616.62 on a $7,600 award that already contained the change; the $0-baseline variant would bill $4,782.40.
- Files: `backend/change_orders.py:313-320`, `frontend/src/components/AddendaPanel.jsx:63-102`, `backend/bid_freeze.py` (expose freeze time), `backend/tests/test_change_orders*.py`.
- Acceptance: (1) H06 project C replay: after award, the addendum panel shows no Create button, or creating returns a CO whose total is $0.00 and whose baseline is `bid:1`; (2) a project whose bid #1 predates Addendum 1 still creates a CO from the addendum baseline with the expected -$616.62 lines; (3) "Create from takeoff change" with nothing changed returns 409 "Nothing changed since bid #1" and writes no CO.

**0.2 Make acknowledgement explicit (B07 and the substring collision).** S-M, 2-3 d. Free.
- What: remove `addenda.acknowledge` from the record write (`main.py:20262`), from agent `record_addendum` and from `mail_ingest/apply.py:136-144`; record creates a *pending* acknowledgement; the Proposal and the Addenda record show "Addendum 2 recorded — not acknowledged on the proposal [Acknowledge]"; store acknowledgements keyed by record id with label and date ("Addendum No. 2 dated 2026-11-16", the form bid forms ask for [S140]); delete removes the record's acknowledgement; whole-token matching in `BidTab.jsx:309-312` and `addenda.py:254`; the bid gate blocks send while any recorded addendum is unacknowledged and warns on gaps in numbering ("1 and 3 recorded; 2 missing").
- Why: A701 §3.4.4, FAR 14.405, GAO B-233986 and B-250442 [S132][S137][S138][S139]; the acknowledgement must be the bidder's own act. Measured in all nine scenarios.
- Files: `backend/main.py:20255-20335`, `backend/addenda.py:249-256`, `backend/mail_ingest/apply.py`, `backend/agent_tools.py:2445-2450`, `backend/bid_gate.py:116-135`, `frontend/src/pages/project/BidTab.jsx:300-460`, `backend/tests/test_addenda.py:202,334` (change deliberately; AGENTS.md: do not weaken tests, so these become tests of the new rule).
- Acceptance: (1) record Addendum 1 → `project.addenda` unchanged, `GET /addenda` shows `ack: "pending"`; (2) Acknowledge → the proposal PDF prints "Addendum No. 1 dated Nov 16, 2026" once (idempotent); (3) delete the record → the line disappears from the proposal and preview; (4) with "Addendum 10" acknowledged, "Addendum 1" reads unacknowledged, and unticking Addendum 1 leaves Addendum 10; (5) agent `record_addendum` leaves acknowledgements untouched; (6) send gate lists "Addendum 2 not acknowledged" and blocks until ticked.

**0.3 Opaque Slip-sheet dialog (B08).** S, 0.5 d. Free.
- What: scope the `workspace.css:230` rule to the record block's class, or render `SlipSheetDialog` through a portal.
- Acceptance: computed background of `.slp-dialog` opened from Documents > Addenda equals the canvas path's at 1280/1440/1600/1920; screenshot diff in e2e.

**0.4 No false double counts and no "AI draft" for carried suggestions (B20).** S, 1-2 d. Free.
- What: in `overlap_guard.find_overlaps` skip pairs where one shape's `origin.replaces_shape_id` or `origin.carried.from_shape` is the other, and keep `reviewed: false` suggestions out of `summary.open` (return them as `pending`); derive "AI" from `origin.actor` starting with `agent:` only (`overlap_guard.py:530`, `overlap_api.py:110`); label carried items "Carried from A2.1 · check after revision"; never offer "Trim/Remove the newer" for `proposal_id == "revision-check"` (`CanvasQualityLayer.jsx:304`); feed page lineage into `sheet_info.superseded`.
- Acceptance: carry Addendum 1 with 4 crossing takeoffs → `summary.open == 0`, no chip; a genuine duplicate drawn by hand on the new sheet over a kept carried shape still flags; no string "AI draft" appears in the DOM after a carry with no agent.

**0.5 Revisions panel ignores unkept suggestions (B11).** S, 0.5 d. Free. `frontend/src/lib/revisions.js:136-139`, `lib/totals.js:273`. Acceptance: after a carry with nothing kept, More > Revisions compare "Estimate before Addendum 1" → Current shows no change, matching the Estimate.

**0.6 Honest "Change since" table (B21, B22, B23, B24 formatting).** S, 2 d. Free.
- What: round server-side to unit precision and keep `raw_*` for export (`estimate_diff.py:117-118`); show units and material/labor role; `tx()` headers and "Needs quantity"/"Unpriced"; headline counts `lines`, with measures labelled separately; "Show all N" instead of the silent 50 cap; when the baseline estimate total was $0 or had no takeoff, say "No priced estimate existed when Addendum 1 was recorded; showing totals, not changes"; when suggestions are pending, takeoff counts on replaced sheets, or a locked bid has unsent canvas changes, say so above the table and do not offer Reprice; money-format CO editor and PDF lines (`ledger_api.py:59-63`).
- Acceptance: H06/H07 replays render "100.8 SF", "+162 SF", "$6.10"; es/de headers translated (i18n catalogue keys present); headline count equals row count; H06 project D shows the empty-baseline sentence and no $4,782.40 "difference"; H02 state shows "7 suggestions pending · 7 takeoffs on replaced sheets".

**0.7 Copy and label fixes (B42, B43, B17 labels, B48, B51).** S, 1 d. Free.
- What: hint "Before {kind} {number}" from `form.kind`/`form.number` (`AddendaPanel.jsx:361`); plurals via the i18n plural helper (`:213,219`, `RevisionOverlay.jsx:425-427`); pass the true region kind so linework regions read "N changed lines · text …" (`RevisionOverlay.jsx:426`); autosend receipt counts LF only for linear conditions (`autosend.js:146-150`); gallery "rev" counts from the addendum ("Add 1"), tooltip says "paired by hand" for hand links (`SheetGallery.jsx:599`); refusal messages name sheet numbers and the button ("Addendum 2 replaces this A2.1 — undo that pairing first") next to the clicked control (`main.py:20318-20319`).
- Acceptance: unit tests on each string for n = 1 and n = 2 in en/es/de; H01 replay shows region 1 "… changed lines · text removed 20'-0"".

**0.8 Confirm the scale when a person carries (B03).** S-M, 2-3 d. Free.
- What: when the carry is run by a person and the alignment scale is 1 (or the person aligned by two points and refinement was accepted), store `scale_origin.confirmed: true` with `method: "slip_sheet"` and the actor; compute `_same_drawing_scale` on non-annotation linework (after 2.1) or on matched length; reword `calibration.py:139-145` to name who set the scale ("carried from Addendum 1 by Local estimator"); show an amber state on the Scale chip when unconfirmed.
- Acceptance: H02 Rev 2 and H04 Add 2/ASI replays: carried sheets confirmed, `POST /canvas/commit` 200, room 101 keeps 480 SF; H03 scan pair with a 1.5 % scale still asks for confirmation, and the chip shows it; no message contains "an agent" when no agent ran.

**0.9 Upload hygiene in the Addenda panel (B25 part, B47).** S, 1-2 d. Free.
- What: list only files uploaded in this session or not yet claimed and not the project's base set under "Files this addendum delivered"; reject the base set server-side (`addenda.validate_files`, `addenda.py:259-276`); persist the tick; give Record a visible disabled reason; drop `document` pages from `prior_pool` targets (`addenda.py:155-168`).
- Acceptance: after dropping addendum_01.pdf, `clinic_bid_set.pdf` is not listed; POST /addenda naming it returns 422; reload keeps the tick; addendum_02 p.1 is not offered as a target.

**0.10 Chain integrity (B09, B10).** M, 3 d. Free.
- What: order records by issue date then number (not list position) in `prior_pool` (`addenda.py:136-170`), or insert re-recorded records at their issue position; refuse `unlink`/`mark_new` while a later record links over the page, with the same message as Delete (`addenda.py:340-350`); when an unlink is allowed, call `revision_api.undo_carries` for that pair.
- Acceptance: H04 steps 18-20 replay: Undo on Add 2 A1.1 is refused with "ASI 001 replaces this A1.1"; deleting and re-recording Add 1 restores Add 2's ability to pair over it; lineage reads rev 1-4 again.

**0.11 Guard superseded sheets (B29).** S, 1 d. Free. Extend `page_tools_api.py:99-106` to addendum lineage: warn (do not hard-block, because estimators sometimes finish takeoff on the old sheet before carrying) with "This sheet was replaced by A1.1 (Revision 2). Draw there?" Acceptance: drawing on bid A1.1 after Rev 2 shows the dialog; choosing "Draw anyway" saves and records the reason.

**0.12 Move the upsell inline (B27, B41, B62).** S, 1-2 d. Free UI change; paid features unchanged.
- What: do not render `ReadStatus`/`PaidFeatureLocked` as a page header on Documents > Addenda or over the canvas (`DocsTab.jsx:460,470`, `PlanIndexProgress.jsx:73-81`); show "Auto-read titles and scanned sheets: Plan Indexer · Add" inline on the pairing rows the free reader left blank; make the canvas card dismissible and remember it; `ai_takeoff_api.py:183-184` returns the lock when locked; `_assistant_gate` returns 402 `paid_feature_locked`.
- Acceptance: free user, Documents > Addenda and any canvas sheet: no element with the Plan Indexer card covers the drawing (bounding-box check); Open AI takeoff shows the locked card; `POST /api/assistant/stream` signed out → 402.

**0.13 e2e back to green and into CI (B46).** S, 1-2 d. Free.
- What: give the canvas Sheets button a stable `aria-label` and `data-testid`; replace the `/api/login` assert with the local-session flow; update the region expectation to the fixture's true count (and later to the post-2.1 count); add a workflow job that builds the frontend, starts a free local server and runs `e2e/free-addenda.mjs` plus a 60-sheet variant.
- Acceptance: CI job passes on main at 1280 and 1600 px; deliberately breaking the Sheets label fails it.

**0.14 Agent truth parity, part 1 (B16, B39, B63, B64).** S, 1-2 d. Free (MCP) / paid (in-app).
- What: keep `text_changes` (capped) and sheet numbers in `_view_sheet_compare` (`agent_tools.py:4617-4626`); in `oscompat.js:240` refuse an ambiguous sheet number with the candidate list, or default to the current issue; warn on pairs that are not in one lineage or are reversed (`revision_api.py:316-330`); 422 not 500 on a missing `sheet_id` (`candidates.py:42`); correct the stale tool descriptions (`agent_tools.py:2414`, `record_addendum` claim to read numbers).
- Acceptance: H08 replays: A2.1 bid → Add 1 returns "20'-0" → 26'-0""; `sheet_b: "E1.1"` returns an ambiguity error listing bid p.5 and addendum_02 p.4; bid A1.1 vs E1.1 returns a warning field.

**0.15 Estimate quantities that block deltas (B14, B38, B35).** S-M, 2-3 d. Free. Volume conditions emit `volume_cy` only (`engines/takeoff.py:1442-1464`, `main.py:22489-22500`); wall-area runs on Area conditions emit wall SF (`main.py:22451-22457`); honour `params.sides` (`main.py:22447-22450`); title-block date and parties from the earliest non-addendum file (`title_block.py:262-277`). Acceptance: FTG-F2 shows 8.89 CY priced; GWB-1 with sides 2 shows 7,056 SF; proposal Date of Plans Nov 2, 2026 with addenda recorded.

### Phase 1 — discoverability and trust (about 6-7 weeks)

**1.1 Free sheet numbers throughout the addenda flow (B02, B34, gate).** M, 4-5 d. Free (subject to the owner decision in §8).
- What: when the Plan Indexer is locked, `addenda.file_pages` and `revision_api._pages` read `os_reading.sheet_numbers()` / `peek_file_pages` (no Plan Indexer code on that path, per AGENTS.md); `_addenda_payload` stops writing `None` over a resolved number (`main.py:20194`, `plan_index.py:1065-1068`); rows display "A2.1 · addendum_02 p.2"; equal numbers become `status: "suggested", match.by: "sheet_number (open-source reader)"`, never auto-confirmed; picker search matches the displayed label and the read number (`sheetLinkPicker.js:54-58`); the send gate, link targets and agent tools carry numbers; titles stay blank with the inline Plan Indexer hint.
- Why: AGENTS.md lists sheet numbers as free; incumbents pair by number on upload [S83][S91][S96][S99]; H09 needed 15 hand pairings.
- Acceptance: H02 Addendum 2: 3 of 4 rows suggested by number, A2.2 unread-new; one click "Confirm 3 suggested pairs"; H09: 15 suggested of 15; search "A1.03" finds it; no `plan_reading.require()` call on the path (assert with the paid-code guard pattern); `scripts/check_paid_code.py` passes.

**1.2 Revision-aware upload and staged addenda (B25, B26; KP2, KP14).** M, 5 d. Free.
- What: on any plan upload (Documents Upload, New project additions, Addenda drop), run the free numbers on the new file before its pages join the plan set; if any collide with live sheets, show "This looks like a revision. 7 of 7 sheets re-use numbers already in this project (A0.1, A1.1 …). ( ) Record as Addendum [2] dated [..] ( ) Add as new sheets"; addendum files stay `staged` (excluded from the Plan set, gallery and header picker) until recorded or explicitly added; dispatch `ot:revision-detected` for the guide.
- Why: Procore Review and Confirm, Fieldwire's blocking conflict banner, CCTO's match-before-save, Bluebeam Sets [S83][S99][S44][S9].
- Files: `backend/main.py:1963` (`_link_revision`) and its upload callers `:2195, :2242, :2347, :2488`; `backend/os_reading.py:502-505`; `backend/addenda.py` (a `staged` state); `frontend/src/components/AddendaPanel.jsx:138-155`; `frontend/src/pages/project/DocsTab.jsx`; a new revision-detected dialog component; `e2e/` large-set script.
- Acceptance: uploading revision_2_full_set.pdf through Documents > Upload opens the dialog listing 7 numbers within 3 s; choosing Record opens the prefilled form with the file ticked and the bid set absent; Plan set count stays 11 until Record; choosing "Add as new sheets" adds them and records the choice; the 15-sheet re-issue on the 60-sheet set behaves the same at 1280 px.

**1.3 Revision state wherever sheets are listed (B06, B28, B49, B50, B57).** M, 5-6 d. Free.
- What: merge `addenda.lineage()` into `plan_index` `superseded_by` (`plan_index.py:1206/1232/1253`) so `currentSheetCount` and `sheetsByDiscipline` (`projectWorkspace.js:179,184`) hide superseded pages; render a "Rev 2 · Addendum 2, 12/04" chip and "Replaces A2.1 (Bid set)" line on cards (revive `SheetIndexTable`'s Rev column or add it to `SheetCard`); fold superseded issues under "Superseded (n)" per discipline with Compare and Open old; mark superseded entries in the canvas header picker; the banner links to the tip of the chain; Plan set refreshes when the free pass finishes (`DocsTab.jsx:438-444` deps include the free-read state); fold the canvas top bar into an overflow menu at 1280 px.
- Acceptance: H02 final state: "Plan set 7", each card with its Rev chip, "Superseded (11)" folded; bid A2.1 banner "Open the current sheet" opens Rev 2; H09: numbers appear in under 5 s without reload; Notifications visible at 1280 px.

**1.4 Compare from everywhere, and alignment that sticks (B45, B13).** M, 4 d. Free.
- What: "Compare" on the addendum record ("Compare 6 changed sheets"), in the picker on every paired row, on Plan set cards with a predecessor, in the header picker and via Shift+C; on open, preselect the immediate predecessor (ACC preselects the same sheet from another version set [S94]); persist a person's two-point alignment per pair in the project and reuse it in Compare, ledger and carry; warn before carrying a pair whose alignment confidence is low.
- Files: `frontend/src/components/AddendaPanel.jsx`, `SheetLinkPicker.jsx`, `SheetGallery.jsx`, `CanvasDock.jsx:63-66`, `RevisionOverlay.jsx:62,77`, `SlipSheetDialog.jsx:51`, `frontend/src/pages/TakeoffCanvas.jsx:14608,15266`, `frontend/src/pages/project/DocsTab.jsx`; `backend/revision_api.py` (persist the alignment per pair; `compare` `:316`, `apply` `:592`).
- Acceptance: from Documents > Addenda one click opens Compare on the first changed pair; H03: after a two-point align and reopen, 4 regions remain; carrying from Addenda uses that alignment (room 101 lands within 1 pt of truth).

**1.5 Foreman "Addendum in" mission (B26).** S-M, 2-3 d. Free.
- What: add the four-step mission from D12 §4 (record → pair → compare → carry, ending "nothing is acknowledged until you say so"), offered on `ot:revision-detected` and on the Addenda route; add `data-guide` anchors; fix the `documents` mission's "changed sheets are marked" line until 1.3 ships; when signed out, show a one-line "The guide needs a free Kentucky AI account" instead of silence (or enable missions that need no account; owner decision).
- Files: `backend/setup_guide_flow.json` (new mission; fix `:1695`), `backend/setup_guide.py:82-83`, `frontend/src/guide/` (`GuideHost.jsx`, `anchors.js`, `logic.js`), `data-guide` anchors in `AddendaPanel.jsx` and `RevisionOverlay.jsx`.
- Acceptance: guide flow JSON validates; a Playwright run with a signed-in test account completes the mission on the clinic fixtures; the mission never ticks acknowledgement.

**1.6 Addendum records that match real addenda (D07).** M, 5 d. Free.
- What: allow a record with no plan file; add items `{kind: drawing | spec_section | bid_form | qa | date_change | general, sheets[], spec_sections[], text, priced, impacts_takeoff}`; affected sheets and six-digit spec sections as free multi-selects, pre-filled from a regex over the addendum's own page text (free page text); status received → read → priced → subs notified → acknowledged; a sketch kind that attaches to a sheet without superseding it; a bid-day checklist on the Proposal.
- Why: two of four public addenda read had no drawings [S141][S143]; practice logs exactly these fields [S144].
- Files: `backend/addenda.py:38` (kinds), `:259-277` (`validate_files`), `:249-256` (acknowledgement), `backend/main.py:20214-20270` (`POST /addenda`), `backend/bid_gate.py:116-153`, `frontend/src/components/AddendaPanel.jsx`, `frontend/src/pages/project/BidTab.jsx:300-460`, `backend/tests/test_addenda.py`.
- Acceptance: record "Addendum 3 — bid date moved to 12/18" with no file; it appears in the acknowledgement list as pending; the Missouri-style text "Section 088000 – GLAZING a. ADD Article 2.3(A)(7)" and "A-111 – Revised Keynote 6" pre-fills 08 80 00 and A-111 as suggestions.

**1.7 i18n and accessibility sweep for revision surfaces (B37).** M, 3-4 d. Free.
- What: wrap every literal in `AddendaPanel.jsx`, `RevisionOverlay.jsx`, `SlipSheetDialog.jsx`, `RevisionsPanel.jsx`, `DocsTab.jsx:461-506`, `sheetLinkPicker.js:27-40`; server returns codes plus params for record labels, snapshot names, notes and reasons, rendered client-side; split the "Change" noun/verb key; one number format per page; `aria-modal`, focus trap and Escape on RevisionOverlay; `tabpanel` roles; keyboard-focusable region boxes; accessible name on the Sheets button.
- Acceptance: H07's audit script reports zero English strings with a catalogue entry in es and de on all revision views; axe-core passes on the overlay.

**1.8 Undo a carry (B30).** S-M, 2 d. Free. Push one history entry per carry run that calls `undo_carries` for that run; Ctrl+Z after a carry restores shapes and suggestions without deleting the record. Files: `frontend/src/components/SlipSheetDialog.jsx:48-58`, the canvas history in `frontend/src/pages/TakeoffCanvas.jsx`, `backend/revision_api.py:755` (`undo_carries`, keyed by carry run instead of page). Acceptance: H05 replay: Undo after carry returns geometry byte-identical to the pre-carry snapshot; the record and pairing remain.

### Phase 2 — smarter compare and carry (about 10-12 weeks)

**2.1 Path-level annotation classes and honest compare statistics (B17).** L, 8-10 d. Free.
- What: pass curve flags and drawing ids through `_vectors` (`revision_api.py:78-87`); build path objects; classify clouds, delta tags and the title-block/revision-table band before matching (§4.2); remove them from `added`/`removed`; emit `hints[]` (cloud polygons with their delta label) and `sheet_issue_changes[]`; cluster linework by ink distance and attach clusters to enclosing clouds; report changed length in feet at the sheet scale; replace the lopsided test with matched-length fraction plus anchor residual and show confidence in the Alignment section; join text to regions by containment and nearest ink, and put 1-2 character non-tag strings in a "minor text" bucket; rank "changes outside any cloud" first.
- Why: D09 reproduction and B17 measurements; Nomic and Datagrid sell exactly this noise reduction [S117][S119].
- Acceptance (fixtures to add, fictional): a cloud around a moved wall plus delta "1" → `added` excludes all cloud chords, one region "linework moved ~6 ft · inside cloud Δ1", no misaligned note; a cloud with nothing inside → one hint, zero changes; an unclouded change → listed first as "outside any cloud"; a title-block date change → `sheet_issue_changes` only; a sparse sheet under 50 lines with a cloud → no misaligned note; H09 one-box move → "1 change, 8 ft x 6 ft moved", no note on any of 15 sheets.

**2.2 Words for what changed: dimensions, moved objects, schedules (B18).** M-L, 6-8 d. Free.
- What: dimension pairs (feet-inch text with nearby ticks) reported "20'-0" → 26'-0""; moved-object detection by voting a single translation between removed and added sets ("wall moved 6'-0" east"); row-aware schedule diff keyed on the first cell ("104 FLOOR VCT-1 → LVT-1", "row 111 added"); raise or remove `TEXT_MAX_CHANGES` for schedules and diff title-block and notes text separately.
- Files: `backend/revision_compare.py` (new dimension/move passes beside `attach_text_changes` `:1212`), `backend/revision_api.py:38-43, 273-307` (text diff limits, `_add_text_changes`), `backend/sheet_image.py:454` (`extract_sheet_text`), `frontend/src/lib/revisionLedger.js:62-74`, `frontend/src/components/RevisionOverlay.jsx:425-427`.
- Acceptance: Rev 2 A5.1 lists exactly those two changes; Add 1 A2.1 region 1 reads "wall moved 6'-0" east; dimension 20'-0" → 26'-0""; Rev 2 S1.1 reads "F2 → F3".

**2.3 Scans: real alignment and clean pixel diffs (B12, B19, B54).** L, 8-10 d. Free.
- What: after phase correlation, estimate rotation and scale (ECC on a pyramid, or feature matching restricted to a similarity model and anchored on grid bubbles and the title block); report failure honestly with "Align by 2 points" inside the message; normalise paper and ink before the raster diff, raise `min_blob` by DPI, mask page edges where either page has no paper; say "changed pixels" for raster entries.
- Files: `backend/revision_api.py:97-133` (`_raster_diff`: warp and `estimate_shift` call), `backend/revision_compare.py:706` (`estimate_shift`), `:737-766` (`diff_raster`), `frontend/src/lib/revisionLedger.js:74`.
- Acceptance: H03 scan pair auto-aligns to within 0.1° and 0.2 % and finds the 4 true regions without manual picks; vector→scan pair yields under 6 regions after alignment; no title-block column or border-strip region.

**2.4 Carry through chains and consistent counts (B05, B52).** M, 4 d. Free.
- What: when a page in the incoming set supersedes a page that itself superseded pages carrying counted takeoff, offer those takeoffs (follow lineage to the root); move or re-base pending suggestions to the new tip; make Compare's "Moves N takeoffs" use the same pool as `plan()`.
- Files: `backend/revision_api.py:458-532` (`plan`, incl. `:482-490`), `:592-754` (`apply`, incl. `:632-638`), `backend/addenda.py:279-312` (`lineage`), `frontend/src/components/RevisionOverlay.jsx` ("Moves N takeoffs").
- Acceptance: H02 replay: the Revision 2 carry reaches Rev 2 A2.1 with the 7 bid-sheet takeoffs; no suggestion remains on a superseded page; the send gate clears.

**2.5 Fit states, recomputed quantities and a condition-based ledger (B04 interim, B15, B31, B32, B40).** M, 5-7 d. Free.
- What: drop `computed` from carried copies and recompute with the shared ruler (`canvas_metrics.recompute`); every carried item gets a state (moved / needs re-measure / lost); a crossing shape shows "320 SF (old outline) → ? (re-measure)", never "320 → 320"; the ledger groups by condition in its priced unit (wall SF with sides, CY, EA per condition) and lists changes that touch no takeoff in count-relevant regions as "possible new items" without a check mark; "before" survives deletion of carried shapes; one quantity function replaces the three.
- Files: `backend/revision_api.py:686-712`, `backend/revision_compare.py:1255-1273` (`shape_quantity`), `:1284` (`build_ledger`), `:1359-1360`, `backend/canvas_metrics.py`, `frontend/src/lib/revisionLedger.js`, `frontend/src/lib/revisionView.js`, `backend/agent_tools.py:4617-4626`.
- Acceptance: H05/H07 replays: ledger rows "FLR-1 104 320 SF (old) · needs re-measure"; E1.1 shows "possible new items: 6 in regions 3, 5"; A1.1 ledger shows ROOF-1 and flooring in separate rows; after redraw VCT-1 reads 640 → 640; MCP `compare_sheets` hits carry `after` and `state`.

**2.6 Carry with re-fit (B04, the differentiator).** L, 12-15 d. Free (on-device geometry built from free manual tools).
- What: D10's algorithm (§4.7): support test per edge, edge-offset re-fit for areas, One-click flood cross-check (IoU at least 0.9), leg snapping for runs, chamfer re-location for counts plus Symbol Sweep inside changed regions; proposals stay suggestions with one-click "Keep 416 SF (was 320)"; both outlines drawn.
- Why: no competitor or paper documents re-fit (§2, §4.7); users' strongest pain is redrawing after a revision [S34][S31].
- Files: a new `backend/revision_refit.py` called from `revision_api.apply` (`:592`); `backend/revision_compare.py:979-983` (carry); `backend/canvas_metrics.py`; the One-click flood (`frontend/src/lib/oneclick.js`; the verbatim `frontend/src/lib/os/oneclick.ts` must stay untouched per AGENTS.md); `scripts/test_*.mjs` and `backend/tests/` fixtures.
- Acceptance: clinic Addendum 1: 104 proposes 416 SF and 105 224 SF within 1 %, state `refit`; Addendum 2: 109 proposes 270 SF and the split proposes a new 270 SF 111 area as `new`; ASI: 101 proposes 400 SF; Rev 2: footing C-3 proposes 25 SF; a freehand allowance area not on linework stays `moved` or `uncertain`, never silently refit; total runtime for the 15-sheet re-issue under 20 s.

**2.7 Performance (B53, B36, B55).** M, 3-4 d. Free.
- What: run per-pair compares in a worker pool and stream progress ("Carrying 7 of 15 · A1.07") from slip-sheet apply; Changes-mode zoom applies a CSS transform during the gesture and re-renders once on idle; render cross-fade at the zoomed resolution.
- Files: `backend/revision_api.py:612-622`, `frontend/src/components/SlipSheetDialog.jsx`, `frontend/src/components/RevisionOverlay.jsx:126-151`.
- Acceptance: 15-pair apply under 6 s on the H09 machine with per-sheet progress; Changes-mode zoom at 1920 px holds 50 fps vector and 40 fps raster; no re-download of page images on zoom.

**2.8 Whole-addendum compare report and saved compares.** M, 4 d. Free to generate.
- What: from the addendum record, export a PDF/CSV per addendum: sheets, change regions with words, takeoffs touched, quantity deltas, unclouded changes first; persist the compare per pair as a tile on the record (STACK persistent overlays, Procore Compare Set [S68][S85]).
- Files: `frontend/src/components/AddendaPanel.jsx`, `backend/revision_api.py` (export endpoint), `backend/addenda.py` (saved compare per pair), `frontend/src/lib/revisionLedger.js` (CSV already exists).
- Acceptance: H02 Addendum 2 export lists 3 changed sheets plus 1 new sheet with the region words from 2.2; reopening the record shows the saved tiles.

### Phase 3 — money and change orders (about 8-10 weeks)

**3.1 Per-addendum price-impact ledger (D08 design; B22, B23).** L, 8-10 d. Free.
- What: `GET /addenda/{aid}/money` per D08 §6.2: window from the record's baseline (seeded from the canvas through `bid_freeze.load_or_seed` when no model exists) to a "Mark Addendum N priced" snapshot (auto kind `after_addendum`, undeletable); consecutive addenda chain from the previous priced snapshot; lines attributed `this_addendum` / `other_sheets` / `schedule_only` by the sheets the addendum delivered; totals split direct, markup and sell with rows adding up; alternates separate; "Unattributed changes since recording" bucket.
- Files: `backend/estimate_diff.py`, `backend/bid_freeze.py` (`load_or_seed`), `backend/bid_snapshots.py`, `backend/main.py:20238-20250` (baseline banking), `frontend/src/components/AddendaPanel.jsx:53-105`.
- Acceptance: D08 §6.4 tests 1-7 and 15 (empty-at-record, closed window, chaining sums to the cent, attribution, counts match, rounding and units, money basis, free tier makes no paid call).

**3.2 Change orders that match how contracts work (B01 full, B24, B58, B60).** M, 5-6 d. Free.
- What: CO from an addendum window uses that window and refuses overlap with the frozen bid; G701-style block (original sum, net prior approved COs, sum prior, this change, new sum, contract time in days) [S156]; labor/material/equipment/sub subtotal attachment; company setting for OH&P on credits defaulting to net increase per A201 §7.3.8 [S158]; award amount defaults to the frozen bid total with an editable field; drawing provenance (sheet number, revision, addendum id) on each CO line.
- Files: `backend/change_orders.py:264-278, 313-377, 415-453`, `backend/ledger_api.py:55-66`, `backend/bid_freeze.py`, `frontend/src/components/AddendaPanel.jsx:75,97`, the Purchasing panel.
- Acceptance: D08 §6.4 tests 8-11; H06 replay shows "Original contract $7,600.00 · prior approved $0.00 · this change $0.00".

**3.3 Proposal and dashboard money summary.** M, 3-4 d. Free.
- What: project dashboard card "Addendum 2 arrived 12/04 · 6 sheets · 4 paired, 2 to review · +$3,120 · not acknowledged [Review]"; proposal sentence "Addenda 1-3 acknowledged and included" only for acknowledged and priced addenda; "Reprice bid from this addendum" tags the new freeze with `addendum_id` (D08 test 13); reconciliation line "Bid #1 $X + Σ addenda deltas + unattributed = current $Y".
- Files: `backend/proposal_export.py:1560,1579` ("Addenda acknowledged" block), `frontend/src/pages/project/BidTab.jsx`, `backend/bid_freeze.py:170-190` (`reprice`), the project dashboard page.
- Acceptance: the reconciliation equals the live total to the cent on the H06 and H07 projects.

**3.4 Schedule-only money signals.** M, 5 d. Mostly free: AGENTS.md lists room-finish schedules, room numbers, the Doors Suite door schedule and door hardware sets as free (read in the browser by `frontend/src/lib/os/doorSuite.ts`), while window schedules, wall-type legends, floor finishes and other trades' schedules stay paid. So door and room-finish schedule diffs are free; anything that needs a paid read (for example a finish legend or a mechanical schedule) goes through `plan_reading.require()`.
- What: diff the door schedule and the room-finish schedule between the baseline and the addendum's pages; produce `schedule_only` rows ("Door 112B added; hardware set HW-3 → HW-5"; "104 floor VCT-1 → LVT-1: re-tag 416 SF") with a one-click re-tag.
- Acceptance: Rev 2 A5.1 yields the 104 re-tag row and moves 416 SF from VCT-1 to LVT-1 on confirm; no paid call for door or room-finish schedules.

**3.5 One change-document model across phases.** L, 10 d. Free.
- What: unify addendum record kinds and change-order request kinds into one document with a phase (bidding / post-award) and a money state (no cost impact, pricing requested, directed-unpriced, agreed); link COs to the document and its sheet lineage instead of the free-text `baseline` (`change_orders.py:264-277`); ASI guard: a non-zero quantity delta on an ASI prompts "notify the Architect before proceeding" (A201 §7.4 [S133]).
- Acceptance: record ASI 001 with a quantity delta → prompt shown; a CO created from it references the document id and prints its sheets.

**3.6 Sub quotes include the right addenda.** M, 3 d. Free (regex over the user's own inbox text; mail AI stays paid). "Addenda included" field on each sub quote, parsed from free text ("Addenda 1-3 included"), red flag when it lags the recorded addenda (bidding-platform parity [S145]). Files: where sub quotes land today (`backend/inbox.py`, `backend/inbox_actions.py`, `backend/contacts.py`; exact store not traced in this audit), `backend/addenda.py` (recorded numbers). Acceptance: a fictional quote e-mail saying "Addenda 1-2 included" on a project with Addenda 1-3 recorded shows a red "Addendum 3 not confirmed" flag; "Addenda 1 thru 3" and "Add. #1, #2, #3" parse the same; no paid call.

### Phase 4 — AI (paid, through `plan_reading.require()` or `kentucky_ai.call`; free through the user's own AI on MCP)

**4.1 Narrative addendum → items.** M-L, 6-8 d. Paid. Parse the addendum's narrative pages (already classed `document`) into 1.6's items with sheets, sections, verbs and text; validate deterministically (sheet numbers must exist, sections MasterFormat-shaped); unlinked items become checklist rows; without access raise `PaidFeatureLocked` (402) and keep the free regex suggestions. Files: `backend/plan_reading.py` (`require()`), `backend/kentucky_ai.py` (`call`), `backend/addenda.py` (items from 1.6). Acceptance: the four public-addendum structures (§3.1) re-created as fictional fixtures parse into the expected item kinds with zero invented sheet numbers.

**4.2 "What changed for my trade" brief.** M, 5 d. Paid in-app (Kentucky AI); free via MCP with the user's own AI. A prompt card on the record that calls `compare_sheets` per pair (after 0.14 and 2.1-2.2) and the money endpoint (3.1), and returns a cited bullet list in which every item names its region and source (linework or text). The Assistant never acknowledges or keeps carries. Files: `backend/agent_tools.py:2405-2485` and `:4617-4626`, `mcp/app/oscompat.js`, `frontend/src/components/AddendaPanel.jsx`. Acceptance: every bullet references an existing region id; a fixture with no change produces "no changes found", not prose.

**4.3 Email-to-addendum staging.** M, 4-5 d. Paid (`mail_ingestion`); the regex-only "this email looks like an addendum" notice is an owner decision (§8). When classify says `addendum` and PDFs are attached, stage a draft record (number from `fields.addendum_number`) that opens 1.2's dialog; never acknowledge. Files: `backend/mail_ingest/apply.py:136-144`, `backend/mail_ingest/classify.py`, `backend/kentucky_ai.py:59-62`. Acceptance: a fictional addendum email creates a draft with files staged, Plan set unchanged until Record.

**4.4 Plan Indexer upgrades for revisions.** L, 10-15 d. Paid. Titles on pairing rows; revision-table newest row and issued-for stamp per sheet (cross-checked against delta tags and monotonic dates); Hungarian set matching with titles and a visual term, with split/merge detection for renumbered sheets. Files: `backend/plan_indexer_client.py`, `backend/plan_reading.py`, `backend/addenda.py:179-200` (`match_addendum`), `backend/main.py:20280` (Auto-match), `backend/sheet_index.py:179-187`. Acceptance: renumbered A2.01 pairs to A2.1 automatically with title corroboration; a sheet whose revision row says "ADDENDUM 2" but is recorded under Addendum 1 raises a warning.

**4.5 Later (not scheduled; no effort or acceptance set).** A learned cloud and delta detector for scans (no public dataset exists, D09/D10); a conformed-set check that compares a received IFC set against bid set plus addenda lineage and reports missing and unrecorded changes (deterministic, free, after 2.1-2.3) [S151].

### Plan summary

| Phase | Items | Effort (engineer-days) | Fixes |
|---|---|---|---|
| 0 | 0.1-0.15 | about 22-30 | B01, B03, B07-B11, B14, B16, B20-B25 (formatting), B27, B29, B35, B38, B39, B41-B43, B46-B48, B51, B58, B62-B64 |
| 1 | 1.1-1.8 | about 30-35 | B02, B06, B13, B25, B26, B28, B30, B34, B37, B45, B49, B50, B57; KP2-4, KP6, KP14 |
| 2 | 2.1-2.8 | about 50-60 | B04, B05, B12, B15, B17-B19, B31, B32, B36, B40, B52-B55 |
| 3 | 3.1-3.6 | about 35-40 | B22-B24 (fully), B60; D08 gaps |
| 4 | 4.1-4.5 | about 30-40 plus later | narrative and AI layers |


---

## 7. Free versus paid

### 7.1 The line AGENTS.md draws

AGENTS.md (owner, 2026-11-24 and 2026-12-01) makes free: opening, rendering, uploads, exports and the manual tools (snapping to linework, Symbol Sweep, line trace, One-click's flood, counts, areas, markups), plus what the open-source app reads: page text, search, **sheet numbers**, the printed scale, the sheet graph, room-finish schedules, room numbers, drawn door swings, the Doors Suite's door schedule and hardware sets, the on-device text reader, and Find more doors. Paid: the index pass, **sheet titles**, every other trade's schedules, legends, drawn-run reads, the server's OCR, placed doors and walls, the project record, spec books and the hosted door model, all through `plan_reading.require()`; Kentucky AI models and Teams through `kentucky_ai.call(...)`. A locked feature raises `PaidFeatureLocked` (402) and the app must "never degrade silently to a smaller answer". No Plan Indexer or private reader code may be added to the `os_reading` path.

### 7.2 Recommendation per capability

| Capability | Today (Code) | Recommend | Reason |
|---|---|---|---|
| Record, pair by hand, mark new, void, delete | free | **free** | core manual workflow |
| Suggested pairs by equal free-read sheet number, confirmed by the user | not offered | **free** (owner decision, §8 Q1) | AGENTS.md lists sheet numbers as free; incumbents treat it as table stakes [S83][S91]; without it the free flow fails on any multi-sheet addendum (H09: 15 hand pairings) |
| Auto-match with titles, scans (server OCR), renumber/split detection, one-click "confirm all" corroborated by the index | paid (`main.py:20280`) | **paid** (Plan Indexer) | titles and server OCR are paid; label each row with its source |
| Re-issue detection prompt on upload | none | **free** | uses free numbers only; it is a trust feature |
| Compare (vector and raster), cross-fade, align, carry, ledger, snapshots | free | **free** | competitors charge for it (Fieldwire Pro $39 [S105], Bluebeam Core $330 [S12]); free is OpenTakeoff's clearest differentiator |
| Noise filtering (clouds, delta tags, title block), moved-object and dimension wording, row-aware schedule diff on page text | n/a | **free** | geometry and free page text, not plan meaning |
| Carry with re-fit (edge offset, One-click flood, Symbol Sweep, ruler) | n/a | **free** | built from tools AGENTS.md names as free |
| Re-fit that needs placed walls/doors or drawn-run reads | n/a | **paid** | those reads are paid |
| Door schedule and room-finish schedule diffs per addendum | n/a | **free** | both are listed as free reads |
| Other trades' schedules, legends, spec-book diffs | n/a | **paid** | listed as paid |
| Per-addendum money ledger, Mark priced, change orders, G701 block, reprice | free | **free** | the estimator's own data and arithmetic |
| Narrative addendum → items, "what changed for my trade" brief | n/a | **paid** in-app; **free** via the user's own AI on MCP | AGENTS.md AI rule |
| Email-to-addendum staging | paid (`mail_ingestion`), only acknowledges today | **paid**; regex-only "looks like an addendum" notice is an owner decision | `kentucky_ai.py:59-62` says connecting and reading mail works without it (D12) |
| Teams alerts, shared addendum log | paid | **paid** | existing line |

### 7.3 How paid should appear (Opinion, consistent with AGENTS.md)

- Show the free result with its source ("paired by sheet number · open-source reader"), and offer the paid upgrade **inline on the rows it would improve** ("title not read · Plan Indexer reads titles"), not as a page header or a card over the drawing (B27).
- A paid-only action returns 402 `paid_feature_locked` and the UI shows `PaidFeatureLocked`; never a wait message for reading that will not happen (B41) and never a 503 (B62).
- Do not let the paid boundary leak into wording on free features: the Slip-sheet's "The Plan Indexer has not read every page of this set" (B02) reads as a failure of a free flow; after 1.1 it should only appear on rows the free reader could not number (scans).
- Market it: "Compare, carry and price your addenda free, on your machine" is a claim no competitor in §2 can make; the paid tier sells automation (titles, scans, narrative parsing, mail intake) the way Bluebeam sells Batch Slip Sheet and Max (D12).

---

## 8. Open questions and risks

### 8.1 Owner decisions

1. **Is a suggested pair by equal free-read sheet number "Plan Indexer auto-match"?** D10, D11 and D12 all recommend free suggestions that the user confirms, with the paid Auto-match keeping titles, scans and corroboration. This report assumes yes-free; without it, items 1.1 and 1.2 shrink to display only.
2. **Acknowledgement default.** Pending-until-ticked (recommended) versus a pre-ticked checkbox with a visible prompt. Legal sources favour the bidder's explicit act [S137][S139]; the change reverses tested behaviour (`tests/test_addenda.py:202,334`).
3. **Guide for signed-out users.** The guide is off when signed out (`setup_guide.py:82-83`), so a free local user never sees an addenda mission.
4. **Regex-only addendum email notice** free or paid (§7.2).
5. **Auto-keep confident re-fits?** D10 recommends never auto-keeping, always one click. I agree: the honesty rule ("nothing counts until a person keeps it") is the trust anchor.

### 8.2 Risks

- **Re-fit is new ground.** No competitor or paper documents it (§4.7). It must ship behind explicit fit states and stay a suggestion; a wrong confident re-fit is worse than today's copy. Mitigation: ship 2.5 (honest states) before 2.6, and gate 2.6 on the acceptance numbers.
- **Changing compare counts breaks expectations.** e2e and unit tests assert region counts (the e2e already drifted from 3 to 5, B46). Pin new fixtures with explicit expected regions before changing the classifier.
- **Lineage merge into the Plan set** changes counts users see ("Plan set 18" → "7"). Folded superseded groups must stay one click away, because old revisions are evidence (Reported [S179]).
- **Money changes touch sealed records.** CO and bid-freeze records are sealed; schema additions (window, `addendum_id`, provenance) need migrations that never rewrite sealed content.
- **OH&P on credits** (A201 §7.3.8) is unverified in code (D08 gap 10); getting it wrong on a deductive CO under-bills or over-credits.
- **Free reader quirks.** The verbatim open-source reader gives A0.1 a 1/8" scale from a general note (B56); suggested pairs inherit such quirks, so they must never auto-confirm. Fixes belong outside `frontend/src/lib/os` (AGENTS.md).
- **Scans remain the weak point.** Whether the free on-device OCR numbers scanned sheets is unknown (H03 timed out); until known, scanned addenda will pair by hand.
- **Intermittent toasts** (B44 seen in H01 only) need a deterministic repro before a fix; otherwise a fix cannot be verified.

### 8.3 Evidence gaps

- **Reddit was unreachable** and most review sites returned 403/402, so practitioner voice rests on about 19 Bluebeam Community threads plus search snippets (D06). A manual browser pass on r/estimators, r/Construction and trade subreddits is recommended.
- **H09 has no REPORT.md**; its findings come from `bugs.json`, `timings.jsonl` and BUGS.md.
- Not exercised hands-on: in-app Assistant `compare_sheets` (needs sign-in), One-click fill against new walls, the Foreman UI, keeping suggestions on a $0-baseline project, the acknowledgement substring collision, narrative-only records, mail ingest, the free on-device OCR on scans.
- Backend pytest could not run in the static-audit container (missing dependencies, D11); the code verdicts there are by reading, though the consolidator re-opened every "confirmed" cause and I spot-checked five.
- No independent accuracy figure exists for any AI change-detection vendor; all numbers in §2 are vendor claims.
- Autodesk Build pricing and several Bluebeam, Fieldwire and STACK help pages were Reported only (403/404); ACC workflow claims rest on D04's Verified reads, which supersede D12's "not found".
- **Fact-check re-opens that failed** (section 10): BuildingConnected [S106] and Fieldwire [S99] returned 403 and were confirmed only through search summaries of the same pages; STACK [S65] [S68] returned 403 and [S67] was not re-attempted, so the STACK "Move all measurements", persistent-overlay and Estimate-Snapshot claims rest on the desk agent's read alone.
- **Not tested hands-on and added by the fact-check:** a spec-only addendum (§3.7), an addendum that adds an alternate (§3.8), and any timing of a person's full drop-to-priced workflow under bid-day conditions (§3.10).


---

## 9. Sources

Sources re-opened by the fact-check are listed in section 10; where a re-open failed the entry below says so. Deduplicated. V = Verified (read by a desk agent), R = Reported (search summary, snippet, vendor claim or page blocked). Some IDs are listed for completeness although the body cites the desk track instead; internal code references are given inline as `file:line` and are not repeated here.

**Bluebeam**
- S1 V https://support.bluebeam.com/user-manual/menus/document/overlay-pages.html
- S2 V https://support.bluebeam.com/user-manual/menus/document/compare-documents.html
- S3 V https://support.bluebeam.com/revu/how-to/transfer-markups-with-batch-slip-sheet.html
- S4 V https://support.bluebeam.com/revu/features/compare-documents-vs-overlay-pages.html
- S5 V https://support.bluebeam.com/pl/user-manual/menus/batch/slip-sheet.html
- S6 V https://blog.bluebeam.com/compare-documents-overlay-pages-bluebeam
- S7 V https://support.bluebeam.com/revu/resources/revu-21-release-notes.html
- S8 V https://www.bluebeam.com/bluebeam-max
- S9 V https://support.bluebeam.com/user-manual/menus/window/sets-panel.html
- S10 V https://support.bluebeam.com/revu/how-to/use-smart-overlay.html
- S11 V https://support.bluebeam.com/revu/resources/smart-overlay-review-faq.html
- S12 V https://www.bluebeam.com/pricing/
- S13 V https://community.bluebeam.com/discussion/7442/need-a-keep-dimesion-box-on-measurement-markups-that-automatcally-scales-to-new-page-scale
- S14 V https://blog.bluebeam.com/quantity-link-bluebeam-deep-dive/
- S15 V https://uchapter2.com/advanced-use-cases-for-quantity-link-in-bluebeam-revu/
- S16 V https://support.procore.com/tc/KAST_TRAINING_CENTER/Precon_SOP_Manual/Take-Offs/BlueBeam
- S17 V https://community.bluebeam.com/bluebeam-community/discussion/193/overlays-in-color
- S18 V https://blog.bluebeam.com/takeoffs-break-when-drawings-change/
- S19 V https://support.bluebeam.com/fi/user-manual/menus/batch/batch-overlay-pages.html
- S20 V https://support.bluebeam.com/revu/features/align-pdfs-with-overlay-pages-21.html
- S21 V https://community.bluebeam.com/discussion/7884/how-to-transfer-and-scale-existing-bluebeam-markups-to-a-new-drawing-without-losing-layers-or-metada
- S193 R https://www.capterra.com/p/121586/Bluebeam-PDF-Revu/reviews/

**Bluebeam Community user voice (V, read in full)**
- S22 https://community.bluebeam.com/discussion/5520/feature-request-overlay-compare-drawings-with-different-scales/p1
- S23 https://community.bluebeam.com/discussion/5229/batch-overlay-retain-unmatched-pages-from-latest-version/p1
- S24 https://community.bluebeam.com/discussion/6428/synchronize-document-auto-align-for-documents-with-different-page-count-order
- S25 https://community.bluebeam.com/discussion/5275/is-it-possible-to-compare-and-also-overlay-pdfs/p1
- S26 https://community.bluebeam.com/discussion/7104/slip-sheet-allow-adding-new-sheets
- S27 https://community.bluebeam.com/discussion/6636/current-revision-addition-to-thumbnails-panel
- S28 https://community.bluebeam.com/discussion/4533/looking-for-a-better-way-to-batch-compare-and-slip-sheet-using-sessions/p1
- S29 https://community.bluebeam.com/discussion/7981/compare-documents
- S30 https://community.bluebeam.com/discussion/4429/%EF%B8%8F-feature-highlight-overlay-pages/p1
- S31 https://community.bluebeam.com/discussion/8242/feature-highlight-spot-revisions-fast-with-overlay-pages
- S32 https://community.bluebeam.com/discussion/6049/copying-markups-between-different-scales-is-automatic-adjustment-possible
- S33 https://community.bluebeam.com/discussion/6617/quantity-takeoffs-how-to-check-work-with-multiple-scales-across-multiple-sheets
- S34 https://community.bluebeam.com/discussion/4645/copy-and-paste-multiple-measurements
- S35 https://community.bluebeam.com/discussion/5143/copy-paste-all-markup-metadata-as-is-including-replies
- S36 https://community.bluebeam.com/discussion/736/multipage-batch-compare/p1
- S37 https://community.bluebeam.com/discussion/6679/how-to-compare-marked-up-pdf-with-revised-pdf
- S38 https://community.bluebeam.com/discussion/6283/how-to-track-and-keep-revised-sheets-in-combined-pdf-drawings

**ConstructConnect (OST, CCTO, Quick Bid, plan room)**
- S40 V https://help.constructconnect.com/topic/show?tid=784
- S41 V https://help.constructconnect.com/topic/show?tid=2387
- S42 V https://help.constructconnect.com/topic/show?tid=2388
- S43 V https://help.constructconnect.com/topic/show?tid=2397
- S44 V https://help.constructconnect.com/topic/show?tid=2399
- S45 V https://help.constructconnect.com/topic/show?tid=2400
- S46 V https://help.constructconnect.com/topic/show?tid=2402
- S47 V https://help.constructconnect.com/topic/show?tid=475
- S48 V https://help.constructconnect.com/03-creating-and-managing-bids-alternates-and-change-orders-70/on-screen-takeoff-03-12-what-are-alternates-and-change-orders-ost-659
- S49 V https://help.constructconnect.com/topic/show?tid=725
- S50 V https://help.constructconnect.com/RD-AA-03929/
- S51 V https://help.constructconnect.com/topic/show?tid=2011
- S52 V https://www.constructconnect.com/en/products/project-intelligence
- S53 R https://www.g2.com/survey_responses/on-screen-takeoff-review-11997921
- S126 V https://www.constructconnect.com/on-screen-takeoff-vs-bobyard-construction-takeoff-software-comparison
- S186 V https://www.oncenter.com/products/on-screen-takeoff/

**Trimble, McCormick, Sage**
- S54 V https://www.trimble.com/en/products/trimble-accubid-anywhere
- S55 V https://www.trimble.com/en/products/trimble-accubid-changeorder
- S56 V https://help.trimble.com/en/procontractor/procontractor/estimating/estimating/estimating-tasks/takeoff-tab/digitize-change-order-items/digitize-a-change-order-cost-item
- S57 V https://help.trimble.com/doc/viewpoint-estimating/viewpoint-estimating/estimating/estimating/estimating-tasks/change-orders-tab/post-a-change-order-to-the-estimate
- S58 V (vendor copy) https://www.mccormicksys.com/?p=87622
- S59 V https://www.newswire.com/news/mccormick-explores-why-pre-bid-document-control-drives-profitable-estimating
- S60 V https://help-sageestimating.na.sage.com/en-us/25_1/Content/report/hid_reports_comparison.htm
- S159 V https://www.trimble.com/en/blog/construction/article/the-true-costs-of-estimating-change-orders

**PlanSwift, STACK, Kreo, Togal, Countfire**
- S61 V https://constructconnect-help.atlassian.net/wiki/spaces/PSUPPORT/pages/49610846/Home+Tab+Overlay
- S62 V https://planswiftuk.co.uk/wp-content/uploads/2019/06/PlanSwiftUserGuideVersion1011-30-18.pdf
- S63 V https://www.capterra.com/p/70808/PlanSwift/reviews/
- S64 V https://www.planswift.com/pricing/
- S65 V (desk read; 403 on fact-check re-open, unverifiable now) https://support.stackct.com/hc/en-us/community/posts/48689336863507-Managing-Addenda
- S66 V https://support.stackct.com/hc/en-us/articles/49877216095123-Takeoff-Toolbar-TE
- S67 V https://support.stackct.com/hc/en-us/articles/56879398152979-Concrete-Masonry
- S68 V (desk read; 403 on fact-check re-open, unverifiable now) https://support.stackct.com/hc/en-us/articles/56879389385363-General-Contractor
- S69 V https://support.stackct.com/hc/en-us/articles/50321698961427-Audit-Trail-for-Takeoff
- S70 V https://www.stackct.com/pricing/
- S71 V https://www.capterra.com/p/147181/STACK-Takeoff/reviews/
- S190 V https://support.stackct.com/hc/en-us/articles/47344987290003-Copy-a-Project-or-Plan-Sheets
- S162 V https://www.stackct.com/blog/the-3-things-that-make-estimators-redraw-takeoffs/
- S72 V https://help-takeoff.kreo.net/en/articles/8986211-compare-drawings
- S73 V https://help-takeoff.kreo.net/en/articles/5728070-how-to-control-changes-in-the-next-version-of-the-same-project
- S74 V https://www.kreo.net/pricing
- S75 V https://help.togal.ai/en/articles/15611890-drawing-comparison-tool
- S76 V https://help.togal.ai/en/articles/15450978-how-to-compare-two-drawings-or-versions
- S77 V (text only) https://togal.ai/
- S78 V https://www.togal.ai/pricing
- S79 V https://help.togal.ai/en/articles/15606593-release-notes-august-12-2024
- S80 V https://help.countfire.com/en/articles/64566-revised-drawings
- S81 V https://countfire.com/product/specification-comparison
- S188 R https://countfire.com/blog/whats-new-q3-2022

**Document platforms**
- S82 V https://v2.support.procore.com/product-manuals/drawings-project/tutorials/upload-drawings
- S83 V https://v2.support.procore.com/product-manuals/drawings-project/tutorials/review-and-confirm-drawings
- S84 V https://v2.support.procore.com/product-manuals/drawings-project/tutorials/upload-drawing-revisions
- S85 V https://v2.support.procore.com/product-manuals/drawings-project/tutorials/compare-drawing-revisions/
- S86 V https://v2.support.procore.com/product-manuals/drawings-project/tutorials/compare-drawings-in-the-drawings-tool-open-beta
- S87 V https://v2.support.procore.com/faq/why-are-my-drawing-comparisons-failing
- S88 V https://v2.support.procore.com/product-manuals/bidding-project/tutorials/send-a-new-correspondence-in-the-bidding-tab
- S89 V https://www.procore.com/pricing
- S192 V https://v2.support.procore.com/product-manuals/drawings-project/tutorials/subscribe-to-the-drawings-log
- S176 V https://support.procore.com/faq/which-fields-can-procore-automatically-populate-when-uploading-drawings
- S90 V https://help.autodesk.com/cloudhelp/ENU/Build-Sheets/files/Upload_And_Publish_Sheets.html
- S91 V https://help.autodesk.com/cloudhelp/ENU/Build-Sheets/files/sheets-upload-publish/Review_Edit_Sheet_Numbers_Autodesk_Build.html
- S92 V https://help.autodesk.com/cloudhelp/ENU/Build-Sheets/files/sheets-upload-publish/Review_Sheet_Titles_Autodesk_Build.html
- S93 V https://aps.autodesk.com/en/docs/acc/v1/overview/field-guide/sheets
- S94 V https://help.autodesk.com/cloudhelp/ENU/Build-Sheets/files/Compare_Sheets.html
- S95 R https://forums.autodesk.com/t5/acc-ideas/mass-sheet-comparison/idi-p/13313285
- S189 R https://getconstructioncloud.autodesk.com/buy-autodesk-build
- S191 R https://forums.autodesk.com/t5/bim-360-support/old-markups-not-showing-in-current-version/m-p/10780982
- S175 V https://help.autodesk.com/cloudhelp/ENU/Docs-Files/files/files-automated-drawing-extraction/Automated_Drawing_Extraction_Authoring_Guide.html
- S96 V https://help.plangrid.com/hc/en-us/articles/224244667-Version-Control-FAQ
- S97 V https://help.plangrid.com/hc/en-us/articles/235173288-Sheet-Slip-Ins-Sheet-Version-Management
- S98 V https://help.plangrid.com/hc/en-us/articles/224279368-Comparing-Sheets
- S99 V (403 on fact-check re-open; confirmed via search summary of the same article) https://help.fieldwire.com/hc/en-us/articles/202914450-How-do-I-upload-plans-and-resolve-version-conflicts
- S100 V https://help.fieldwire.com/hc/en-us/articles/207718776-What-is-Version-Control-for-Plans
- S101 V https://help.fieldwire.com/hc/en-us/articles/360041535671
- S102 V https://help.fieldwire.com/hc/en-us/articles/47699201500049
- S103 V https://help.fieldwire.com/hc/en-us/articles/52729201528977
- S104 V https://help.fieldwire.com/hc/en-us/articles/115000652623-How-to-Compare-Plans
- S105 V https://www.fieldwire.com/pricing/
- S106 V (403 on fact-check re-open; confirmed via search summary of the same article) https://support.buildingconnected.com/hc/en-us/articles/4404733377171
- S107 V https://support.buildingconnected.com/hc/en-us/articles/360019774054
- S108 V https://support.buildingconnected.com/hc/en-us/articles/360009853213
- S109 V https://support.buildingconnected.com/hc/en-us/articles/360012733794
- S185 V https://www.planhub.com/pricing/

**AI startups and agents**
- S110 V https://help.handoff.ai/en/articles/15442746-ai-takeoffs-in-handoff
- S111 V https://attentive683630755202832.freshdesk.com/support/solutions/articles/1070000137092-how-to-resubmit-takeoff-in-beam-ai
- S112 V (vendor) https://www.ibeam.ai/
- S202 R https://www.getapp.com/takeoff-software/a/beam-ai
- S113 V https://www.exayard.com/pricing
- S114 V https://drawer.ai/blog/ai-document-control-for-estimators
- S115 V https://techstartups.com/2026/09/21/why-construction-drawings-keep-changing-and-how-teams-adapt
- S116 V https://intercom.help/trunk-tools/en/articles/13515669-january-2026-release-notes
- S117 V https://www.nomic.ai/use-cases/automated-drawing-review/ai-drawing-set-comparison
- S118 V https://nomic.ai/glossary/ai-for-addenda-review
- S119 V https://datagrid.com/agents/document-comparison-agent
- S120 V https://www.aecplustech.com/tools/mebbian-addenda-agent
- S121 V https://constructiondive.com/press-release/20240820-firmus-launches-ai-matchtm-precision-multi-use-drawing-comparison-tool
- S122 V https://help.documentcrunch.com/articles/9685056778-version-comparison
- S123 V https://civils.ai/blog/addendum-tracking-bid-day-scope-misses/
- S124 V https://pelles-university.pages.dev/articles/comparing-revisions-addendum-control
- S125 V https://pelles-university.pages.dev/articles/estimating-from-addenda
- S127 V https://help.buildxact.com/en/collections/1777491-plans-takeoffs
- S128 V https://www.zztakeoff.com/community/feature-requests/revison-overlay
- S129 V https://www.zztakeoff.com/community/general/revision-set-takeoff-qty-unwanted-increase
- S130 V https://intercom.help/groundplan/en/articles/14428487-revising-a-plan-when-new-revision-files-are-received

**Contracts, bidding law, public addenda, drawing standards**
- S131 V https://aiacontracts.com/samples/aia-a701-2018-bidders-instructions-sample.pdf
- S132 V https://procurement.sc.gov/files/A701-2018.SCOSE_.comparative.pdf
- S133 V https://www.maine.edu/general-services/wp-content/uploads/sites/34/2019/12/A201-2017-SAMPLE-100219-Accessible.pdf
- S134 V https://help.aiacontracts.com/hc/en-us/articles/1500009324201
- S135 V https://help.aiacontracts.com/hc/en-us/articles/1500009324821
- S136 V https://help.aiacontracts.com/hc/en-us/articles/1500009309922
- S137 V https://www.law.cornell.edu/cfr/text/48/14.405
- S138 V https://www.gao.gov/products/b-233986
- S139 V https://www.gao.gov/products/404631
- S140 V https://www.hendersoncountync.gov/sites/default/files/fileattachments/henderson_county/page/117547/19003_addendum_no_2.pdf
- S141 V https://pbcchicago.com/wp-content/uploads/2017/11/AD_PBC_PXM_EsmondESAnnexC1588_AddendumNo2_20171128_Final.pdf
- S142 V https://oa.mo.gov/sites/default/files/bid-opportunities/E2412-01%20Addendum%202.pdf
- S143 V https://www.providenceri.gov/wp-content/uploads/2024/11/Public-Property-Improvements-and-Renovations-at-Carl-Lauro-Elementary-School-and-Esek-Hopkins-Middle-School-Addendum-2.pdf
- S144 V https://www.constructconnect.com/blog/how-to-track-addenda-without-losing-a-bid-to-a-missed-revision
- S145 V https://docs.oracle.com/cd/F32149_01/help/en_US/user/253248.htm
- S146 V https://www.wbdg.org/FFC/AECCAD/ERDC_ITL_SR_23_1_2023.pdf
- S147 V https://archtoolbox.com/construction-document-sheet-numbers
- S148 V https://help.autodesk.com/cloudhelp/2023/ENU/Revit-DocumentPresent/files/GUID-0328A204-D5FB-4149-9D3F-635341D8AAB2.htm
- S149 V https://help.autodesk.com/cloudhelp/2023/ENU/Revit-DocumentPresent/files/GUID-182323BA-8A69-4167-AD92-573079BA9D09.htm
- S150 V https://help.autodesk.com/cloudhelp/2024/ENU/AutoCAD-LT/files/GUID-7BC6D4B1-5279-4B5F-90E0-AC87DA861E78.htm
- S151 V https://oaa.on.ca/OAA/Assets/Documents/Knowledge%20Base/MOP/MoP-Article_CCA_IssuedForConstructionDocuments_2017.pdf
- S152 V https://iowadot.gov/design-manual/chapter-1-general-information/1f-2-sheets/1f-2c-plan-revision-sheets
- S153 V https://help.autodesk.com/cloudhelp/2021/ENU/AutoCAD-WhatsNew/files/GUID-70E32F17-7FAF-44EA-97D1-AA9229156E70.htm
- S200 R https://www.cadtutor.net/forum/topic/49140-revision-triangles/

**Money and trades**
- S154 V (vendor) https://constructionbids.ai/blog/construction-bid-addendum-management
- S155 V https://www.pcapainted.org/wp-content/uploads/2019/11/PCA-Industry-Standard-P18.pdf
- S156 V https://help.aiacontracts.com/hc/en-us/articles/1500009322061-Instructions-G701-2017-Change-Order
- S157 V https://procore.com/library/guide-aia-g701-change-order
- S158 V https://learn.aiacontracts.com/articles/6535513-contractors-overhead-and-profit-on-deductive-and-net-increase-change-orders/
- S160 V https://www.wconline.com/articles/85253-up-front-what-does-your-bid-look-like
- S161 V https://www.constructconnect.com/blog/how-often-do-drawings-specs-and-addenda-conflict-in-commercial-construction-bidding
- S163 V https://etakeoff.happyfox.com/kb/article/267-addendums-for-existing-projects/
- S194 R https://procore.com/library/estimating-electrical-contractors
- S195 R https://www.achrnews.com/articles/115482-march-29-2011-mcaa-releases-updated-change-order-publication
- S196 R https://glastonburyct.gov/home/showpublisheddocument/12405/635582168573070000
- S197 R https://online.ogs.ny.gov/dncaddenda/47139/Addendum%2003%20CHPE.pdf

**Trade forums and practitioner writing (R unless marked; pages blocked, text from search summaries)**
- S177 https://www.contractortalk.com/threads/ask-drawings.99307/
- S178 https://www.electriciantalk.com/threads/what-does-this-cloud-outline-mean-on-these-prints.294206/
- S179 https://forums.mikeholt.com/threads/who-is-responsible-for-knowing-about-the-existence-of-revised-prints.110435/
- S180 https://forums.mikeholt.com/threads/estimating-software-for-a-general-engineering-and-electrical-contractor.126321/
- S181 https://www.eng-tips.com/threads/how-to-deal-with-this.337454/
- S182 https://www.eng-tips.com/threads/construction-bid-review.184453/
- S183 V https://forum.4specs.com/t/its-a-really-sad-situation/2019
- S184 V https://ebmag.com/bidding-information-and-communication-problems-the-estimator-december-2021

**Technical**
- S164 V https://pymupdf.readthedocs.io/en/latest/classes/page/drawings.html
- S165 V https://github.com/vslavik/diff-pdf
- S166 V https://docs.inetsoftware.de/pdfc/help/pdfc.limitations/p/limitations
- S167 V https://scikit-image.org/docs/stable/api/skimage.registration.html
- S168 R https://sites.google.com/site/georgeevangelidis/ecc
- S169 V (abstract) https://arxiv.org/abs/2504.08645v1
- S170 V (abstract) https://arxiv.org/abs/2505.01530v1
- S171 V https://en.wikipedia.org/wiki/Hungarian_algorithm
- S172 V https://en.wikipedia.org/wiki/Iterative_closest_point
- S173 V https://en.wikipedia.org/wiki/Active_contour_model
- S174 V (abstract) https://research.polyu.edu.hk/en/publications/using-engineering-drawing-interpretation-for-automatic-detection-/
- S198 R https://link.springer.com/doi/10.1007/s10462-024-10779-2
- S199 R https://link.springer.com/article/10.1007/s10032-024-00492-9
- S201 R https://scilit.com/publications/e4c3a9a93fad5a67ac11de59ae9b5333

**Internal artefacts used (not external)**
- Desk tracks D01-D12: `research workspace (not committed): D01-*.md` ... `D12-*.md`
- Hands-on reports: `research workspace (not committed): handson/H01-*/REPORT.md` ... `H08-*/REPORT.md`; H09 `bugs.json` and `timings.jsonl`
- Consolidated list: `research workspace (not committed): report/BUGS.md`; screenshots `research workspace (not committed): report/shots/` with `index.json`
- D09 cloud reproduction script: `research workspace (not committed): exp/cloud_exp.py`

---

## 10. Fact-check log (2026-12-09)

### 10.1 External claims re-checked (46 claims, 45 pages)

Method: each cited URL was opened again (PDFs text-extracted; Bluebeam Community threads read through the forum's public discussion API because the pages render client-side). "OK" means the claim as written matches the page.

| # | Claim (section) | Source | Result |
|---|---|---|---|
| 1 | A701 §1.3 addenda definition (1.1, 3.1) | S131 | OK, quote exact |
| 2 | A701 §3.2.3 "shall not be binding" (3.1) | S131 | OK |
| 3 | §3.4.3 four days, SC redline five business days (3.1) | S132 | OK |
| 4 | §3.4.4 "shall acknowledge their receipt in the Bid" (1.1) | S132 | OK |
| 5 | FAR 14.405(d) waiver conditions (3.3) | S137 | OK |
| 6 | GAO B-233986 rejection; amendment added weekly hours (3.3) | S138 | OK (about 4 extra stocking hours per week, plus custodial changes) |
| 7 | GAO B-250442 "001"-"003" on envelope accepted (3.3) | S139 | OK |
| 8 | Bluebeam Core $330 / Complete $440 / Max $590 intro; Batch Slip Sheet in Complete; Smart Overlay in Max (2.1) | S12 | OK |
| 9 | Fieldwire Basic $0, compare on Pro $39 (2.1, 7.2) | S105 | OK ("Sheet compare" in Pro) |
| 10 | STACK from $299/user/mo (2.1) | S70 | **Corrected**: Takeoff & Estimate from $299; page also lists a free version and a $49 Build & Operate tier |
| 11 | Togal $299/user/mo (2.1) | S78 | OK (Growth, billed yearly) |
| 12 | Kreo $100-250, compare in all tiers (2.1) | S74 | OK |
| 13 | OST "red is dead, and blue is new", greyscale, one overlay per page, do not take off on overlay (2.2) | S40 | OK |
| 14 | CCTO revisions keep takeoff (2.1, 2.2) | S43 | **Softened**: revisions are tabs on one Page; takeoff unaffected *unless* the revision is rotated differently |
| 15 | BuildingConnected sends no automatic bidder notification (2.1, 2.2) | S106 | OK via search summary (page 403) |
| 16 | Handoff "To reflect revised plans, run a new takeoff" (2.2) | S110 | OK |
| 17 | TrunkReview Alpha, Jan 2026, "clouded and non-clouded changes" (2.2) | S116 | OK (auto-import names Procore and "Autodesk") |
| 18 | Nomic "prioritized issues instead of raw visual diffs", from $20/month (2.2) | S117 | OK |
| 19 | Mebbian "one impact log per addendum", "changes to the totals", first job free (2.1) | S120 | OK |
| 20 | Procore "slight shift" flags the whole drawing (2.2) | S87 | OK ("shifted just a few pixels ... might highlight the entire drawing") |
| 21 | ACC Compare preselects the predecessor (2.2, 1.4) | S94 | **Softened**: preselects the same sheet from another version set; alignment by dragging |
| 22 | Fieldwire blocking version-conflict banner (2.2) | S99 | OK via search summary (page 403): "not able to view the plans before resolving" |
| 23 | Countfire "Replace..." keeps work if size and orientation match (2.2) | S80 | OK |
| 24 | Bluebeam user: "Current Revision" label and "previous revision of this sheet ... dreaming too big" (2.3) | S27 | OK |
| 25 | "we only see the cloud and sometimes it's not easy to tell what is the difference" (1.1, 2.3) | S25 | OK |
| 26 | "Tada, the Architect updates the drawing"; 40+ saw-cut perimeters (1.1, 2.3) | S34 | OK ("40 or more") |
| 27 | "never fully trust the scale ... Trust but verify" (2.3) | S33 | OK (reply in the thread, lightly trimmed) |
| 28 | Pelles quotes and 5 / 10 / 15-30 min budget (3.2) | S125 | OK; also yields the $85,000 example now in §3.10 |
| 29 | ConstructConnect "Read the change against the drawings and specs, not the cover sheet"; three impact buckets; supplier-quote warning; final sweep (3.2) | S144 | OK |
| 30 | Addenda "cluster in the final one to two weeks before bid day" (3.2) | S161 | OK |
| 31 | Oracle bidding: red indicator when a bidder has not acknowledged all addenda (3.2) | S145 | OK |
| 32 | A201 §7.3.8 OH&P on net increase (3.5) | S158 | OK |
| 33 | G701 fields incl. contract time in days; three signatures (3.5) | S156 | OK |
| 34 | ERDC: amendments vs modifications; delta numbers vs letters; MARK/DESCRIPTION/DATE block (3.1, 4.4) | S146 | OK |
| 35 | Henderson Addendum 2: sheet-numbered changes, revised bid form, "BIDDERS SHALL ACKNOWLEDGE RECEIPT OF ADDENDUM ON BID FORM" (3.1, 3.3) | S140 | OK (also adds Alternate 2, now in §3.8) |
| 36 | Chicago school Addendum 2 is dates plus terms only (3.1) | S141 | OK (bid opening rescheduled; "Revisions to drawings: None") |
| 37 | Missouri Addendum 2: "Section 088000 – GLAZING a. ADD Article 2.3(A)(7)", "A-111 - Revised Keynote 6", rejection warning (3.1, 3.3, 1.6) | S142 | OK |
| 38 | Providence Addendum 2: milestone dates, sign-in, RFI Q&A, no drawings (3.1) | S143 | OK |
| 39 | i-net PDFC: "Technical drawings will compare each line separately" (4.1) | S166 | OK |
| 40 | PyMuPDF `get_drawings` fields; `get_cdrawings` "much faster" (4.1) | S164 | OK |
| 41 | skimage registers "within 1 / upsample_factor of a pixel" (4.3) | S167 | OK |
| 42 | AutoCAD revision clouds are polylines with arcs; `REVCLOUDARCVARIANCE` controls chord-length uniformity (4.2) | S153 | OK |
| 43 | Khan et al. 2025 F1 97.3 %, hallucination 5.23 % (4.5) | S170 | **Softened**: figures right, but the paper is on 2D mechanical-style engineering drawings (title blocks are one of nine categories), not construction title blocks |
| 44 | Lombardi et al. 2025 "publish a title-block dataset" (4.5) | S169 | **Softened**: abstract describes an expert-annotated dataset; public release not stated |
| 45 | zzTakeoff users report "inflated quantities" from DPI (4.7) | S129 | **Corrected**: one user reported quantities "coming in higher"; the DPI cause came from the vendor's reply; the quoted phrase was not on the page |
| 46 | STACK addenda guidance ("Move" all measurements), persistent overlays (2.1, 2.2) | S65, S68 | **Unverifiable now** (403); rests on the desk read. S67 (Estimate Snapshots) was not re-attempted |

(Rows 1-2 share S131 and rows 3-4 share S132; the A701 sample PDF S131 ends before §3.4, so §3.4.3-3.4.4 were read in the owner redline S132.)

### 10.2 Code references corrected (against `c3adf30`)

| Where | Was | Now | Why |
|---|---|---|---|
| §3.1 | `addenda.py:268-277` | `:259-277`, message at `:275` | `validate_files` starts at 259 |
| §3.1 | record kinds at `addenda.py:36` | `:38` | `KINDS` tuple is on 38 (36 is an import) |
| §3.1 | CO `baseline` string at `change_orders.py:277` | `:278` | |
| §4.3 table | "confidence is a constant 0.9 (`:140`)" | 0.9 / 0.8 per branch at `:138, :147` | two fixed constants, neither measured; 140 is the border-line limit |
| §4.7, B03 | `_same_drawing_scale` at `revision_api.py:150-163` | `:152-163` | 150 is blank |
| §5.3, B06, B46, 0.x | `canvas.css:1024-1026` | `:1025-1026` | the 1450 px container query that hides the "Sheets" word starts at 1025 |
| §3.1 | "a dates-only or Q&A-only addendum has no record" | can be recorded only by uploading its PDF, whose pages then join the plan set | the refusal is for *no file*, not for a narrative file |

All other `file:line` references in sections 3-7 (about 150) resolved to the code they describe, including the five spot-checked causes (`AddendaPanel.jsx:75,97`, `change_orders.py:315`, `main.py:20262`, `addenda.py:249-256`, `os_reading.py:502-505`), `e2e/free-addenda.mjs:45-46, 60, 168`, `SheetIndexTable` (`DocsTab.jsx:375`, defined and never rendered) and `setup_guide_flow.json:1695`.

### 10.3 Completeness checks

- **The 14 known problems** (§5.3): each has a status, scenarios and screenshot evidence, and a `file:line` cause.
- **Bugs**: all 64 entries in `BUGS.md` carry Repro, Expected, Actual and Screenshots fields; §5.4 condenses them (now stated in its header).
- **Screenshots**: every `shots/NN` and `H0N:` path cited in this report and in `BUGS.md` exists; `shots/` holds 01-30 plus `index.json`.
- **Build plan**: every item 0.1-4.4 now has effort, tier, files and acceptance tests (Files lines added to 1.2, 1.4-1.6, 1.8, 2.2-2.8, 3.1-3.3, 3.6, 4.1-4.4; acceptance added to 3.6; 4.5 marked unscheduled).
- **Added topics**: spec-book addenda (§3.7), alternates (§3.8), several addenda on one bid (§3.9), bid-day time pressure (§3.10), each built only from the existing inputs, the re-opened sources and code reading, with the untested parts said so.
