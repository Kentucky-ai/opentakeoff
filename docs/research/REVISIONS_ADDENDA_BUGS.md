# Revisions, addenda and compare: consolidated hands-on bug list

**What this is.** Nine scenario agents (H01–H09) drove the real app with Playwright as a **free user** (signed out of Kentucky AI, no Plan Indexer), plus a desk code audit (D11). This file merges their findings, removes duplicates and ranks the result.

**Setup**
- Repo HEAD `c3adf30` (origin/main), built into `backend/static`. Each scenario ran its own local server and data dir. Kentucky AI pointed at a dead address. All servers were stopped afterwards.
- Fixtures are fictional: "Maple Street Clinic" by "Example Architects" (bid set, Addendum 1/2, Revision 2, ASI 001, a renumbered sheet, scans), plus a procedural 60-sheet "Harbor Point Offices" set. Ground truth is in `handson/fixtures/out/ground_truth.json`.
- Viewports: 1280x800 (H01, H09), 1440x900 (H03), 1600x1000 (H04–H08), 1920x1080 (H02, H09). deviceScaleFactor 1.

**Sources**
- Per-scenario reports: `handson/H0N-*/REPORT.md` and `bugs.json`. H09 has `bugs.json` and `timings.jsonl` but no `REPORT.md`.
- Static audit: `rev/D11-static-audit.md`.

**File:line causes.** I re-opened the code at `c3adf30` for every cause marked **(confirmed)**. Causes marked **(reported, not re-checked)** or **(unconfirmed)** are the scenario agent's reading.

**Screenshots.**
- `shots/NN-*.png` are in `rev/report/shots/`. `shots/index.json` holds their captions.
- `H0N:path` points to the original under `handson/H0N-*/`.

**Errors.** Unless a bug says otherwise, every session logged **0 console errors, 0 page errors and 0 failed requests**. The HTTP errors that did appear are listed with their bugs:
- 422 on `/canvas/commit` and `/priced-estimate` (B03)
- 409/404 on `/sheet-revisions/link` and `DELETE /addenda` (B09, B51; the app returns these on purpose)
- 503 on `/api/assistant/stream` and `/api/account/start` (B62, and the dead sign-in address)
- one 500 on `PUT /canvas/annotations` (B64)

**Counts: 64 bugs: 1 critical, 15 high, 25 medium, 23 low.**

---

## Critical

### B01 — A change order made from "Change since Addendum N" after award re-bills an addendum the awarded bid already contains
- **Severity:** critical
- **Scenarios:** H06 (H06-01)
- **Known problem:** new
- **Repro:**
  1. Price VCT-1 on room 104 and SV-1 on room 105 of A2.1, add a labor line, OH 10 %, tax 6 %, round to 100. The bid is $8,200.
  2. Documents > Addenda: record addendum_01.pdf as Addendum 1 and pair p.2 with bid p.3.
  3. Carry takeoffs forward, Keep, then redraw 104/105 at the new wall. The estimate autosends to $7,600.
  4. Proposal > Send > Record the bid as sent. Bid #1 is frozen at $7,600 and includes Add 1.
  5. Track > Mark won.
  6. Addenda > Change since Addendum 1 > **Create change order**, then Purchasing > CO-001 > Submit > Approve.
- **Expected:** $0, because bid #1 already carries Addendum 1. Purchasing's own "Create from takeoff change" correctly computes against `bid:1`. Otherwise the button should not be offered when the addendum predates the frozen bid.
- **Actual:**
  - CO-001 "Change since Addendum 1" is created from the **pre-addendum** baseline: 4 lines, **−$616.62**, labelled "from bid #1". It can be approved.
  - The ledger then shows approved −616.62 on top of an award that already reflects the −$600 change.
  - On a project whose estimate was $0 at record time (B22) the same button would bill the whole takeoff ($4,782.40).
- **Errors:** none.
- **Cause (confirmed):**
  - `frontend/src/components/AddendaPanel.jsx:75` always sends `from: record.estimate_baseline.id`.
  - `:97` offers "Create change order" whenever `ledger.awarded`.
  - `backend/change_orders.py:315` takes `baseline = body.get("from") or f"bid:{frozen['number']}"` and never checks that the frozen bid predates the addendum baseline.
- **Screenshots:** `shots/22-change-order-rebills-addendum-after-award.png`, `H06:shots/92-C-change-since-awarded.png`, `H06:shots/93-C-change-order-created.png`, `H06:shots/99-C-CO-from-takeoff-change.png`

---

## High

### B02 — The free tier never shows or uses sheet numbers in the addenda flow (picker, Details, Slip-sheet, gate, agent tools), although the free reader has read them
- **Severity:** high
- **Scenarios:** H01-03, H02-B06/B17, H03, H04, H05-B5, H06-11, H07-B19, H08-B2, H09-B02
- **Known problem:** 3
- **Repro:**
  1. Create a project from clinic_bid_set.pdf. The Plan set reads A0.1–S1.1 within about 2 s.
  2. Documents > Addenda: drop addendum_02.pdf, enter No. 2, Record.
  3. Look at "Pair the pages", then Details, then Carry takeoffs forward.
  4. Click Auto-match sheets.
- **Expected:**
  - Rows read "A2.1 · addendum_02 p.2" against "A2.1 · clinic_bid_set p.3".
  - Equal sheet numbers are at least suggested for free. AGENTS.md lists sheet numbers as free.
- **Actual:**
  - The picker shows file and page only ("addendum_02 p.2…p.5" against "clinic_bid_set p.1…p.6").
  - Details shows Sheet no. and Title as "—".
  - The Slip-sheet shows "? · clinic_bid_set p.N" and "The Plan Indexer has not read every page of this set…".
  - The API returns `sheet_no: null` and `read_by: "not_read"` on every page and every link target. `/plan-index?sheets=true` has A2.1 etc. for the same pages, and MCP `name_sheets` does too.
  - On the 60-sheet re-issue all 15 pages are "unread", and Auto-match answers with the paid card, so 15 hand pairings are needed (H09).
  - The send gate reads "clinic_bid_set.pdf p.2 (3 takeoffs…)".
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/addenda.py:80-98` `_bare_pages` sets `sheet_no: None` ("Without the Plan Indexer nothing reads a sheet number").
  - `:107-118` `file_pages` falls back to it on `PaidFeatureLocked`.
  - `:166-168` `prior_pool` and `:193-198` `match_addendum` turn the lock into unread rows.
  - `backend/revision_api.py:438-456` `_pages` reads `sheet_no` only from `plan_index.pages_for` (the Plan Indexer).
  - `backend/main.py:20194` with `plan_index.py:1065-1068` (`keep_numbers=True`) writes the unread `None` back.
  - The free `os_reading` numbers are never consulted.
- **Screenshots:** `shots/03-picker-file-names-no-sheet-numbers.png`, `shots/05-slipsheet-from-addenda-transparent.png`, `shots/27-rerecorded-addendum-breaks-chain.png`, `H09:shots/83-s8-probe-after-auto-match-1280.png`

### B03 — A carry stores the new sheet's scale unconfirmed, so carried takeoffs lose their quantity, every estimate sync fails with 422, and the message blames "an agent"
- **Severity:** high
- **Scenarios:** H02-B04, H03-B04/B05, H04-03, H09-B07
- **Known problem:** related to 7 and 11
- **Repro (pick one):**
  - **(a) Vector chain:** record Add 1 and carry, then record Add 2 over Add 1's A2.1 and carry (or carry Rev 2 A1.1 over Add 2 A1.1).
  - **(b) Scans:** use a scanned bid plus a scanned revision at a different scale, Align by 2 points, then carry.
  - Then open the Estimate, or edit anything on the canvas.
- **Expected:** a person ran the carry on a drawing at the same scale (or with their own alignment), so the scale is confirmed, or at most flagged on that one sheet with honest wording. Unchanged takeoffs keep their quantity.
- **Actual:**
  - The carry note reads "scale carried … — confirm it on the sheet", together with a false "may be misaligned".
  - `scale_origin.confirmed` is false and the carried shapes have no `computed.area_sf`.
  - H03: the Delta ledger shows SF 1,668.23 → 1,185.54 (−482.69) with "from changes 0, elsewhere 0".
  - `POST /canvas/commit` returns 422 "Physical calibration needs confirmation: **an agent set this sheet's scale** and nobody confirmed it", and the Estimate shows "Could not bring the canvas changes in".
  - H09 (raster, 15 sheets): `GET /priced-estimate?optional=1` returns 422 16 times, 20 console errors per canvas session, and "Not in estimate yet" for the whole project.
  - The Scale chip shows no warning. Only the popover item "Confirm the scale carried from the earlier sheet" fixes it.
- **Errors:**
  - 422 `POST /api/projects/<pid>/canvas/commit` (H02 ×6, H03 ×2, H09 ×4)
  - 422 `GET /priced-estimate?optional=1` (H09 ×16)
  - console "Failed to load resource: 422"
- **Cause:**
  - Confirmed:
    - `backend/revision_api.py:150-163` `_same_drawing_scale` needs a vector compare at scale 1 with ≥50 % of the base lines unchanged. An earlier addendum's revision cloud, or any re-scan, fails that test.
    - `:657-672` then writes `confirmed: False`.
    - `backend/agent_runtime/calibration.py:139-145` raises 422 with fixed "an agent set this sheet's scale" wording.
  - Reported, not re-checked: that `main.py:3732` `priced_estimate(optional=1)` swallows only 404.
- **Screenshots:** `shots/23-estimate-422-agent-set-scale.png`, `shots/24-scan-carry-ledger-loses-482SF.png`, `shots/26-rev2-carry-leaves-takeoff-stranded.png`, `H02:shots/48-s6-rev2-A1.1-scale-popover.png`, `H04:shots/22-s3-add2-carried.png`

### B04 — Carried suggestions keep the old geometry (no re-fit to the new linework)
- **Severity:** high
- **Scenarios:** H01-10, H02-B09, H03, H04-06, H05-B1, H06-08, H07-B06, H08-B8
- **Known problem:** 9
- **Repro:** take off rooms 104 and 105 on bid A2.1 (320 SF each). Record Addendum 1, which moves the wall 6 ft east, then Carry takeoffs forward. Look at the suggestions and the Delta ledger.
- **Expected:** suggestions follow the new walls (104 = 416 SF, 105 = 224 SF), or are clearly marked "old outline, re-trace".
- **Actual:**
  - The suggestions are copies of the bid outline: 320/320 SF, and the wall run stays on x = 80.
  - The ledger shows "320 SF → 320 SF".
  - Other cases:
    - 109 stays 540 SF after the 270/270 split.
    - 101 stays 480 SF after the ASI vestibule (truth 400).
    - Footing C-3 stays 16 SF (truth 25 SF, F3).
  - Keeping them freezes stale quantities. H06 had to delete and redraw.
- **Errors:** none.
- **Cause (confirmed):** `backend/revision_api.py:686-712` builds the suggestion as `sug = json.loads(json.dumps(cp))`, where `cp` is the alignment-transformed copy from `rc.carry_shapes`, and sets `proposed_verts_norm = sug["verts_norm"]`. Nothing re-traces the outline.
- **Screenshots:** `shots/14-suggestion-keeps-old-outline.png`, `H06:shots/52-review-suggestions-panel.png`, `H01:shots/77-ledger-after-carry.png`

### B05 — Chained re-issues strand takeoff: a second carry cannot reach takeoff two issues back, and pending suggestions stay on the superseded page
- **Severity:** high
- **Scenarios:** H02-B02, H04-06
- **Known problem:** new (relates to 9)
- **Repro:**
  1. Seed takeoff on bid A1.1, A2.1 and E1.1.
  2. Record Addendum 2, pair it and Carry. Leave the 7 suggestions unreviewed.
  3. Record Revision 2, pair all 7 pages with the current sheets, and Carry.
- **Expected:** the takeoff still counting on the bid sheets is offered for the Revision 2 sheets, or the earlier suggestions follow the chain, or the app warns where 7 takeoffs still count two issues back.
- **Actual:**
  - The carry reports "5 takeoffs moved; 0 cross changed linework", "3 left where they were (a suggestion still waiting for review)" and "1 left where they were".
  - Nothing reaches Rev 2 A2.1. 7 counted takeoffs stay on twice-superseded bid sheets, and 7 suggestions sit on superseded Add 2 pages.
  - "Keep all · 7 suggestions" would keep them onto superseded pages.
  - The send gate flags the problem, but no carry path can clear it.
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/revision_api.py:482-485` counts only reviewed shapes.
  - `:488-490` builds `base_pool` without pages superseded by a page outside the incoming set (`superseded_elsewhere`).
  - `:632-638` removes the originals of waiting suggestions (`waiting`) from the carry pool.
- **Screenshots:** `shots/26-rev2-carry-leaves-takeoff-stranded.png`, `H02:shots/32-s5-canvas-bid-A2.1-twice-superseded.png`, `H02:shots/37-s5-canvas-add2-A2.1-with-stranded-suggestions.png`, `H02:shots/42-s6-proposal-send-gate.png`

### B06 — Documents > Plan set never hides or marks superseded sheets: 3 identical A2.1 cards, "Plan set 18" for a 7-sheet current set
- **Severity:** high
- **Scenarios:** H01-04, H02-B01, H04-11, H07-B21, H09-B10
- **Known problem:** 4
- **Repro:** record and pair Addendum 2 and Revision 2, then open Documents > Plan set.
- **Expected:** the current sheets only, each with a Rev badge, and older issues folded or marked superseded. The count is 7.
- **Actual:**
  - "Plan set 18". A1.1, A2.1 and E1.1 each appear three times as identical cards.
  - The order is by file name.
  - Only the canvas gallery shows `rev N`, `superseded` and `new` chips.
  - The gallery button is icon-only when the canvas top bar is under 1450 px wide (1280 viewport); it is labelled "Sheets" at 1600–1920.
- **Errors:** none.
- **Cause (confirmed):**
  - `frontend/src/pages/project/DocsTab.jsx:375` defines `SheetIndexTable` (with a Rev column) but never renders it. Only `SheetGrid` is rendered (`:508`).
  - `backend/plan_index.py:1206/1232/1253` set `superseded_by` only from **file-level** supersession. The page lineage from addenda (`addenda.lineage`) is never merged.
  - The canvas label is hidden by `frontend/src/styles/canvas.css:1024-1026`.
- **Screenshots:** `shots/06-planset-three-versions-no-badge.png`, `shots/07-canvas-gallery-rev-chips.png`, `H01:shots/63-canvas-gallery-grid-icon.png`

### B07 — Recording an addendum silently ticks it "acknowledged" on the proposal, and deleting the record leaves the acknowledgement
- **Severity:** high
- **Scenarios:** H01-13, H02-B10, H04-04, H05-B6, H06-06, H07-B10, H08-B11 (also through the agent's `record_addendum`)
- **Known problem:** 12
- **Repro:**
  1. Record Addendum 1 and read `GET /addenda.acknowledged` and Proposal > Addenda.
  2. Record more, then delete every record.
  3. Open the Proposal preview.
- **Expected:** acknowledgement is the estimator's explicit choice, and a deleted record is not printed as acknowledged.
- **Actual:**
  - `acknowledged: ["Addendum 1"]` immediately after Record. The proposal box is pre-ticked, even on a bid already sent before the addendum (H06).
  - After all four records were deleted, the proposal reads "None recorded", yet the preview prints **ADDENDA ACKNOWLEDGED: Addendum 1, Addendum 2, ASI 001, Addendum 3**, and the readiness check counts them as done.
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/main.py:20262` calls `addenda.acknowledge(cur, label)` inside the record write.
  - `backend/addenda.py:249-256` (substring match, so "Addendum 1" matches "Addendum 10").
  - `backend/main.py:20303-20305`: the delete docstring keeps the line on purpose.
  - `backend/tests/test_addenda.py` asserts the current behaviour (per D11).
- **Screenshots:** `shots/20-proposal-acknowledges-deleted-addenda.png`, `H06:shots/85-C-proposal-addenda-auto-ticked.png`

### B08 — The Slip-sheet dialog opened from Documents > Addenda is transparent: the page shows through the table and the result
- **Severity:** high
- **Scenarios:** H02-B03, H03-B06, H07-B22, H09-B01
- **Known problem:** new
- **Repro:** Documents > Addenda > on a recorded addendum, click Carry takeoffs forward. Seen at 1280, 1440, 1600 and 1920 px.
- **Expected:** an opaque dialog over a dimmed page.
- **Actual:** the computed `background-color` of `.slp-dialog` is `rgba(0,0,0,0)` and its border is gone. The paid card, tabs and picker text interleave with the rows and with the carry result. The canvas path (Compare > Slip-sheet…) is fine.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/pages/project/workspace.css:230` is `.pw-addenda .addenda-embedded > div:last-child > div:last-child {… border:0 !important; background:none !important}`. `frontend/src/components/AddendaPanel.jsx:368` renders `<SlipSheetDialog>` inline as the panel's last child, so scrim > dialog matches that rule.
- **Screenshots:** `shots/05-slipsheet-from-addenda-transparent.png`, `shots/26-rev2-carry-leaves-takeoff-stranded.png`, `H09:shots/78-s8-slipsheet-dialog-transparent-body-1280.png`

### B09 — Recording a deleted addendum again appends it last, so the chain cannot be rebuilt
- **Severity:** high
- **Scenarios:** H04-01
- **Known problem:** new
- **Repro:**
  1. Record Add 1, Add 2, ASI 001 and Add 3.
  2. Undo Add 2's A2.1 pairing, then delete Add 1.
  3. Record Add 1 again and pair it with bid A2.1.
  4. Open Add 2's picker.
- **Expected:** records are ordered by issue, and Add 2 can be paired over Add 1 again.
- **Actual:**
  - Add 1 becomes the newest record. Its picker offers later documents (addendum_02, asi_01, renumbered.pdf pages) as sheets it could replace.
  - Add 2's picker no longer lists addendum_01 p.2 (the API answers 404 "not a live prior page").
  - The picker shows bid p.3 as "Unchanged so far". Clicking it returns 409 "already superseded by addendum_01.pdf#2".
  - The A2.1 chain stays broken.
- **Errors:**
  - 409 `POST /sheet-revisions/link`
  - 404 on the API link
  - matching console line
- **Cause (confirmed):**
  - `backend/addenda.py:143-145` `prior_pool` splits records into earlier and later by list position.
  - `:149` "superseded" looks only at earlier records.
  - `backend/main.py:20261` appends every new record.
- **Screenshots:** `shots/27-rerecorded-addendum-breaks-chain.png`, `H04:shots/56-s7-rerecorded-add1-targets.png`, `H04:shots/58-s8-offered-target-refused.png`

### B10 — Undo (unlink) is allowed on a page a later record links over, while Delete is refused; the chain splits into two current sheets and the carry is not undone
- **Severity:** high
- **Scenarios:** H04-02
- **Known problem:** new
- **Repro:**
  1. Add 2 pairs A1.1 over bid A1.1, and ASI 001 pairs A1.1 over Add 2's A1.1.
  2. In Add 2's picker, click Undo on addendum_02 p.3.
- **Expected:** refused like Delete ("ASI 001 links over this page"), or the later link is repaired and the carry undone.
- **Actual:**
  - No message. Bid A1.1 becomes current again while ASI A1.1 is also current.
  - The ASI's history loses the bid sheet (rev 2 instead of 3).
  - Carried shapes and suggestions stay on a page that now supersedes nothing.
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/addenda.py:340-350` (`mark_new` and `unlink`) never checks later records.
  - `backend/main.py:20313-20319` (delete) does check them.
  - Unlink does not call `revision_api.undo_carries` (only delete does, `main.py:20330`).
- **Screenshots:** `H04:shots/52-s7-undo-add2-A1.1-midchain.png`, `H04:shots/53-s7-bid-A1.1-after-midchain-undo.png`, `H04:shots/54-s7-asi-compare-options-after-undo.png`

### B11 — Canvas Revisions compare counts unkept carry suggestions as takeoff: "ordered SF 640 → 1,280 (+640)" right after a carry
- **Severity:** high
- **Scenarios:** H01-12
- **Known problem:** new
- **Repro:** carry Addendum 1 and keep nothing. On the canvas, More > Revisions > Compare "Estimate before Addendum 1" → "Current takeoff".
- **Expected:** no change (suggestions do not count). This matches the Estimate and "Change since", which both show $0.
- **Actual:** "ordered SF 640 → 1,280 (+640) · 3 conditions moved", with FLR-1 +640 SF, WALL-1 +16 LF and DOOR-1 +1 EA.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/lib/revisions.js:136-139` `diffTakeoffs` passes all shapes to `conditionTotals`. `frontend/src/lib/totals.js:273` filters by condition only, never by `origin.reviewed === false`.
- **Screenshots:** `shots/28-revisions-panel-counts-suggestions.png`

### B12 — Scan auto-alignment is translation-only but reported as a successful alignment; one changed region covers the whole page
- **Severity:** high
- **Scenarios:** H03-B01
- **Known problem:** new (raster variant of 7)
- **Repro:** use a scanned bid A1.1 and a scanned revision (rotated 0.7°, scaled 1.015, offset). Record, pair, and open Compare.
- **Expected:** rotation and scale are estimated, or the panel says the auto alignment failed and asks for two points.
- **Actual:**
  - "By matching the scans' ink · offset −41, −36 px".
  - One 84,937 px region over the whole sheet, hitting all 8 takeoffs including unchanged room 101.
  - The correct "may be misaligned" note sits at the bottom of the panel, under an Alignment line that reads as success.
- **Errors:** none.
- **Cause (confirmed):** `backend/revision_api.py:116-122` (`_raster_diff`, `auto=True`) only applies `rc.estimate_shift`, a whole-pixel translation. There is no rotation or scale search.
- **Screenshots:** `shots/25-scan-auto-align-one-whole-page-region.png`

### B13 — The two-point alignment is forgotten (on reopen and after a carry), and a carry from Addenda ignores it with no warning
- **Severity:** high
- **Scenarios:** H03-B02, H03-B07
- **Known problem:** new
- **Repro:**
  1. Align a scan pair by 2 points (4 regions, cross-fade lines up). Carry, then reopen Compare.
  2. Separately, carry from Documents > Addenda without opening Compare.
- **Expected:** the person's alignment is stored with the pair and reused by Compare, the ledger and the carry. A carry over a known-misaligned pair warns first.
- **Actual:**
  - On reopen the alignment is back to the translation-only auto alignment: one whole-sheet region, and the ledger entry "84937 changed lines".
  - The Addenda carry ran on the bad alignment. All 8 takeoffs became suggestions, room 101 is off by about 0.7 ft and rotated the wrong way, and the scale is ×1.015 off and unconfirmed.
- **Errors:** none.
- **Cause (confirmed):**
  - `frontend/src/components/RevisionOverlay.jsx:62` keeps `alignment` in session state only, and `:77` resets it.
  - `frontend/src/components/SlipSheetDialog.jsx:51` sends `prefer.alignment` only when opened from the overlay.
- **Screenshots:** `H03:shots/181-B-compare-reopened-after-carry-alignment-forgotten.png`, `H03:shots/161-D-slipsheet-from-addenda-no-align.png`, `H03:shots/162-D-slipsheet-carried-no-align.png`

### B14 — Measured conditions with a second measure read "Needs quantity" in the Estimate (concrete volume with a depth; a wall-area run on a flooring Area condition), so their addendum deltas can never show
- **Severity:** high
- **Scenarios:** H07-B01, H05-B9
- **Known problem:** new (not revision-specific, but it blocks CY and wall deltas)
- **Repro:**
  - **Volume:** add the condition FTG-F2 (Concrete, Volume, depth 1 ft), draw 15 footings on S1.1 (8.89 CY on the canvas), then open the Estimate.
  - **Wall area:** add TILE-1 (Flooring, Area, height 8) and draw a Wall-area run (208 SF of wall).
- **Expected:** an 8.89 CY line and a 208 SF line waiting for a price.
- **Actual:** "Add qty" and "Needs quantity". A typed unit price is ignored, and the overview says both "carries no measured quantity" and "8.89 CY not priced".
- **Errors:** none.
- **Cause:**
  - Confirmed for volume: `backend/modules/estimator_guide/engines/takeoff.py:1442-1464` `emit_measured` needs exactly one measure. `backend/main.py:22489-22500` adds `volume_cy` on top of `area_sf` (and `perimeter_lf`), so `len(found) != 1` → False → needs-qty line.
  - Unconfirmed but same function: the wall-area case, because `main.py:22451-22457` adds a surface-area shape to both `area_sf` and `wall_sf`.
- **Screenshots:** `H07:shots/20-estimate-priced.png`, `H05:shots/29-estimate-before.png`

### B15 — The Delta ledger hides added fixtures: "EA 45 → 45, change 0 ✓" after Addendum 2 adds 4 type A and 2 type B fixtures
- **Severity:** high
- **Scenarios:** H07-B03
- **Known problem:** new
- **Repro:** count 32 FIX-A and 13 FIX-B on bid E1.1. Record Addendum 2, pair and carry. Open new E1.1 > Compare > Delta ledger.
- **Expected:** the ledger says fixtures were added in 111 and the corridor that no takeoff covers yet, and the EA row is not marked complete.
- **Actual:**
  - EA 45 → 45 with a check mark. The added regions are behind "show the 8 changes that touch no takeoff".
  - The region labels merge text ("CORRIDOR → CORRIDORB").
  - After hand counting, one EA row (45 → 51) still mixes both fixture types.
- **Errors:** none.
- **Cause (unconfirmed):** the ledger by default lists only changes with takeoffs and checks counted quantities only (`frontend/src/lib/revisionLedger.js`, not pinned to a line).
- **Screenshots:** `shots/29-ledger-E1.1-added-fixtures-hidden.png`, `H07:shots/117-en-ledger-E1.1.png`

### B16 — The agent's compare_sheets result drops every region's text change, so an agent cannot say what changed on regions without takeoff
- **Severity:** high
- **Scenarios:** H08-B1
- **Known problem:** new
- **Repro:** over MCP (local, sign-in gate off), call `compare_sheets {sheet_a:'clinic_bid_set.pdf#3', sheet_b:'addendum_01.pdf#2'}` and compare the result with `GET /canvas/sheet-compare`.
- **Expected:** the agent sees each region's text changes: 20′-0″ → 26′-0″, BID SET → ADDENDUM NO. 1, and F2 → F3 on S1.1.
- **Actual:** regions carry only id, type, bounds, segment_count and shape_ids. Text appears only inside ledger entries that touch a takeoff.
- **Errors:** none.
- **Cause (confirmed):** `backend/agent_tools.py:4617-4626` `_view_sheet_compare` keeps `("id","type","bounds_norm","segment_count","shape_ids")` only.
- **Screenshots:** `H08:mcp-out/11-compare-A2.1-bid-vs-add1.json`, `H08:mcp-out/35-S1.1-bid-vs-rev2.json`, `H08:shots/13-s11-ui-compare-add1-A2.1.png`

---

## Medium

### B17 — Compare noise: cloud arcs counted as lines, a false "sheets may be misaligned", and text-only labels for moved linework
- **Severity:** medium
- **Scenarios:** H01-08, H02-B05, H04-12, H05-B7, H07-B08, H08-B4/B10, H09-B06
- **Known problem:** 7
- **Repro:** open Compare on any addendum sheet. Examples:
  - Add 1 A2.1
  - Add 2 A1.1 against the bid
  - Add 1 → Add 2 A2.1
  - any of the 15 sheets in the 60-sheet re-issue
- **Expected:** a handful of regions labelled by what changed (wall moved, door added), no misalignment note at offset 0,0, and clouds and deltas set apart.
- **Actual:**
  - Line counts:
    - 13 removed, 352 added (Add 1 A2.1, one cloud)
    - 17 removed, 940 added (Add 2 A1.1)
    - 4 removed, 231 added for a single box move (H09, all 15 sheets)
    - 431 removed, 154 added for a door swing (Rev 2 A2.1)
  - The false "most of the sheet differs: the sheets may be misaligned" appeared on:
    - Add 2 A1.1 and A2.1
    - Rev 2 A1.1
    - 4 of 5 chain compares
    - all 15 H09 sheets
  - It did not appear on Add 1 A2.1 (H01, H05).
  - Region labels:
    - the moved wall reads "text removed: 20′-0″ (+4 more)"
    - the delta reads "text added: '1'"
    - a door swing reads "text removed '2'"
    - moved room tags read "removed 104 / added 104"
    - dimension changes repeat as extra regions
  - The 1,580 figure in the original report is fixture-specific; the mechanism is the same.
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/revision_compare.py:606-609` flags `cloud` only on a pure "added" cluster, so a cloud merged with a moved wall keeps its chords.
  - `:682-684` counts every chord.
  - `backend/revision_api.py:362-370` uses a count-ratio "lopsided" test.
  - `frontend/src/components/RevisionOverlay.jsx:425` prints `entrySummary` of `text_changes` ahead of linework for any region with text.
- **Screenshots:** `shots/09-compare-A2.1-cloud-352-lines-text-labels.png`, `shots/10-compare-one-box-move-misaligned-note.png`, `shots/11-compare-A1.1-940-added-lines.png`, `H02:shots/36-s5-compare-rev2-A2.1.png`

### B18 — Schedule compare gives up: Rev 2 A5.1 shows "2923 added" and "text changes are not listed"; VCT-1 → LVT-1 is never named
- **Severity:** medium
- **Scenarios:** H07-B07, H08-B5
- **Known problem:** 7
- **Repro:** record Revision 2, pair p.5 with A5.1, and open Compare (or call `compare_sheets`).
- **Expected:** "104 FLOOR VCT-1 → LVT-1" and "row 111 added".
- **Actual:** "0 removed, 2923 added", with regions "11 lines", "Revision cloud" ×2 and "1 lines" ×2. The notes say text differs almost everywhere, plus a false misalignment note.
- **Errors:** none.
- **Cause (confirmed):** `backend/revision_api.py:38` sets `TEXT_MAX_CHANGES = 40`, and `:295` gives up above it or above `TEXT_MAX_FRAC`. The text diff is positional, so one inserted row shifts every row below it.
- **Screenshots:** `shots/12-compare-A5.1-schedule-no-text-change.png`

### B19 — A vector sheet revised by a scan (or the reverse) gives a noise-dominated raster compare even when exactly aligned
- **Severity:** medium (H03 rated it high; it is limited to mixed vector/scan pairs)
- **Scenarios:** H03-B03
- **Known problem:** 7
- **Repro:** use a vector bid A1.1 with a scanned revision, or a scanned bid with a vector Add 2 A1.1. Align by 2 points.
- **Expected:** the same clean 4 regions that scan-to-scan gives.
- **Actual:**
  - Vector → scan: 1 region over the whole plan, hitting 7 of 8 takeoffs.
  - Scan → vector: 17 regions, 15 of them 4–8 px specks. With the exact alignment it gives 72 regions.
- **Errors:** none.
- **Cause (reported, not re-checked line by line):** `backend/revision_compare.py:737-766` `diff_raster` compares absolute grey levels with no paper and ink normalisation. `min_blob=4` lets specks through.
- **Screenshots:** `H03:shots/140-C-compare-after-2pt-align.png`, `H03:shots/100-B-compare-after-2pt-align.png`

### B20 — False "N possible double counts" after a carry, labelled "AI draft · measured twice", with "Trim the newer"
- **Severity:** medium
- **Scenarios:** H01-09, H02-B08, H04-13, H05-B2, H06-07, H07-B11, H09-B11. H03 did not see it, because its unconfirmed scale left the suggestions without areas.
- **Known problem:** 8
- **Repro:** carry any addendum that leaves suggestions, then open the new sheet's double-count chip.
- **Expected:** a pending suggestion against the original it replaces is not a double count, and no "AI draft" label appears when no AI ran.
- **Actual:**
  - Counts seen: "4 possible double counts · about $4,210", and 6, 7, 13, 15 and 19 in other runs.
  - Rows read "AI draft · FLR-1 measured twice over the same area" with "Trim the newer" or "Remove the newer", which would delete the suggestion.
  - The flags clear only after every suggestion is kept.
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/overlap_guard.py:530` sets `ai = origin.reviewed is False`.
  - `find_overlaps` (`:585`) has no `replaces_shape_id` exclusion.
  - `backend/overlap_api.py:110` applies the same rule.
  - `frontend/src/lib/quantityQa.js:67` prints "AI draft".
- **Screenshots:** `shots/13-double-counts-ai-draft-trim-newer.png`, `shots/14-suggestion-keeps-old-outline.png`

### B21 — The "Change since Addendum N" table shows unrounded floats, English-only headers, no material/labor role or units, and a count that is not the rows listed
- **Severity:** medium
- **Scenarios:** H06-02, H07-B09
- **Known problem:** 10
- **Repro:** once the takeoff has changed after recording, open Documents > Addenda > Change since Addendum N (English, then Español or Deutsch).
- **Expected:** rounded quantities with units, rows labelled material or labor, translated headers, and a count that matches the rows.
- **Actual:**
  - Quantities: "100.80000000000001", "3527.999748 → 3689.999685 · 161.99993700000005".
  - Two identical "Vinyl composition tile VCT-1" rows with no role.
  - Headers ITEM / QTY BEFORE / QTY NOW / QTY CHANGE / COST CHANGE stay English in es and de.
  - "4 measure changes" (es: "4 cambios de medición") over 3 rows.
- **Errors:** none.
- **Cause (confirmed):**
  - `frontend/src/components/AddendaPanel.jsx:92` counts `diff.measures.length`.
  - `:93` uses a literal English header array.
  - `:94` prints raw values and the untranslated "Needs quantity" / "Unpriced".
  - `backend/estimate_diff.py:118` computes `qty_delta = aqty - bqty` unrounded.
- **Screenshots:** `shots/15-change-since-unrounded-floats.png`, `shots/17-change-since-spanish-english-headers.png`

### B22 — If the estimate was $0 when the addendum was recorded, "Change since" presents the whole later takeoff as the addendum's change
- **Severity:** medium
- **Scenarios:** H06-04
- **Known problem:** 10
- **Repro:**
  1. Create an estimate with one manual line at qty 0.
  2. Record Addendum 1.
  3. Take off 104/105 on the addendum sheet.
  4. Open Change since Addendum 1.
- **Expected:** "the estimate was empty when this was recorded", or no comparison.
- **Actual:** "Bid $0.00 → $4,782.40 · difference $4,782.40 · 2 measure changes", with rows 0 → 672 and 0 → 640. With no estimate at all, no baseline is banked, which is fine.
- **Errors:** none.
- **Cause (confirmed):** `backend/main.py:20243-20250` banks `estimate_baseline` whenever model bytes exist. `frontend/src/components/AddendaPanel.jsx:63` shows the panel whenever that id exists.
- **Screenshots:** `shots/16-change-since-empty-baseline-whole-takeoff.png`

### B23 — "Change since" reports "$0.00 · 0 measure changes" while suggestions are pending, takeoff still counts on replaced sheets, or a locked bid has unsent changes (and offers Reprice)
- **Severity:** medium
- **Scenarios:** H02-B13, H06-05
- **Known problem:** new
- **Repro:**
  - After the Add 2 and Rev 2 carries with suggestions unkept, open Change since. Or:
  - On a submitted (locked) bid, carry, keep, redraw, then open Change since.
- **Expected:** the panel says the quantities are not updated yet (N suggestions pending, N takeoffs on replaced sheets, or N canvas changes not in the locked estimate).
- **Actual:** "$0.00 · 0 measure changes" with an empty table. On the locked bid it also offers Reprice bid, which then saves an identical Bid #2.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/components/AddendaPanel.jsx:63-68` diffs the estimate model only. It reads neither the suggestions nor the lock's owed state.
- **Screenshots:** `H02:shots/39-s5-change-since-revision2.png`, `H06:shots/57-change-since-addendum-1-locked-bid.png`

### B24 — Change-order lines, the editor and the PDF carry float noise ("100.80000000000001", "6.1") and no currency formatting
- **Severity:** medium
- **Scenarios:** H06-03
- **Known problem:** 10
- **Repro:** create CO-001 from Change since (B01), open it, and download the Change order PDF.
- **Expected:** 100.8 sf and $6.10.
- **Actual:**
  - Editor quantities: "100.80000000000001", "96.0", "-105.6".
  - PDF rows: "100.80000000000001 sf 3.25 327.60" and "-105.6 sf 6.1 -644.16".
- **Errors:** none.
- **Cause (confirmed):** `backend/ledger_api.py:59-63` prints the raw line fields with `esc()`. The quantity comes from the unrounded `estimate_diff.py:118`.
- **Screenshots:** `shots/22-change-order-rebills-addendum-after-award.png`, `H06:shots/C-CO-001-pdf-page1.png`

### B25 — The addendum file joins the plan set before it is recorded, the bid set stays tickable as a "file this addendum delivered", and the tick is lost on reload
- **Severity:** medium
- **Scenarios:** H01-02, H02-B07, H03-B08, H05-B12, H06-10, H07-B20, H09-B09
- **Known problem:** 2
- **Repro:** Documents > Addenda: drop addendum_01.pdf, and do not record yet. Look at the tabs and the file list, then reload.
- **Expected:** the pages are held as "to be recorded", and only the dropped and unclaimed non-base files are offered.
- **Actual:**
  - Plan set counts: 6 → 8 (11 with Add 2, 18 with Rev 2, 60 → 75 for H09). The narrative page joins as a sheet.
  - clinic_bid_set.pdf can be ticked, also after recording, and the server accepts it.
  - After a reload the dropped file is unticked, and Record addendum is disabled with no reason given.
- **Errors:** none.
- **Cause (confirmed):**
  - `frontend/src/components/AddendaPanel.jsx:144-155` uploads through the ordinary `api.uploadDocuments`.
  - `:138` sets `unclaimed` = every file with no `addendum_id`, the bid set included.
  - `:153` ticks fresh files in React state only.
  - `backend/addenda.py:259-276` `validate_files` does not refuse the base set.
- **Screenshots:** `shots/02-addenda-drop-planset8-bid-set-tickable.png`, `shots/08-revision-form-hint-before-addendum.png`, `H01:shots/41-planset-before-recording-addendum.png`

### B26 — Nothing prompts when an upload re-issues existing sheet numbers, and Foreman has no addenda mission (and is off when signed out)
- **Severity:** medium
- **Scenarios:** H01-15, H02-B11, H04-15, H09-B08
- **Known problem:** 14
- **Repro:** Documents > Upload revision_2_full_set.pdf (or addendum_01.pdf, or the 15-sheet re-issue).
- **Expected:** "7 sheets in this file re-issue A0.1, A1.1… Record it as an addendum/revision?"
- **Actual:**
  - No dialog, notice or toast. The Plan set silently grows (11 → 18, 60 → 75).
  - `/api/guide/flow` returns `{enabled:false, reason:"signed_out"}`.
- **Errors:** none.
- **Cause (confirmed):**
  - `backend/main.py:1963` `_link_revision` runs only on a file-name collision (callers `:2195, :2242, :2347, :2488`).
  - `backend/setup_guide.py:82-83` disables the guide when signed out.
  - `backend/setup_guide_flow.json` has 19 missions, none about addenda or revisions. `frontend/src/guide` has no "addend" string.
- **Screenshots:** `shots/21-reissue-upload-no-prompt-planset75.png`, `H02:shots/24-s4-planset-after-rev2-upload-full.png`

### B27 — The Plan Indexer upsell card covers the free flow (top of Documents in every view, over the canvas drawing, over the Revisions table)
- **Severity:** medium
- **Scenarios:** all nine (H01-01, H02-B20, H04-10, H05-B11, H06-13, H07-B17, H08-B12, H09-B13)
- **Known problem:** 1
- **Repro:** as a free user, open Documents, or any sheet on the canvas.
- **Expected:** no paid upsell over a free workflow, or one that is dismissible and stays dismissed. Its "This needs the Plan Indexer" has no referent on these pages.
- **Actual:**
  - A large "Add Plan Indexer" card sits at the top of Documents (also on Addenda) and floats over the lower middle of the canvas.
  - It covered rooms during review (H06) and the Revisions compare table (H01).
  - It is untranslated in es and de.
- **Errors:** none.
- **Cause (confirmed):**
  - Documents: `frontend/src/pages/project/DocsTab.jsx:460` (`showRead … || idx?.locked`), `:470` and `:242`.
  - Canvas: `frontend/src/components/PlanIndexProgress.jsx:73-81` renders the locked card when the Marketplace flag is open. Which mount floats over the sheet was not pinned (D11).
- **Screenshots:** `shots/01-planindexer-card-over-canvas.png`, `shots/28-revisions-panel-counts-suggestions.png`

### B28 — Documents > Plan set does not refresh when the free reader finishes numbering
- **Severity:** medium
- **Scenarios:** H01-16, H09-B04
- **Known problem:** new
- **Repro:** create a project with large_set_60.pdf and stay on Documents (no reload). Or Documents > Upload a re-issue.
- **Expected:** the cards regroup with sheet numbers once `/plan-index` has them. The API had all 60 at 1.98 s.
- **Actual:**
  - "Unnumbered 60 sheets · Scale not read" still after 240 s. Only a reload fixes it.
  - After an upload the tab says 75 while the groups list 60.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/pages/project/DocsTab.jsx:438-444` re-fetches only on `[id, sig, planIndex?.state, docs.length]`. `sig` is sha256 plus the Indexer's `indexed` flag, and neither changes when the free pass numbers pages.
- **Screenshots:** `H09:shots/09-s2b-planset-after-wait-no-reload-1280.png`, `shots/21-reissue-upload-no-prompt-planset75.png`

### B29 — New takeoff can be drawn on a sheet an addendum superseded, and it counts
- **Severity:** medium
- **Scenarios:** H02-B12
- **Known problem:** new
- **Repro:** open bid A1.1, which is superseded by Add 2 and then Rev 2, and draw a Rect.
- **Expected:** refused or warned, as the app already does for sheets a page edit superseded.
- **Actual:** saved (346 SF VCT-1) and counted. The only hint is the existing banner.
- **Errors:** none.
- **Cause (confirmed):** `backend/page_tools_api.py:99-106` `refuse_new_takeoff_on_superseded` looks only at `superseded_reason == "page_edit"`.
- **Screenshots:** `shots/30-takeoff-drawn-on-superseded-sheet.png`

### B30 — A carry cannot be undone on the canvas; only Delete record reverses it
- **Severity:** medium
- **Scenarios:** H05-B4
- **Known problem:** new
- **Repro:** Compare > Slip-sheet… > Carry > Done, then Undo or Ctrl+Z.
- **Expected:** one undo step for the carry.
- **Actual:** "Nothing to undo". Delete record restores everything exactly, but throws away the record and its pairing.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/components/SlipSheetDialog.jsx:48-58` only dispatches `otp:assistant-wrote` and pushes no history entry. The server's inverse, `undo_carries`, is wired to delete only (`backend/main.py:20330`).
- **Screenshots:** `H05:shots/54-slipsheet-carried-2.png`, `H05:shots/52-addendum-deleted-undo-msg.png`

### B31 — The Delta ledger totals by measured unit, not by condition or priced unit
- **Severity:** medium
- **Scenarios:** H05-B3, H07-B04
- **Known problem:** new
- **Repro:** use conditions with roof pitch, flooring, slab volume, wall height and two fixture types. Carry, and open the Delta ledger.
- **Expected:** per-condition before / after / change in each condition's priced unit.
- **Actual:**
  - Roof and floor SF are summed together: "SF 10,166.56" = 5,366.56 sloped roof + 4,800 floor.
  - Drywall is shown in LF, not wall SF.
  - The slab is shown as SF, not CY.
  - FIX-A and FIX-B share one EA row.
- **Errors:** none.
- **Cause (confirmed):** `backend/revision_compare.py:1255-1273` `shape_quantity` chooses the unit from the shape's `measure_role` only. It ignores `measure_kind`, `depth_ft` and the wall height the estimate uses.
- **Screenshots:** `H07:shots/53-en-ledger-A1.1.png`, `H05:shots/42-ledger-after-carry.png`

### B32 — The ledger shows +640 SF of new flooring after 104/105 are redrawn; the true change and the estimate change are 0
- **Severity:** medium
- **Scenarios:** H07-B05
- **Known problem:** new
- **Repro:** after the Add 2 carry, keep the 104/105 suggestions, delete them, and redraw at 416 and 224 SF. Open the Delta ledger.
- **Expected:** VCT 640 → 640.
- **Actual:** "SF 9,526.56 → 10,166.56 +640", with rows "0 → 416" and "0 → 224". "Change since" shows no VCT change.
- **Errors:** none.
- **Cause (unconfirmed):** "before" is built from the `replaces_shape_id` chain, so deleted carried shapes drop out. The two shapes were deleted through the API.
- **Screenshots:** `H07:shots/113-en-ledger-A1.1.png`

### B33 — Estimate "Keep all · N suggestions" keeps nothing when the suggestions are revision-flagged
- **Severity:** medium
- **Scenarios:** H05-B8, H07-B23
- **Known problem:** new
- **Repro:** after a carry, go to Estimate > Keep all · N suggestions.
- **Expected:** they are kept, or the button says they must be reviewed on the canvas.
- **Actual:** the toast "Only flagged suggestions are left: look at them on the canvas before keeping them." appears. Nothing is kept, and the label stays.
- **Errors:** none.
- **Cause:**
  - Confirmed: `frontend/src/components/assistant/keepSuggestions.js:18`.
  - Reported, not re-checked: the label counts flagged suggestions (`lib/proposalReview.js:101`).
- **Screenshots:** `H05:shots/59-estimate-keep-all-clicked.png`, `shots/23-estimate-422-agent-set-scale.png`

### B34 — Picker search finds nothing for a sheet number or for the label it displays ("A2.1", "A1.03", "p.3", "large_set_60 p.3")
- **Severity:** medium
- **Scenarios:** H01-03, H04, H09-B03
- **Known problem:** 3
- **Repro:** after recording, select a page and type A1.03 (or p.3) in "Find an earlier sheet (number, title, file)".
- **Expected:** the earlier A1.03 is offered. The placeholder and the code comment promise "p.3".
- **Actual:** "No earlier sheet matches". Only the raw key "large_set_60.pdf#3" matches.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/lib/sheetLinkPicker.js:54-58` matches `${sheet_no} ${title} ${sheet_id}`. On the free tier `sheet_no` is null (B02), and the displayed "p.N" label is not in that string.
- **Screenshots:** `shots/04-picker-search-A1.03-no-match.png`, `H01:shots/51-picker-search-A2.1.png`

### B35 — Proposal "Date of Plans", architect and owner are read from addendum files, not from the bid set
- **Severity:** medium
- **Scenarios:** H04-05
- **Known problem:** new
- **Repro:** record addendum_01 and addendum_02 in a project with clinic_bid_set (dated 2026-11-02), then open the Proposal preview.
- **Expected:** Date of Plans Nov 2, 2026, with the architect and owner from the bid set.
- **Actual:** "Date of Plans Nov 16, 2026", and the architect and owner are missing (BID REQUESTOR "—").
- **Errors:** none.
- **Cause (confirmed):** `backend/title_block.py:262-277` sorts the source PDFs by name and reads the first `MAX_FILES = 2` (`:22`). Addendum files are not excluded.
- **Screenshots:** `shots/20-proposal-acknowledges-deleted-addenda.png`

### B36 — Zooming in Compare's Changes mode re-rasterises the whole layer on every wheel step (14 fps raster at 1920)
- **Severity:** medium
- **Scenarios:** H09-B05
- **Known problem:** new
- **Repro:** Compare on A1.03, Changes mode, 12 wheel-zoom steps (vector and raster, 1280 and 1920).
- **Expected:** smooth zoom. Cross-fade zooms at 60 fps.
- **Actual:**
  - Vector: 51 fps at 1280, 27 fps at 1920.
  - Raster: 28 fps at 1280, 14 fps at 1920 (p95 200 ms, 19 long tasks, 1.3 s total).
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/components/RevisionOverlay.jsx:151` puts `view.s` in the draw effect's deps. Every zoom step resizes the canvas, and for raster also reloads both page images and re-runs the pixel compare (`:126-148`).
- **Screenshots:** `H09:shots/61-s5-raster-compare-zoomed-A1.03-1920.png`

### B37 — i18n gaps across Addenda, Compare, Slip-sheet, the ledger and the canvas (es, de)
- **Severity:** medium
- **Scenarios:** H07-B12, B13, B14, B15, B16
- **Known problem:** 10 (headers), otherwise new
- **Repro:** globe menu > Español or Deutsch, then walk Documents > Addenda, Change since, Slip-sheet, Compare, the ledger, the canvas and the Estimate.
- **Expected:** translated copy and plurals, one number format per page.
- **Actual:**
  - Untranslated:
    - the view tabs, the paid card and the picker summary
    - record labels and snapshot names (server-generated)
    - "linked"
    - region kinds modified/added/removed and "N lines"
    - the compare notes
    - the Slip-sheet "addendum link" and footer
    - the canvas toolbar
  - Broken plurals: "6 cuantificacións" / "6 Mengenermittlungs".
  - The ledger column "Change" is translated as a verb ("Cambiar" / "Ändern").
  - Mixed number formats: "$29,146" next to "29.146 US$".
  - The German dock label "Aufmaßpositionen" is clipped.
- **Errors:** none.
- **Cause:**
  - Confirmed:
    - `frontend/src/components/RevisionOverlay.jsx:425-427` (raw `r.type`, `${segment_count} lines`, `tx("takeoff") + "s"`)
    - `frontend/src/components/SlipSheetDialog.jsx:15` (English `SOURCE` map)
    - `frontend/src/components/AddendaPanel.jsx:93-94`
  - Reported, not re-checked: `es.json:2135`, `sheetLinkPicker.js:27-40`, `DocsTab.jsx:461-466`, and the server labels in `addenda.py` and `main.py`.
- **Screenshots:** `shots/17-change-since-spanish-english-headers.png`, `H07:shots/72-es-compare-A1.1.png`, `H07:shots/127-es-slipsheet-dialog.png`, `H07:shots/147-de-canvas-A1.1.png`

### B38 — Drywall "sides = 2" is stored and shown but ignored: wall SF = LF × height × 1
- **Severity:** medium (not revision-specific; it halves every drywall delta)
- **Scenarios:** H07-B02
- **Known problem:** new
- **Repro:** add a condition with Linear, H 9 and the parameter sides = 2. Draw 392 LF and open the Estimate.
- **Expected:** 7,056 SF, and +324 SF for the Add 2 wall.
- **Actual:** 3,528 SF, and +161.999937 SF.
- **Errors:** none.
- **Cause (confirmed):** `backend/main.py:22447-22450` computes `wall_sf += perimeter_lf * height * mult`. `params.sides` is read only by an assembly formula.
- **Screenshots:** `H07:shots/07-add-condition-GWB-1.png`, `H07:shots/14-estimate-before-send.png`

### B39 — MCP compare_sheets resolves an ambiguous sheet number to the first page silently (a reversed compare, or "pick two different sheets")
- **Severity:** medium
- **Scenarios:** H08-B3
- **Known problem:** new
- **Repro:** call `compare_sheets {sheet_a:'A2.1', sheet_b:'A2.1'}`, then `{sheet_a:'addendum_02.pdf#4', sheet_b:'E1.1'}`.
- **Expected:** an ambiguity error listing the candidates, or the latest issue chosen.
- **Actual:** a 422 "pick two different sheets" (both resolve to the bid page), and in the second call `E1.1` resolves to the older bid page, which reverses the compare without saying so.
- **Errors:** 422 from `/canvas/sheet-compare`.
- **Cause (confirmed):** `mcp/app/oscompat.js:240` (`.find` on the first number match).
- **Screenshots:** `H08:mcp-out/12-compare-A2.1-by-number.json`, `H08:mcp-out/43-compare-add2E-vs-E1.1-number.json`

### B40 — compare_sheets gives only "before" quantities, with no after or delta, and its exposure counts untouched takeoffs
- **Severity:** medium
- **Scenarios:** H08-B8
- **Known problem:** 9
- **Repro:** call MCP `compare_sheets` bid A2.1 → Add 1.
- **Expected:** 104: 320 → 416, 105: 320 → 224.
- **Actual:**
  - The hits show 320 SF with `after: null` and `delta: null`.
  - The SF exposure of 1720 includes 108 and 109, which no change touches.
- **Errors:** none.
- **Cause (reported, not re-checked):** `revision_compare.build_ledger`, called from `revision_api.py:391-393`. There is no re-measure on the new linework (the same root as B04).
- **Screenshots:** `H08:mcp-out/11-compare-A2.1-bid-vs-add1.json`

### B41 — For a free user, Assistant "Open AI takeoff" says "The plans aren't read yet… starts once reading finishes" instead of a paid lock
- **Severity:** medium (against the AGENTS.md rule "Never degrade silently")
- **Scenarios:** H08-B6
- **Known problem:** new
- **Repro:** signed out, open the canvas right rail Assistant and click Open AI takeoff.
- **Expected:** a `PaidFeatureLocked` card.
- **Actual:** a wait message for reading that never happens on this tier.
- **Errors:** none.
- **Cause (confirmed):** `backend/ai_takeoff_api.py:183-184` returns `ready: False` with the reading text, without checking the lock.
- **Screenshots:** `H08:shots/08-s3b-open-ai-takeoff-signed-out.png`

---

## Low

### B42 — Copy slips: the "Before Addendum" hint ignores the number and kind; plural errors
- **Severity:** low
- **Scenarios:** H01-06, H02-B18, H03, H04-07, H05-B10, H06-12, H07-B18, H07-B25
- **Known problem:** 5
- **Repro:** in the Addenda form, type No. 1 (or choose Type Revision or ASI). After recording, read the summary. Then open Compare.
- **Expected:**
  - "Before Addendum 1", "Before Revision 2", "Before ASI 001".
  - "1 page", "1 document page", "1 line", "1 takeoff".
- **Actual:**
  - The hint is always "A 'Before Addendum' snapshot…", while the snapshot is saved as "Before ASI 001 (auto)".
  - Plural errors: "1 pages" (H03), "1 document pages", "1 supersede nothing", "1 lines", "Moves 1 takeoffs", "1 takeoffs wait".
  - A volume suggestion card shows SF/SY/perim.
  - The Keep toast says "replaced by the fix".
- **Errors:** none.
- **Cause (confirmed):**
  - `frontend/src/components/AddendaPanel.jsx:361` uses `form.label || tx("Addendum")`.
  - `:213` and `:219` have no singular forms.
  - `frontend/src/components/RevisionOverlay.jsx:425` (`lines`).
- **Screenshots:** `shots/02-addenda-drop-planset8-bid-set-tickable.png`, `shots/08-revision-form-hint-before-addendum.png`, `shots/10-compare-one-box-move-misaligned-note.png`

### B43 — The autosend receipt "Saved to estimate … 640 SF · 144 LF" reports room perimeters as linear feet
- **Severity:** low
- **Scenarios:** H06-09
- **Known problem:** 11
- **Repro:** draw two rooms with an Area condition and wait for the autosend toast.
- **Expected:** "estimate now 640 SF".
- **Actual:** "…640 SF · 144 LF", on every save in projects B, C and D.
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/lib/autosend.js:146-150` `commitTotals` adds `perimeter_lf` for every committed item, area conditions included.
- **Screenshots:** `shots/19-saved-to-estimate-perimeter-as-LF.png`

### B44 — An unexpected "Scale changed — no takeoff on this sheet moved…" warning toast appears after a carry
- **Severity:** low
- **Scenarios:** H01-11. H02, H05, H06 and H07 did not see it.
- **Known problem:** 11
- **Repro:** carry Addendum 1 with the new sheet open (Compare > Slip-sheet… > Carry).
- **Expected:** no warning when the carried scale is the same.
- **Actual:** the warning toast appears next to "4 takeoffs need a check", while the result says "the same scale holds". H03 separately saw "Calibration changed — updated 4 takeoffs" after the carry and again after confirming.
- **Errors:** none.
- **Cause (probable, confirmed text only):** `frontend/src/pages/TakeoffCanvas.jsx:6117` fires when the sheet's scale origin or calibration signature changes while no quantity moved (`:6097-6117`). Why it fired in H01 but not H05 was not determined.
- **Screenshots:** `shots/18-scale-changed-toast-after-carry.png`, `shots/24-scan-carry-ledger-loses-482SF.png`

### B45 — Compare is reachable only from the new sheet's right-hand dock and the old sheet's banner
- **Severity:** low
- **Scenarios:** H01-07, H04-14, H09-B14, H06
- **Known problem:** 6
- **Repro:** pair an addendum, then look for Compare in Documents, the Addenda record, the picker and the gallery.
- **Expected:** Compare next to the pairing and the Plan set card.
- **Actual:**
  - Compare is the middle dock button on the new sheet. The superseded banner on the old sheet now also has Compare, which is an improvement.
  - The picker offers only View and Side by side, and Side by side opens just the old sheet (per D11).
- **Errors:** none.
- **Cause (confirmed):** `frontend/src/components/CanvasDock.jsx:63-66` (shown only when `earlierIssues` is non-empty). `SheetLinkPicker.jsx` and `AddendaPanel.jsx` have no Compare.
- **Screenshots:** `shots/14-suggestion-keeps-old-outline.png` (dock), `H01:shots/62-canvas-bid-A2.1-after-pairing.png`, `H01:shots/64-canvas-new-A2.1.png`

### B46 — e2e/free-addenda.mjs no longer runs against the local app
- **Severity:** low
- **Scenarios:** H01-14
- **Known problem:** 13
- **Repro:** run the unmodified script, then a copy without the login assert, against a local instance.
- **Expected:** green.
- **Actual:**
  - The unmodified script fails at `:46` (`/api/login` → 401 locally).
  - The copy once timed out on the gallery's Addenda click (`:61-63`), and then failed at `:168` with "the three changes 5 !== 3" (Compare now lists 5 regions).
  - `/Sheets/` does match at the script's 1600 px viewport. It would not match below a ~1450 px top bar, where the word is hidden.
- **Errors:** see `H01:free-addenda*.out`.
- **Cause (confirmed):** `e2e/free-addenda.mjs:45-46`, `:60`, `:168`, and `frontend/src/styles/canvas.css:1024-1026`.
- **Screenshots:** `H01:shots/121-e2e-fixture-compare-5-regions.png`

### B47 — Narrative or ASI form pages are offered as earlier sheets to replace and listed as plan sheets
- **Severity:** low
- **Scenarios:** H02-B19, H04-09
- **Known problem:** 2
- **Repro:** after recording Add 1 and Add 2, open the next record's picker, the Plan set and the gallery.
- **Expected:** pages classed as "document" are not targets and not sheets.
- **Actual:** "addendum_02 p.1 Unchanged so far" appears as a target, an Unnumbered card and a gallery tile.
- **Errors:** none.
- **Cause (confirmed):** `backend/addenda.py:155-168` `prior_pool` adds every page of every plan file and does not drop rows whose status is `document`.
- **Screenshots:** `shots/07-canvas-gallery-rev-chips.png`

### B48 — The gallery calls the Addendum 1 sheet "rev 2", and its tooltip says "matched by sheet number" for a hand pairing
- **Severity:** low
- **Scenarios:** H01-05
- **Known problem:** new
- **Repro:** pair by hand, then open the gallery.
- **Expected:** "rev 1" or "Add 1", and "paired by hand".
- **Actual:** "rev 2", and the hard-coded "matched by sheet number".
- **Errors:** none.
- **Cause (confirmed):** `backend/addenda.py:305` (the bid counts as rev 1) and `frontend/src/components/SheetGallery.jsx:599`.
- **Screenshots:** `shots/07-canvas-gallery-rev-chips.png`

### B49 — "Open the new sheet" on a twice-superseded sheet leads to another superseded sheet
- **Severity:** low
- **Scenarios:** H02-B15
- **Known problem:** new
- **Repro:** after Rev 2, open bid A2.1 and click Open the new sheet.
- **Expected:** it goes to the current issue (Rev 2).
- **Actual:** it goes to Add 2 A2.1, which shows another banner. It works hop by hop (H04).
- **Errors:** none.
- **Cause (unconfirmed):** the banner follows `superseded_by` one hop.
- **Screenshots:** `H02:shots/32-s5-canvas-bid-A2.1-twice-superseded.png`, `H02:shots/33-s5-canvas-after-open-new-sheet-from-bid-A2.1.png`

### B50 — The canvas header sheet picker lists current and superseded sheets with the same numbers and no marker
- **Severity:** low
- **Scenarios:** H02-B14
- **Known problem:** 4
- **Repro:** after Add 2, open the header sheet dropdown.
- **Expected:** superseded sheets are marked or grouped.
- **Actual:** "A1.1 clinic_bid_set p.2", "A1.1 addendum_02 p.3"… in an inconsistent order with no marker.
- **Errors:** none.
- **Cause (unconfirmed):** the header picker does not use `pageRevs`.
- **Screenshots:** `H02:shots/22-s4-canvas-header-sheet-dropdown.png`

### B51 — Refusal messages show raw sheet keys and say "unlink", which matches no button, far from the button that was clicked
- **Severity:** low
- **Scenarios:** H04-08
- **Known problem:** 3
- **Repro:** with Add 2 paired over Add 1, try Add 1 > Delete record.
- **Expected:** "Addendum 2 replaces this A2.1 — undo that pairing first", shown at the button.
- **Actual:** "Addendum 2 links addendum_02.pdf#2 over addendum_01.pdf#2 — delete or unlink that first", at the top of the panel.
- **Errors:** 409 `DELETE /addenda/addendum-1` (expected).
- **Cause (confirmed):** `backend/main.py:20318-20319`.
- **Screenshots:** `H04:shots/49-s6-delete-add1-refused.png`

### B52 — The Compare panel offers to carry takeoffs that the Slip-sheet then refuses (unreviewed suggestions)
- **Severity:** low
- **Scenarios:** H02-B16
- **Known problem:** new
- **Repro:** Rev 2 A2.1 > Compare, with earlier = Addendum 2.
- **Expected:** counts consistent with the Slip-sheet.
- **Actual:** "Moves 3 takeoffs", while the Slip-sheet carried nothing. H01's panel also said "Moves 8" with 4 takeoffs on the sheet.
- **Errors:** none.
- **Cause (reported, not re-checked):** the overlay counts every base shape, while `revision_api.py:482-485` counts reviewed shapes only.
- **Screenshots:** `shots/09-compare-A2.1-cloud-352-lines-text-labels.png`, `H02:shots/36-s5-compare-rev2-A2.1.png`

### B53 — Slip-sheet apply takes ~13 s for 15 pairs with one "Carrying…" state and no progress
- **Severity:** low
- **Scenarios:** H09-B15
- **Known problem:** new
- **Repro:** Slip-sheet with 15 pairs and 30 takeoffs.
- **Expected:** per-sheet progress, or a faster batch.
- **Actual:** 12.9 s (vector) and 13.5 s (raster). Server RSS peaks at 345 and 527 MB. That is about 0.85 s per sheet.
- **Errors:** none.
- **Cause (confirmed):** `backend/revision_api.py:612-622` runs `compare()` for each pair sequentially inside one request.
- **Screenshots:** `H09:shots/26-s4-slipsheet-carrying-1280.png`

### B54 — Raster compare says "changed lines" for pixels and lists page-edge and title-block crop as changes
- **Severity:** low
- **Scenarios:** H03-B09, B10
- **Known problem:** 7
- **Repro:** any scan pair > Delta ledger, and after an exact two-point align.
- **Expected:** "changed pixels". Edges where either page has no paper are masked.
- **Actual:** "84937 changed lines". Region 1 is the title-block column and region 4 a bottom strip.
- **Errors:** none.
- **Cause (reported, not re-checked):** `frontend/src/lib/revisionLedger.js:74`, and `backend/revision_api.py:113-117` (`fillcolor=255`, unmasked).
- **Screenshots:** `shots/24-scan-carry-ledger-loses-482SF.png`, `H03:shots/40-A-compare-after-2pt-align.png`

### B55 — Cross-fade is blurry when zoomed into a region
- **Severity:** low
- **Scenarios:** H01-18
- **Known problem:** new
- **Repro:** Compare > click region 1 > Cross-fade.
- **Expected:** sharp at zoom.
- **Actual:** the images are upscaled and blurred.
- **Errors:** none.
- **Cause (unconfirmed):** one fixed-resolution image is scaled by CSS.
- **Screenshots:** `H01:shots/68-compare-crossfade-50.png`

### B56 — The cover sheet A0.1 gets 1/8" = 1'-0" from a general note although its title block says NONE
- **Severity:** low
- **Scenarios:** H01-17, H02
- **Known problem:** new
- **Repro:** create the project and look at the Plan set.
- **Expected:** "Scale not read" or NONE.
- **Actual:** 1/8".
- **Errors:** none.
- **Cause (reported):** this is the verbatim open-source reader's behaviour (`frontend/src/lib/os`, kept verbatim per AGENTS.md). Any fix belongs outside `lib/os`.
- **Screenshots:** `H01:shots/02-documents-planset.png`

### B57 — The canvas top bar overflows at 1280 px once the revision chips appear (Notifications off-screen)
- **Severity:** low
- **Scenarios:** H09-B12
- **Known problem:** new
- **Repro:** at 1280x800, open a sheet after a revision so that "Review 15" shows.
- **Expected:** every control visible or folded into overflow.
- **Actual:** Notifications sits at x 1274–1308. The header `scrollWidth` is 1244 against a `clientWidth` of 1216.
- **Errors:** none.
- **Cause (unconfirmed):** `.cv-bar-side` has no overflow handling.
- **Screenshots:** `H09:shots/80-s8-canvas-topbar-1280-notifications-offscreen.png`

### B58 — "Create from takeoff change" with nothing changed creates an empty $0.00 draft change order
- **Severity:** low
- **Scenarios:** H06-14
- **Known problem:** new
- **Repro:** on an awarded project, Purchasing > Change orders > Create from takeoff change.
- **Expected:** "Nothing changed since bid #1".
- **Actual:** a CO-002 draft at $0.00 with no lines.
- **Errors:** none.
- **Cause (reported):** `backend/change_orders.py` `create()` writes the order with no lines.
- **Screenshots:** `H06:shots/99-C-CO-from-takeoff-change.png`

### B59 — Frozen-bid and estimate-baseline snapshots are tagged pricing source "stub" with a "$1.00 placeholder" note although every line is priced from the cost library
- **Severity:** low
- **Scenarios:** H06-15
- **Known problem:** new
- **Repro:** price from library items, record an addendum, then GET `/addenda` and read `estimate_baseline.priced_snapshot`.
- **Expected:** the source is the cost library.
- **Actual:** `source: 'stub', stub: true` and "Placeholder prices…". It is not visible in the UI.
- **Errors:** none.
- **Cause (reported):** `backend/pricing.py:47-58` and `backend/bid_freeze.py:151`.
- **Screenshots:** none.

### B60 — An award with no amount leaves the change-order ledger without a contract value, and nowhere to enter one
- **Severity:** low
- **Scenarios:** H06-16
- **Known problem:** new
- **Repro:** Mark won with the amount blank, then open Purchasing > Change orders.
- **Expected:** it defaults to the frozen bid ($7,600) or offers a field.
- **Actual:** "No award total recorded".
- **Errors:** none.
- **Cause (reported):** `backend/change_orders.py` `contract_value()`.
- **Screenshots:** `shots/22-change-order-rebills-addendum-after-award.png`

### B61 — Ledger "Approve" marks a change approved while it says "waiting for your review", keeps nothing, stamps seals on the plan, and toasts "Not in estimate yet"
- **Severity:** low
- **Scenarios:** H07-B24
- **Known problem:** 11
- **Repro:** new A1.1 > Compare > Delta ledger > Approve on each change.
- **Expected:** Approve keeps the suggestions or explains that it does not.
- **Actual:** "✓ Approved" under "waiting for your review", the suggestions stay unkept, large APPROVED seals are drawn on the sheet, and every click toasts "Not in estimate yet".
- **Errors:** none.
- **Cause (confirmed):** the text comes from `frontend/src/lib/suggestions.js:477`. The approve and keep split was not traced.
- **Screenshots:** `H07:shots/103-ledger-A1.1-after-approve.png`

### B62 — A signed-out Assistant turn answers 503 `no_key` instead of 402 `paid_feature_locked`
- **Severity:** low
- **Scenarios:** H08-B7
- **Known problem:** new
- **Repro:** `POST /api/assistant/stream` while signed out.
- **Expected:** 402 per AGENTS.md. The UI itself correctly shows the locked composer.
- **Actual:** 503 `{code:'no_key'}`.
- **Errors:** 503 on `/api/assistant/stream`.
- **Cause (confirmed):** `backend/main.py:26495-26499` (`_assistant_gate`: "no Kentucky AI models → 503 no_key").
- **Screenshots:** `H08:shots/09-s3-assistant-panel-signed-out.png`

### B63 — compare_sheets compares unrelated (A1.1 vs E1.1) or reversed pairs with no warning
- **Severity:** low
- **Scenarios:** H08-B9
- **Known problem:** new
- **Repro:** call `compare_sheets` on bid A1.1 against bid E1.1, or on Add 1 against the bid.
- **Expected:** a warning that the pair is not a lineage pair, or that it is reversed.
- **Actual:** 52 regions on the unrelated pair, and the bid takeoffs reported as "new 0 → 320" on the reversed pair.
- **Errors:** none.
- **Cause (reported):** `backend/revision_api.py:316-330` refuses only identical keys and does not consult the lineage.
- **Screenshots:** `H08:mcp-out/38-A1.1-bid-vs-E1.1-wrongpair.json`

### B64 — `PUT /canvas/annotations` with a `sheets[]` entry missing `sheet_id` answers 500
- **Severity:** low
- **Scenarios:** H08-B13
- **Known problem:** new
- **Repro:** PUT with `sheets:[{units_per_px:…}]`.
- **Expected:** 422.
- **Actual:** 500 "internal error" (KeyError), and the next request on the connection was reset.
- **Errors:** HTTP 500, ECONNRESET.
- **Cause (confirmed):** `backend/agent_runtime/candidates.py:42` reads `s["sheet_id"]` unguarded.
- **Screenshots:** `H08:shots/02-s1-error.png`

---

## The 14 known problems on HEAD c3adf30

| # | Problem | Verdict | Evidence (scenario · screenshot · file:line) |
|---|---|---|---|
| 1 | Plan Indexer upsell over canvas and Documents | **REPRODUCED** | All 9 scenarios. Also over the Revisions table (H01) and untranslated in es/de (H07). `shots/01`, `shots/28`. `DocsTab.jsx:460,470,242`; `PlanIndexProgress.jsx:73-81`. → B27 |
| 2 | Upload drops the addendum into the plan set before record; bid set tickable | **REPRODUCED** | H01, H02, H03, H05, H06, H07, H09: Plan set 6 → 8 / 11 / 18 and 60 → 75; the bid set is tickable even after recording; the tick is lost on reload. `shots/02`. `AddendaPanel.jsx:138,144-155`; `addenda.py:259-276`. → B25, B47 |
| 3 | Pairing UI shows file names, not sheet numbers | **REPRODUCED** | Every scenario that recorded, the MCP path (H08) and the 60-sheet set (H09, 15 hand pairings). Search fails too. `shots/03`, `shots/04`, `shots/05`. `addenda.py:80-98,107-118,166-168,193-198`; `revision_api.py:438-456`; `main.py:20194`. → B02, B34, B51 |
| 4 | No revision badge in the Plan set; gallery behind an unlabeled grid icon | **REPRODUCED** | No badge anywhere in the Plan set (H01, H02, H04, H07, H09). The gallery icon is unlabeled at a 1280 viewport (H01 shot 63). At 1600–1920 it is labelled "Sheets" (H02, H05). `shots/06`, `shots/07`. `DocsTab.jsx:375,508`; `plan_index.py:1206/1232/1253`; `canvas.css:1024-1026`. → B06, B50 |
| 5 | "Before Addendum" hint not updated; "1 pages" | **REPRODUCED** | The hint ignores both number and kind (Revision, ASI). H03 saw "1 pages"; the others saw "1 document pages" and "1 supersede nothing". `shots/02`, `shots/08`. `AddendaPanel.jsx:361,213,219`. → B42 |
| 6 | Compare easy to miss | **PARTLY** | Still only in the new sheet's right dock, plus (new) a Compare button in the old sheet's superseded banner. None in Addenda, the picker, the Plan set or the gallery. H03 called it not reproduced because of the banner; H01/H04/H05/H09 said partly. `CanvasDock.jsx:63-66`. → B45 |
| 7 | Compare noise: cloud arcs as lines, false misaligned, confusing labels | **REPRODUCED** | 352 / 940 / 231 added lines for one cloud each. The false misalignment note at offset 0,0 appeared on Add 2 and Rev 2 sheets and on all 15 H09 sheets, but not on Add 1 A2.1. "text added: '1'" for a delta; a wall move labelled as text. `shots/09`, `shots/10`, `shots/11`, `shots/12`. `revision_compare.py:606-609,682-684`; `revision_api.py:362-370`; `RevisionOverlay.jsx:425`. → B17, B18, B19, B54 |
| 8 | False double counts, "AI draft · measured twice", "Trim the newer" | **REPRODUCED** | H01, H02, H04, H05, H06, H07, H09. Not seen in H03, where the unconfirmed scale left the suggestions without areas. `shots/13`. `overlap_guard.py:530,585`; `overlap_api.py:110`; `quantityQa.js:67`. → B20 |
| 9 | Carried suggestions keep old geometry | **REPRODUCED** | 104/105 stay 320/320 (truth 416/224), 109 stays 540 (truth 270), 101 stays 480 (truth 400), the footing stays 16 SF (truth 25); ledger 320 → 320. `shots/14`. `revision_api.py:686-712`. → B04, B05, B40 |
| 10 | Change since: 0 → 2341.158896 unrounded, English headers, whole takeoff counted on an empty estimate, count ≠ rows | **REPRODUCED** | All four symptoms: the empty-$0-estimate case $0 → $4,782.40 (H06); "100.80000000000001" and "161.99993700000005"; English headers in es/de; "4 measure changes" over 3 rows (H07). Not seen when the estimate was priced at record time and nothing changed (H01, H02, H04, H05: correct $0). `shots/15`, `shots/16`, `shots/17`. `AddendaPanel.jsx:63,92-94`; `estimate_diff.py:118`; `main.py:20243-20250`. → B21, B22, B24 |
| 11 | Unexpected toasts: "Scale changed" after carry; "Saved to estimate … LF" | **REPRODUCED** (intermittent) | "Scale changed" after carry in H01 only (`shots/18`); it did not appear in H02, H05, H06 or H07. The "… 640 SF · 144 LF" receipt appeared on every autosend in H06 (`shots/19`). `TakeoffCanvas.jsx:6117` (probable); `autosend.js:146-150` (confirmed). → B43, B44, B61 |
| 12 | Recording silently ticks it acknowledged | **REPRODUCED** (worse) | Every scenario, including the agent's `record_addendum` (H08). The acknowledgement **survives Delete record** and prints for deleted records (H04). `shots/20`. `main.py:20262`; `addenda.py:249-256`; `main.py:20303-20305`. → B07 |
| 13 | e2e/free-addenda.mjs looks for a /Sheets/ button that no longer exists | **PARTLY** | At the script's 1600 px viewport the button is named "Sheets" and matches. Below about a 1450 px top bar the word is hidden and it would not match. The script still fails for other reasons: `/api/login` 401 locally (`:45-46`), and a region count of 5 against 3 (`:168`). H01 ran it; the others did not. → B46 |
| 14 | No prompt on re-issued sheet numbers; no Foreman mission | **REPRODUCED** | H01, H02, H04, H09: silent upload (Plan set 11 → 18, 60 → 75). The guide is disabled when signed out, and none of its 19 missions covers addenda. `shots/21`. `main.py:1963`; `setup_guide.py:82-83`; `setup_guide_flow.json`. → B26 |

None of the 14 is fixed on HEAD. Two are only partly as described (6, 13), and one is intermittent (11). Problem 6 has improved with the banner's Compare button.

---

## Performance (measured)

Free local build. Times are wall-clock from Playwright unless marked API.

**60-sheet set and its 15-sheet re-issue (H09)**

| Step | 1280x800 | 1920x1080 |
|---|---|---|
| Create project + upload 60 sheets (0.86 MB): click → project page | 192 ms | 200 ms |
| Free reader numbers 60 sheets (API, after create click) | 1.98 s | — |
| name-sheets (free title-block reader, API) cold / warm | 1.39 s / 43 ms | — |
| Plan set shows numbers without a reload | **never within 240 s** (B28) | never within 120 s |
| Plan set first cards / scroll | 267 ms / 60 fps | — |
| Addenda drop-zone upload of the 15-sheet re-issue | 144 ms (raster, 3.7 MB: 219 ms) | — |
| Free reader numbers the 15 new pages | 2.75 s | — |
| Record revision: click → picker | 140 ms (raster 120 ms) | — |
| Hand-pair one sheet (median of 15) | 167 ms (max 360); raster 162 ms (max 1,050) | — |
| GET addenda (15 pages, 60 targets) | 19 ms, 18 KB | — |
| Open Addenda → picker visible | — | 1.98 s |
| Picker "show all 60 earlier sheets" | — | 293 ms |
| Slip-sheet plan API (15 pairs) | 9–14 ms | — |
| Slip-sheet dialog click → rows | 138 ms | 129 ms |
| **Slip-sheet apply, 15 pairs / 30 takeoffs** | **12.9 s vector, 13.5 s raster** (server RSS peak 345 / 527 MB) | — |
| Compare API per pair (median / max of 15): vector with segments | 810 / 944 ms | — |
| Compare API: vector without segments | 655 / 767 ms | — |
| Compare API: raster | 904 / 971 ms | — |
| Compare dialog click → regions (median of 4 sheets) | vector 132 ms, raster 174 ms | vector 152 ms, raster 209 ms |
| Changes mode, 12-step wheel zoom | vector 51 fps; **raster 28 fps** (12 long tasks) | **vector 27 fps** (p95 100 ms); **raster 14 fps** (p95 200 ms, 19 long tasks / 1.29 s) (B36) |
| Changes mode drag-pan (30 moves) | vector 60 fps, raster 58 fps | vector 35 fps, raster 36 fps |
| Cross-fade slider sweep / zoom | 60 fps / 60 fps | 60 fps / 60 fps |
| Open Delta ledger tab | ~850 ms | ~850 ms |
| Canvas cold open (75-sheet project): canvas element / settled | 1.10 s / 3.12 s | 0.75 s / 3.08 s |
| Canvas sheet switch (PgDn), median of 10 | 420 ms (max 862) | 551 ms (max 717) |
| Header sheet dropdown (75 sheets) | 574 ms | 566 ms |
| Canvas gallery open → 75 thumbnails settled / scroll | 3.51 s / 60 fps | 3.15 s / 60 fps |
| Seed 120 shapes on 60 sheets (PUT annotations) | 247 ms | — |

**Clinic set (H01–H08)**

| Step | Measured |
|---|---|
| Create project + upload 6-sheet bid set | 1.06–1.5 s (H06 about 4 s to the project page) |
| Free reader numbers 6 sheets | about 2 s (H04 2.1 s) |
| Canvas first open | about 13 s (H01, first open of the instance); 3–5 s later (H04) |
| Addendum upload (drop zone) | 0.12–0.33 s (H06 "Added" toast about 2 s) |
| Record → picker | 0.13–1.01 s |
| Pairing one page | 0.10–0.5 s |
| Compare first result (vector) | 0.15–3.0 s (H01 2.0 s, H05 1.46 s, H04 3.0 s, H08 UI 1.4 s, A5.1 schedule 3.8 s) |
| Compare, scan pair, open → result (UI) | 6.6–9.6 s; 9.6–12.6 s with the client pixel layer (H03) |
| sheet-compare API, scan auto / manual alignment | 5.1–7.4 s / 3.0–3.8 s (H03) |
| Align by 2 points (4 clicks + rerun) | 15.0–18.6 s including clicks (H03) |
| Slip-sheet carry | 0.07 s (nothing to carry) to 7.9 s: H01 1.55, H02 5.4 / 3.9, H03 2.9 / 4.9 / 7.9, H04 1.36 / 3.4 / 1.9, H05 0.95, H06 about 2.3, H07 3.87 / 3.39 |
| MCP compare_sheets per pair | 0.7–4.3 s (A2.1 1.0, A1.1 2.0, E1.1 1.7, A5.1 3.4, A1.1 vs E1.1 4.3); list_sheet_revisions 0.11 s; record_addendum 0.13 s |
| First autosend after drawing | about 6–8 s of canvas idle (H06) |

---

## Notes and limits

- **Not exercised by anyone:**
  - the in-app Assistant's `compare_sheets`, because in-app AI needs a Kentucky AI sign-in (H08 used MCP with the sign-in gate off)
  - One-click fill against new walls
  - the Foreman guide UI, which is off when signed out
- **OCR:** H03's on-device OCR run on a scan did not finish within its 280 s cap, so it is unknown whether free OCR numbers scanned sheets.
- **Harness slips** that were reported but are **not** app bugs:
  - H04's conditions rendering black (seeded without colours)
  - H01 unticking the proposal acknowledgement by mistake
  - H09's 300 s and 120 s "numbered" timings, which were waits that ran out because of B28
- **Severities** are the consolidator's. Where a scenario rated a bug differently, the merged bug takes the highest rating that the evidence supports. Two exceptions:
  - B19 was lowered to medium, because it applies to mixed vector/scan pairs only.
  - B08 was raised to high, because it obscures the carry decision.
